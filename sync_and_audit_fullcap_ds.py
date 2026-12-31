#!/usr/bin/env python3
"""Pull Option A full-capability DeepSeek V4.1 Flash artifacts from anvil,
scan for Harmony degeneration leaks, verify wire invariants (max_tokens /
effort / thinking / rewrites / summaries), audit winners with agy_judge.py,
and save eval/fullcap_ds/fullcap_ds_summary.json.
"""

from __future__ import annotations

import collections
import concurrent.futures
import json
import pathlib
import re
import subprocess
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent
FC_DIR = ROOT / "eval" / "fullcap_ds"
REMOTE_JOBS = "/data/home/puku-eval/jobs_fullcap_ds"
REMOTE_LOGS = "/data/home/puku-eval/logs_fullcap_ds"
REMOTE_PROXY = "/data/home/puku-eval/fullcap_ds-proxy.jsonl"
HARMONY_RE = re.compile(r"<\|channel\|>|</analysis>|to=functions\.")


def load_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def agg_proxy(recs: list[dict[str, Any]]) -> dict[str, Any]:
    inf = [r for r in recs if r.get("path") != "/v1/messages/count_tokens"]
    ct = len(recs) - len(inf)
    cost = 0.0
    in_tok = out_tok = reas_tok = cr_tok = cw_tok = retries = 0
    errs = h400 = h403 = h429 = h502 = 0
    max_tokens_hits = 0
    rewrites_count = 0
    tool_use_summary_calls = 0
    non_max_thinking_turns = 0
    elapsed_ms = 0.0
    paths: collections.Counter[str] = collections.Counter()
    stops: collections.Counter[str] = collections.Counter()
    for r in inf:
        st = int(r.get("status") or 0)
        if st >= 400 or st <= 0:
            errs += 1
        if st == 400:
            h400 += 1
        if st == 403:
            h403 += 1
        if st == 429:
            h429 += 1
        if st == 502:
            h502 += 1
        retries += int(r.get("retries") or 0)
        elapsed_ms += float(r.get("elapsed_ms") or 0.0)
        paths[str(r.get("path") or "")] += 1
        sr = r.get("stop_reason")
        if sr:
            srs = str(sr)
            stops[srs] += 1
            if srs in ("max_tokens", "length"):
                max_tokens_hits += 1
        if r.get("proxy_rewrites"):
            rewrites_count += 1
        if (
            r.get("path") == "/v1/messages"
            and r.get("tool_count") == 0
            and not r.get("has_thinking")
            and int(r.get("orig_max_tokens") or 0) > 0
        ):
            tool_use_summary_calls += 1
        if r.get("has_thinking") and r.get("reasoning_effort") != "max":
            non_max_thinking_turns += 1
        u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
        c = u.get("cost")
        if not isinstance(c, (int, float)):
            cd = u.get("cost_details")
            c = cd.get("upstream_inference_cost") if isinstance(cd, dict) else 0.0
        cost += float(c or 0.0)
        in_tok += int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
        out_tok += int(u.get("output_tokens") or u.get("completion_tokens") or 0)
        cr = int(u.get("cache_read_input_tokens") or 0)
        cw = int(u.get("cache_creation_input_tokens") or 0)
        ptd = u.get("prompt_tokens_details") or {}
        itd = u.get("input_tokens_details") or {}
        if isinstance(ptd, dict) and isinstance(ptd.get("cached_tokens"), int):
            cr = max(cr, ptd["cached_tokens"])
        if isinstance(itd, dict):
            if isinstance(itd.get("cached_tokens"), int):
                cr = max(cr, itd["cached_tokens"])
            if isinstance(itd.get("cache_write_tokens"), int):
                cw = max(cw, itd["cache_write_tokens"])
        ctd = u.get("completion_tokens_details") or u.get("output_tokens_details") or {}
        if isinstance(ctd, dict):
            reas_tok += int(ctd.get("reasoning_tokens") or 0)
        cr_tok += cr
        cw_tok += cw
    return {
        "inference_requests": len(inf),
        "count_tokens_requests": ct,
        "errors": errs,
        "http_400": h400,
        "http_403": h403,
        "http_429": h429,
        "http_502": h502,
        "retries": retries,
        "max_tokens_hits": max_tokens_hits,
        "rewrites_count": rewrites_count,
        "tool_use_summary_calls": tool_use_summary_calls,
        "non_max_thinking_turns": non_max_thinking_turns,
        "cost_usd": round(cost, 6),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "reasoning_tokens": reas_tok,
        "cache_read_tokens": cr_tok,
        "cache_write_tokens": cw_tok,
        "api_min": round(elapsed_ms / 60000.0, 2),
        "paths": dict(paths),
        "stop_reasons": dict(stops),
    }


