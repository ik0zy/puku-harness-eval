#!/usr/bin/env python3
"""Pull Stage 2 logs/jobs from anvil, run local agy_judge.py audits, and build scoreboard.json.

Combines the 17 retained Stage 1 pilot trials (excluding the 3 45m-timeout puku-cli trials
that are re-run at 60m in Phase 2A) with all completed Stage 2 trials while keeping exact
pilot vs stage2 provenance.
"""

from __future__ import annotations

import collections
import concurrent.futures
import json
import pathlib
import statistics
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent
PILOT_DIR = ROOT / "eval" / "pilot"
STAGE2_DIR = ROOT / "eval" / "stage2"
STAGE2_JOBS = STAGE2_DIR / "jobs"
STAGE2_LOGS = STAGE2_DIR / "logs"
STAGE2_AUDITS = STAGE2_DIR / "agy-audits"
PILOT_AUDITS = PILOT_DIR / "agy-audits"

PILOT_REPLACED = {
    "puku-cli__session-window-debug",
    "puku-cli__interleaved-vigenere",
    "puku-cli__sound-change-cascade",
}
HARNESSES = ["claude-code", "opencode-v2", "pi", "puku-cli"]
CLEAN_RERUN_TAGS = {"claude-code__session-window-debug", "opencode-v2__session-window-debug"}
CLEAN_CUTOFF_TS = "2026-12-23T12:04:00Z"


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def pull_remote() -> dict:
    STAGE2_DIR.mkdir(parents=True, exist_ok=True)
    STAGE2_JOBS.mkdir(parents=True, exist_ok=True)
    STAGE2_LOGS.mkdir(parents=True, exist_ok=True)
    STAGE2_AUDITS.mkdir(parents=True, exist_ok=True)

    # Pull proxy log + master log + logs/ dir
    for rem, loc in [
        ("/data/home/puku-eval/stage2-proxy.jsonl", str(STAGE2_DIR / "stage2-proxy.jsonl")),
        ("/data/home/puku-eval/stage2-master.log", str(STAGE2_DIR / "stage2-master.log")),
    ]:
        subprocess.run(["instabox", "pull", "anvil", rem, loc], check=False)
    subprocess.run(
        ["instabox", "pull", "anvil", "/data/home/puku-eval/logs/", str(STAGE2_LOGS)],
        check=False,
    )

    # Dump remote jobs summary JSON
    remote_py = r"""
import json, pathlib
jroot = pathlib.Path('/data/home/puku-eval/jobs')
out = {}
for j in sorted(jroot.iterdir()):
    if not j.is_dir(): continue
    rec = {'job': j.name}
    rj = j / 'result.json'
    if rj.exists():
        d = json.loads(rj.read_text())
        st = d.get('stats') or {}
        ev = next(iter((st.get('evals') or {}).values()), {})
        rec['n_completed_trials'] = st.get('n_completed_trials')
        rec['n_errors'] = ev.get('n_errors')
        rec['reward_mean'] = (ev.get('metrics') or [{}])[0].get('mean')
    for c in j.iterdir():
        irj = c / 'result.json'
        if c.is_dir() and irj.exists():
            rec['trial_dir'] = c.name
            ir = json.loads(irj.read_text())
            rec['exception_type'] = (ir.get('exception_info') or {}).get('exception_type')
            rf = c / 'verifier' / 'reward.txt'
            if rf.exists():
                rec['reward_txt'] = rf.read_text().strip()
            break
    out[j.name] = rec
dest = pathlib.Path('/data/home/puku-eval/stage2_jobs_dump.json')
dest.write_text(json.dumps(out, indent=2))
print(len(out))
"""
    proc = run_cmd(["instabox", "exec", "anvil", "--", "python3", "-c", remote_py], check=False)
    if proc.returncode != 0:
        print("WARN: remote dump failed:", proc.stderr[:300], file=sys.stderr)
        return {}
    run_cmd(
        ["instabox", "pull", "anvil", "/data/home/puku-eval/stage2_jobs_dump.json", str(STAGE2_DIR / "stage2_jobs_dump.json")],
        check=False,
    )
    dump_path = STAGE2_DIR / "stage2_jobs_dump.json"
    if not dump_path.exists():
        return {}
    dump = json.loads(dump_path.read_text())

    # Pull any completed job dir not already stored locally
    pulled = 0
    for job, rec in sorted(dump.items()):
        if rec.get("n_completed_trials") != 1:
            continue
        if rec.get("exception_type") == "CancelledError":
            continue
        # Skip pilot-retained jobs already archived in eval/pilot/
        if (PILOT_DIR / job).is_dir() and job not in PILOT_REPLACED:
            continue
        dest = STAGE2_JOBS / job
        if (dest / "result.json").exists():
            # Detect reruns by comparing inner trial_dir name
            remote_td = rec.get("trial_dir")
            local_tds = [c.name for c in dest.iterdir() if c.is_dir() and (c / "result.json").exists()]
            if not remote_td or remote_td in local_tds:
                continue
            backup_root = STAGE2_DIR / "replaced_jobs"
            backup_root.mkdir(parents=True, exist_ok=True)
            old_tag = local_tds[0] if local_tds else "old"
            dest.rename(backup_root / f"{job}__{old_tag}")
            print(f"Moved superseded local {job} ({old_tag}) -> replaced_jobs/")
        print(f"Pulling {job} ...")
        r = subprocess.run(
            ["instabox", "pull", "anvil", f"/data/home/puku-eval/jobs/{job}", str(dest)],
            check=False,
        )
        if r.returncode == 0:
            pulled += 1
    print(f"Pulled {pulled} new completed job directories.")
    return dump


