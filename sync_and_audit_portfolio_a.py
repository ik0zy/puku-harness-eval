#!/usr/bin/env python3
"""Pull Portfolio A jobs/logs/proxy JSONLs from anvil, audit winners with agy_judge.py,
and summarize token/cost/error metrics across Anthropic, OpenAI Chat, and OpenAI Responses wires.
"""

from __future__ import annotations

import collections
import concurrent.futures
import json
import pathlib
import subprocess
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent
PA_DIR = ROOT / "eval" / "portfolio_a"
MODES = {
    "ds": {
        "remote_jobs": "/data/home/puku-eval/jobs_portfolio_a_ds",
        "remote_logs": "/data/home/puku-eval/logs_portfolio_a_ds",
        "remote_proxy": "/data/home/puku-eval/portfolio_a_ds-proxy.jsonl",
        "model": "deepseek-v4p1-flash-1214",
    },
    "luna": {
        "remote_jobs": "/data/home/puku-eval/jobs_portfolio_a_luna",
        "remote_logs": "/data/home/puku-eval/logs_portfolio_a_luna",
        "remote_proxy": "/data/home/puku-eval/portfolio_a_luna-proxy.jsonl",
        "model": "gpt-6-luna",
    },
}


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
    errs = h403 = h502 = 0
    elapsed_ms = 0.0
    paths: collections.Counter[str] = collections.Counter()
    stops: collections.Counter[str] = collections.Counter()
    for r in inf:
        st = int(r.get("status") or 0)
        if st >= 400 or st <= 0:
            errs += 1
        if st == 403:
            h403 += 1
        if st == 502:
            h502 += 1
        retries += int(r.get("retries") or 0)
        elapsed_ms += float(r.get("elapsed_ms") or 0.0)
        paths[str(r.get("path") or "")] += 1
        if r.get("stop_reason"):
            stops[str(r["stop_reason"])] += 1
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
        "http_403": h403,
        "http_502": h502,
        "retries": retries,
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
        for name in ("trajectory.json", "puku-cli.txt", "claude-code.txt", "opencode-v2.txt", "pi.txt", "dsh-events.jsonl"):
            p = ag / name
            if p.exists() and p.stat().st_size > 0:
                return p
    return None


def pull_mode(mode: str) -> None:
    cfg = MODES[mode]
    mdir = PA_DIR / mode
    (mdir / "jobs").mkdir(parents=True, exist_ok=True)
    (mdir / "logs").mkdir(parents=True, exist_ok=True)
    (mdir / "agy-audits").mkdir(parents=True, exist_ok=True)
    subprocess.run(["instabox", "pull", "anvil", cfg["remote_proxy"], str(mdir / f"{mode}-proxy.jsonl")], check=False)
    subprocess.run(["instabox", "pull", "anvil", cfg["remote_logs"] + "/", str(mdir / "logs")], check=False)
    subprocess.run(["instabox", "pull", "anvil", cfg["remote_jobs"] + "/", str(mdir / "jobs")], check=False)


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
    return job, verdict, raw_len > 96000


def summarize_mode(mode: str, skip_audit: bool = False) -> dict[str, Any]:
    cfg = MODES[mode]
    mdir = PA_DIR / mode
    jroot = mdir / "jobs"
    audits_dir = mdir / "agy-audits"
    recs = load_jsonl(mdir / f"{mode}-proxy.jsonl")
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
            info: dict[str, Any] = {
                "job": jdir.name,
                "harness": h,
                "task": t,
                "completed": n_completed == 1,
                "reward": reward,
                "exception_type": exc,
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
        print(f"[{mode}] Auditing {len(to_audit)} winning trials with agy_judge.py...")
        by_job = {x["job"]: x for x in trials}
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for job, verdict, needs_chunk in pool.map(audit_one, to_audit):
                by_job[job]["agy_verdict"] = verdict
                by_job[job]["needs_full_chunk_reaudit"] = needs_chunk
                print(f"  {job}: {verdict}" + (" [NEEDS FULL CHUNK REAUDIT]" if needs_chunk else ""))

    by_h: dict[str, dict[str, Any]] = {}
    for x in trials:
        h = x["harness"]
        b = by_h.setdefault(h, {"n": 0, "completed": 0, "raw_pass": 0, "adj_pass": 0, "timeouts": 0, "cost_usd": 0.0, "http_403": 0, "retries": 0})
        b["n"] += 1
        if x["completed"]:
            b["completed"] += 1
        if x["reward"] == 1.0:
            b["raw_pass"] += 1
            if x["agy_verdict"] == "PASS":
                b["adj_pass"] += 1
        if x["exception_type"] == "AgentTimeoutError":
            b["timeouts"] += 1
        b["cost_usd"] = round(b["cost_usd"] + x["proxy"]["cost_usd"], 6)
        b["http_403"] += x["proxy"]["http_403"]
        b["retries"] += x["proxy"]["retries"]

    gross = agg_proxy(recs)
    return {
        "mode": mode,
        "model": cfg["model"],
        "gross_proxy": gross,
        "per_harness": by_h,
        "trials": trials,
    }


def main() -> None:
    skip_pull = "--no-pull" in sys.argv
    skip_audit = "--no-audit" in sys.argv
    modes = [a for a in sys.argv[1:] if a in MODES] or ["ds", "luna"]
    results = {}
    for m in modes:
        if not skip_pull:
            pull_mode(m)
        results[m] = summarize_mode(m, skip_audit=skip_audit)
    PA_DIR.mkdir(parents=True, exist_ok=True)
    out = PA_DIR / "portfolio_a_summary.json"
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(f"\nWrote {out}")
    for m, r in results.items():
        gp = r["gross_proxy"]
        print(f"=== {m} ({r['model']}) gross=${gp['cost_usd']:.4f} inf_reqs={gp['inference_requests']} ct={gp['count_tokens_requests']} 403={gp['http_403']} retries={gp['retries']} ===")
        for h, s in sorted(r["per_harness"].items()):
            print(f"  {h:18s} pass={s['adj_pass']}/{s['completed']} (raw {s['raw_pass']}) to={s['timeouts']} usd=${s['cost_usd']:.4f} 403={s['http_403']} retries={s['retries']}")


if __name__ == "__main__":
    main()