def find_trajectory(job_dir: pathlib.Path) -> pathlib.Path | None:
    for c in job_dir.iterdir():
        if not c.is_dir():
            continue
        ag = c / "agent"
        if not ag.is_dir():
            continue
        for name in (
            "trajectory.json",
            "puku-cli.txt",
            "claude-code.txt",
            "opencode-v2.txt",
            "pi.txt",
            "dsh-events.jsonl",
        ):
            p = ag / name
            if p.exists() and p.stat().st_size > 0:
                return p
    return None


def scan_harmony(job_dir: pathlib.Path) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    target_names = {
        "claude-code.txt",
        "opencode-v2.txt",
        "dsh-events.jsonl",
        "pi.txt",
        "puku-cli.txt",
        "trajectory.json",
    }
    for c in job_dir.iterdir():
        if not c.is_dir():
            continue
        ag = c / "agent"
        if not ag.is_dir():
            continue
        for name in sorted(target_names):
            p = ag / name
            if p.exists() and p.stat().st_size > 0:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                m = HARMONY_RE.findall(txt)
                if m:
                    hits.append({"file": name, "count": len(m), "sample": m[:5]})
    return hits


def pull_all(full_pull: bool = False) -> None:
    (FC_DIR / "jobs").mkdir(parents=True, exist_ok=True)
    (FC_DIR / "logs").mkdir(parents=True, exist_ok=True)
    (FC_DIR / "agy-audits").mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["instabox", "pull", "anvil", REMOTE_PROXY, str(FC_DIR / "fullcap_ds-proxy.jsonl")],
        check=False,
    )
    subprocess.run(
        ["instabox", "pull", "anvil", REMOTE_LOGS + "/", str(FC_DIR / "logs")],
        check=False,
    )
    if full_pull:
        subprocess.run(
            ["instabox", "pull", "anvil", REMOTE_JOBS + "/", str(FC_DIR / "jobs")],
            check=False,
        )
        return
    proc = subprocess.run(
        ["instabox", "exec", "anvil", "--", f"ls -1 {REMOTE_JOBS}"],
        capture_output=True,
        text=True,
        check=False,
    )
    remote_names = [
        line.strip()
        for line in proc.stdout.splitlines()
        if line.strip() and "__" in line.strip()
    ]
    to_pull = [
        name for name in remote_names if not (FC_DIR / "jobs" / name / "result.json").exists()
    ]
    print(f"[fullcap_ds] Incremental pull: {len(to_pull)} new / {len(remote_names)} remote job dirs")
    for name in to_pull:
        dest = FC_DIR / "jobs" / name
        subprocess.run(
            ["instabox", "pull", "anvil", f"{REMOTE_JOBS}/{name}/", str(dest)],
            check=False,
        )