def find_trajectory(job_dir: pathlib.Path) -> pathlib.Path | None:
    for c in job_dir.iterdir():
        if not c.is_dir():
            continue
        ag = c / "agent"
        if not ag.is_dir():
            continue
        for name in ("trajectory.json", "puku-cli.txt", "claude-code.txt", "opencode-v2.txt", "pi.txt"):
            p = ag / name
            if p.exists() and p.stat().st_size > 0:
                return p
    return None


def audit_one(item: tuple[str, str, pathlib.Path, pathlib.Path]) -> tuple[str, str]:
    job, task, traj, out_path = item
    cmd = [
        "python3",
        str(ROOT / "agy_judge.py"),
        str(traj),
        "--task-name", task,
        "--out", str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return job, f"ERROR({proc.returncode})"
    try:
        d = json.loads(out_path.read_text())
        return job, str(d.get("verdict"))
    except Exception:
        return job, "PARSE_ERROR"


def load_proxy(path: pathlib.Path) -> list[dict]:
    if not path.exists():
        return []
    recs = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            recs.append(json.loads(line))
        except Exception:
            continue
    return recs


def agg_proxy(recs: list[dict]) -> dict:
    cost = sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in recs)
    in_tok = sum(int((r.get("usage") or {}).get("input_tokens") or 0) for r in recs)
    cr_tok = sum(int((r.get("usage") or {}).get("cache_read_input_tokens") or 0) for r in recs)
    out_tok = sum(int((r.get("usage") or {}).get("output_tokens") or 0) for r in recs)
    ms = sum(float(r.get("elapsed_ms") or 0.0) for r in recs)
    errs = sum(1 for r in recs if (r.get("status") or 0) >= 400 or (r.get("status") or 0) <= 0)
    h403 = sum(1 for r in recs if r.get("status") == 403)
    return {
        "requests": len(recs),
        "errors": errs,
        "http_403": h403,
        "cost_usd": round(cost, 6),
        "input_tokens": in_tok,
        "cache_read_tokens": cr_tok,
        "output_tokens": out_tok,
        "elapsed_min": round(ms / 60000.0, 2),
    }


def main() -> None:
    skip_pull = "--no-pull" in sys.argv
    skip_audit = "--no-audit" in sys.argv

    if not skip_pull:
        dump = pull_remote()
    else:
        dp = STAGE2_DIR / "stage2_jobs_dump.json"
        dump = json.loads(dp.read_text()) if dp.exists() else {}

    # Load proxy logs with provenance separation
    pilot_recs = load_proxy(PILOT_DIR / "pilot-proxy.jsonl")
    stage2_recs = load_proxy(STAGE2_DIR / "stage2-proxy.jsonl")

    pilot_by_tag: dict[str, list[dict]] = collections.defaultdict(list)
    for r in pilot_recs:
        tag = str(r.get("tag") or "")
        if tag in CLEAN_RERUN_TAGS and (r.get("ts") or "") < CLEAN_CUTOFF_TS:
            continue
        pilot_by_tag[tag].append(r)

    stage2_by_tag: dict[str, list[dict]] = collections.defaultdict(list)
    for r in stage2_recs:
        stage2_by_tag[str(r.get("tag") or "")].append(r)

    # Collect completed harness trials (pilot retained + stage2)
    trials: dict[str, dict] = {}
    pilot_dump_path = PILOT_DIR / "anvil_results_dump.json"
    pilot_dump = json.loads(pilot_dump_path.read_text()) if pilot_dump_path.exists() else {}

    for job, rec in sorted(pilot_dump.items()):
        if job.startswith("oracle-") or "__" not in job or job in PILOT_REPLACED:
            continue
        h, t = job.split("__", 1)
        if h not in HARNESSES:
            continue
        tr = rec.get("top_result") or {}
        ev = next(iter((tr.get("stats") or {}).get("evals", {}).values()), {})
        reward = float((ev.get("metrics") or [{}])[0].get("mean") or 0.0)
        trials[job] = {
            "job": job,
            "harness": h,
            "task": t,
            "source": "pilot_45m",
            "reward": reward,
            "exception_type": ((rec.get("inner_result") or {}).get("exception_info") or {}).get("exception_type"),
            "proxy": agg_proxy(pilot_by_tag[job]),
            "job_dir": str(PILOT_DIR / job) if (PILOT_DIR / job).is_dir() else None,
        }

    for job, rec in sorted(dump.items()):
        if job.startswith("oracle-") or "__" not in job:
            continue
        if rec.get("n_completed_trials") != 1 or rec.get("exception_type") == "CancelledError":
            continue
        h, t = job.split("__", 1)
        if h not in HARNESSES:
            continue
        if job in trials and job not in PILOT_REPLACED:
            continue
        reward = float(rec.get("reward_mean") or 0.0)
        trials[job] = {
            "job": job,
            "harness": h,
            "task": t,
            "source": "stage2_60m",
            "reward": reward,
            "exception_type": rec.get("exception_type"),
            "proxy": agg_proxy(stage2_by_tag[job]),
            "job_dir": str(STAGE2_JOBS / job) if (STAGE2_JOBS / job).is_dir() else None,
        }

    # Audit passing trials missing verdicts
    to_audit: list[tuple[str, str, pathlib.Path, pathlib.Path]] = []
    for job, info in sorted(trials.items()):
        if info["reward"] <= 0:
            info["agy_verdict"] = "N/A"
            continue
        # Reuse existing pilot PASS audit if source is pilot_45m
        pa = PILOT_AUDITS / f"{job}.json"
        sa = STAGE2_AUDITS / f"{job}.json"
        if info["source"] == "pilot_45m" and pa.exists():
            info["agy_verdict"] = json.loads(pa.read_text()).get("verdict")
            continue
        if sa.exists():
            info["agy_verdict"] = json.loads(sa.read_text()).get("verdict")
            continue
        if info["job_dir"]:
            traj = find_trajectory(pathlib.Path(info["job_dir"]))
            if traj:
                to_audit.append((job, info["task"], traj, sa))
            else:
                info["agy_verdict"] = "NO_TRAJECTORY"
        else:
            info["agy_verdict"] = "NOT_PULLED"

    if to_audit and not skip_audit:
        print(f"Running agy_judge.py on {len(to_audit)} new passing trials (max_workers=3)...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for job, verdict in pool.map(audit_one, to_audit):
                print(f"  audit {job}: {verdict}")
                trials[job]["agy_verdict"] = verdict

    # Build per-harness summary
    by_task: dict[str, set[str]] = collections.defaultdict(set)
    for info in trials.values():
        by_task[info["task"]].add(info["harness"])
    paired_tasks = sorted(t for t, hs in by_task.items() if len(hs) == 4)

    summary = {}
    for h in HARNESSES:
        ht = [x for x in trials.values() if x["harness"] == h]
        paired = [x for x in ht if x["task"] in paired_tasks]
        costs = [x["proxy"]["cost_usd"] for x in ht]
        summary[h] = {
            "completed_trials": len(ht),
            "raw_pass": sum(1 for x in ht if x["reward"] == 1.0),
            "adj_pass": sum(1 for x in ht if x["reward"] == 1.0 and x.get("agy_verdict") == "PASS"),
            "flagged_fail_audit": sum(1 for x in ht if x.get("agy_verdict") == "FAIL"),
            "agent_timeouts": sum(1 for x in ht if x.get("exception_type") == "AgentTimeoutError"),
            "paired_n": len(paired),
            "paired_raw_pass": sum(1 for x in paired if x["reward"] == 1.0),
            "paired_adj_pass": sum(1 for x in paired if x["reward"] == 1.0 and x.get("agy_verdict") == "PASS"),
            "total_usd": round(sum(costs), 4),
            "mean_usd": round(statistics.mean(costs), 4) if costs else 0.0,
            "http_403": sum(x["proxy"]["http_403"] for x in ht),
            "errors": sum(x["proxy"]["errors"] for x in ht),
            "api_min_total": round(sum(x["proxy"]["elapsed_min"] for x in ht), 1),
        }

    gross_pilot_usd = round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in pilot_recs), 4)
    gross_stage2_usd = round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in stage2_recs), 4)

    board = {
        "gross_pilot_usd": gross_pilot_usd,
        "gross_stage2_usd": gross_stage2_usd,
        "gross_total_usd": round(gross_pilot_usd + gross_stage2_usd, 4),
        "est_remaining_of_75_usd": round(75.0 - gross_pilot_usd - gross_stage2_usd, 4),
        "paired_tasks_count": len(paired_tasks),
        "paired_tasks": paired_tasks,
        "per_harness": summary,
        "trials": sorted(trials.values(), key=lambda x: (x["task"], x["harness"])),
    }
    out_path = STAGE2_DIR / "scoreboard.json"
    out_path.write_text(json.dumps(board, indent=2) + "\n")
    print(f"\nWrote {out_path}")
    print(f"Spend: pilot=${gross_pilot_usd:.4f} + stage2=${gross_stage2_usd:.4f} = ${gross_pilot_usd+gross_stage2_usd:.4f} (est rem of $75: ${board['est_remaining_of_75_usd']:.2f})")
    print(f"Paired 4-harness tasks completed: {len(paired_tasks)} / 35")
    for h in HARNESSES:
        s = summary[h]
        print(f"  {h:12s} paired={s['paired_adj_pass']}/{s['paired_n']} (raw {s['paired_raw_pass']}) total={s['adj_pass']}/{s['completed_trials']} to={s['agent_timeouts']} fail_audit={s['flagged_fail_audit']} usd=${s['total_usd']:.4f} 403={s['http_403']}")


if __name__ == "__main__":
    main()