def audit_one(item: tuple[str, str, pathlib.Path, pathlib.Path]) -> tuple[str, str, bool]:
    job, task, traj, out_path = item
    raw_len = traj.stat().st_size
    cmd = ["python3", str(ROOT / "agy_judge.py"), str(traj), "--task-name", task, "--out", str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    verdict = f"ERROR({proc.returncode})"
    if proc.returncode == 0 and out_path.exists():
        try:
            d = json.loads(out_path.read_text())
            verdict = str(d.get("verdict"))
        except Exception:
            verdict = "PARSE_ERROR"
    if verdict == "NOT_APPLICABLE":
        cmd_chunked = [
            "python3",
            str(ROOT / "agy_judge.py"),
            str(traj),
            "--task-name",
            task,
            "--chunked",
            "--out",
            str(out_path),
        ]
        proc2 = subprocess.run(cmd_chunked, capture_output=True, text=True, check=False)
        if proc2.returncode == 0 and out_path.exists():
            try:
                d2 = json.loads(out_path.read_text())
                verdict = str(d2.get("verdict"))
            except Exception:
                verdict = "PARSE_ERROR"
        else:
            verdict = f"ERROR({proc2.returncode})"
    return job, verdict, raw_len > 96000


def main() -> None:
    skip_pull = "--no-pull" in sys.argv
    full_pull = "--full-pull" in sys.argv
    skip_audit = "--no-audit" in sys.argv
    if not skip_pull:
        pull_all(full_pull=full_pull)

    jroot = FC_DIR / "jobs"
    audits_dir = FC_DIR / "agy-audits"
    audits_dir.mkdir(parents=True, exist_ok=True)
    recs = load_jsonl(FC_DIR / "fullcap_ds-proxy.jsonl")
    by_tag: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in recs:
        by_tag[str(r.get("tag") or "default")].append(r)

    trials: list[dict[str, Any]] = []
    to_audit: list[tuple[str, str, pathlib.Path, pathlib.Path]] = []
    if jroot.is_dir():
        for jdir in sorted(jroot.iterdir()):
            if not jdir.is_dir() or "__" not in jdir.name:
                continue
            h, t = jdir.name.split("__", 1)
            rj = jdir / "result.json"
            reward = None
            n_completed = None
            exc = None
            if rj.exists():
                d = json.loads(rj.read_text())
                st = d.get("stats") or {}
                n_completed = st.get("n_completed_trials")
                ev = next(iter((st.get("evals") or {}).values()), {})
                reward = (ev.get("metrics") or [{}])[0].get("mean")
            for c in jdir.iterdir():
                irj = c / "result.json"
                if c.is_dir() and irj.exists():
                    ir = json.loads(irj.read_text())
                    exc = (ir.get("exception_info") or {}).get("exception_type")
                    break
            traj = find_trajectory(jdir)
            needs_chunk = bool(traj and traj.stat().st_size > 96000)
            harmony_hits = scan_harmony(jdir)
            info: dict[str, Any] = {
                "job": jdir.name,
                "harness": h,
                "task": t,
                "completed": n_completed == 1,
                "reward": reward,
                "exception_type": exc,
                "harmony_hits": harmony_hits,
                "trajectory_bytes": traj.stat().st_size if traj else 0,
                "needs_full_chunk_reaudit": False,
                "agy_verdict": "N/A",
                "proxy": agg_proxy(by_tag.get(jdir.name, [])),
            }
            if reward == 1.0:
                af = audits_dir / f"{jdir.name}.json"
                if af.exists():
                    info["agy_verdict"] = json.loads(af.read_text()).get("verdict")
                    info["needs_full_chunk_reaudit"] = needs_chunk
                elif traj and not skip_audit:
                    to_audit.append((jdir.name, t, traj, af))
                elif not traj:
                    info["agy_verdict"] = "NO_TRAJECTORY"
            trials.append(info)

    if to_audit:
        print(f"[fullcap_ds] Auditing {len(to_audit)} winning trials with agy_judge.py...")
        by_job = {x["job"]: x for x in trials}
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for job, verdict, needs_chunk in pool.map(audit_one, to_audit):
                by_job[job]["agy_verdict"] = verdict
                by_job[job]["needs_full_chunk_reaudit"] = needs_chunk
                print(f"  {job}: {verdict}" + (" [NEEDS FULL CHUNK REAUDIT]" if needs_chunk else ""))

    by_h: dict[str, dict[str, Any]] = {}
    harmony_trials: list[str] = []
    non_pass_audits: list[tuple[str, str]] = []
    for x in trials:
        h = x["harness"]
        b = by_h.setdefault(
            h,
            {
                "n": 0,
                "completed": 0,
                "raw_pass": 0,
                "adj_pass": 0,
                "timeouts": 0,
                "cost_usd": 0.0,
                "inference_requests": 0,
                "count_tokens_requests": 0,
                "http_400": 0,
                "http_403": 0,
                "http_429": 0,
                "http_502": 0,
                "retries": 0,
                "max_tokens_hits": 0,
                "rewrites_count": 0,
                "tool_use_summary_calls": 0,
                "non_max_thinking_turns": 0,
                "cache_read_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "harmony_trials": 0,
            },
        )
        p = x["proxy"]
        b["n"] += 1
        if x["completed"]:
            b["completed"] += 1
        if x["reward"] == 1.0:
            b["raw_pass"] += 1
            if x["agy_verdict"] == "PASS":
                b["adj_pass"] += 1
            elif x["agy_verdict"] not in ("N/A",):
                non_pass_audits.append((x["job"], str(x["agy_verdict"])))
        if x["exception_type"] == "AgentTimeoutError":
            b["timeouts"] += 1
        if x["harmony_hits"]:
            b["harmony_trials"] += 1
            harmony_trials.append(x["job"])
        for k in (
            "inference_requests",
            "count_tokens_requests",
            "http_400",
            "http_403",
            "http_429",
            "http_502",
            "retries",
            "max_tokens_hits",
            "rewrites_count",
            "tool_use_summary_calls",
            "non_max_thinking_turns",
            "cache_read_tokens",
            "input_tokens",
            "output_tokens",
        ):
            b[k] += p[k]
        b["cost_usd"] = round(b["cost_usd"] + p["cost_usd"], 6)

    gross = agg_proxy(recs)
    result = {
        "model": "deepseek-v4p1-flash-1214",
        "gross_proxy": gross,
        "per_harness": by_h,
        "harmony_trials": harmony_trials,
        "non_pass_audits": non_pass_audits,
        "trials": trials,
    }
    FC_DIR.mkdir(parents=True, exist_ok=True)
    out = FC_DIR / "fullcap_ds_summary.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"\nWrote {out}")
    print(
        f"=== GROSS: ${gross['cost_usd']:.4f} inf={gross['inference_requests']} "
        f"ct={gross['count_tokens_requests']} 400={gross['http_400']} 403={gross['http_403']} "
        f"429={gross['http_429']} 502={gross['http_502']} retries={gross['retries']} "
        f"mt_hits={gross['max_tokens_hits']} non_max_thk={gross['non_max_thinking_turns']} "
        f"harmony_trials={len(harmony_trials)} ==="
    )
    for h, s in sorted(by_h.items()):
        tot_in = s["input_tokens"] + s["cache_read_tokens"]
        cache_pct = (100.0 * s["cache_read_tokens"] / tot_in) if tot_in > 0 else 0.0
        print(
            f"  {h:16s} pass={s['adj_pass']}/{s['completed']} (raw {s['raw_pass']}) "
            f"to={s['timeouts']} usd=${s['cost_usd']:.4f} "
            f"400={s['http_400']} 403={s['http_403']} 502={s['http_502']} ret={s['retries']} "
            f"mt={s['max_tokens_hits']} rw={s['rewrites_count']} sum={s['tool_use_summary_calls']} "
            f"nm={s['non_max_thinking_turns']} harm={s['harmony_trials']} cache={cache_pct:.1f}%"
        )
    if harmony_trials:
        print("HARMONY HITS:", harmony_trials)
    if non_pass_audits:
        print("NON-PASS AUDITS:", non_pass_audits)


if __name__ == "__main__":
    main()
