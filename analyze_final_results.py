#!/usr/bin/env python3
"""Authoritative statistical & forensic analysis of Terminal-Bench 4.1 4-harness eval.

Key integrity guarantees:
1. Strict 25 valid paired tasks (100 trials); excludes freecad-impeller and all 10
   infra/oracle-excluded tasks from headline metrics.
2. Exact timestamp-window proxy attribution using each retained trial's inner
   result.json [started_at - 5s, finished_at + 15s] so reruns are NEVER double-counted.
3. 100.000% penny-accurate reconciliation of pilot-proxy.jsonl + stage2-proxy.jsonl.
4. Full 100-trial forensic scans across primary trajectory/log files.
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import math
import pathlib
import random
import re
import statistics
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent
PILOT_DIR = ROOT / "eval" / "pilot"
STAGE2_DIR = ROOT / "eval" / "stage2"
STAGE2_JOBS = STAGE2_DIR / "jobs"
STAGE2_LOGS = STAGE2_DIR / "logs"
STAGE2_AUDITS = STAGE2_DIR / "agy-audits"
PILOT_AUDITS = PILOT_DIR / "agy-audits"
META_PATH = ROOT / "eval" / "task_metadata_35.json"

HARNESSES = ["opencode-v2", "claude-code", "puku-cli", "pi"]
PILOT_REPLACED = {
    "puku-cli__session-window-debug",
    "puku-cli__interleaved-vigenere",
    "puku-cli__sound-change-cascade",
}
PILOT_TASKS = {
    "session-window-debug",
    "cargo-flight-dispatch",
    "interleaved-vigenere",
    "embedding-drift-monitor",
    "sound-change-cascade",
}
CLEAN_RERUN_TAGS = {"claude-code__session-window-debug", "opencode-v2__session-window-debug"}
CLEAN_CUTOFF_TS = "2026-12-23T12:04:00Z"

VALID_TASKS = [
    "batched-eval-parity",
    "bun-sourcemap-leak",
    "cargo-flight-dispatch",
    "embedding-drift-monitor",
    "fin-saccr-rwa",
    "foodstuff-beta-activity",
    "freight-dispatch-shift",
    "glycan-ms2-elucidation",
    "heat-pump-warranty",
    "interleaved-vigenere",
    "kv-live-surgery",
    "mp-checkpoint-consolidation",
    "music-harmony",
    "mvcc-lsm-compaction",
    "ontology-kg-querying",
    "photonic-waveguide-routing",
    "production-planning",
    "react-lead-form",
    "retro-console-soc",
    "risk-scorer-replay",
    "rs-archive-clone",
    "session-window-debug",
    "shadow-relay",
    "sound-change-cascade",
    "wal-recovery-ordering",
]

EXCLUDED_TASKS = [
    ("roy-polymorph-cn", "TLS proxy SSL cert (Docker build)"),
    ("gsea-proteomics", "TLS proxy SSL cert (Docker build)"),
    ("atrx-vep-crispr", "TLS proxy SSL cert (Docker build)"),
    ("coq-block-bound", "TLS proxy SSL cert (Docker build)"),
    ("formal-crypto", "TLS proxy SSL cert (Docker build)"),
    ("vllm-deepseek-streaming", "Fixed 16 GiB / ENOSPC"),
    ("freecad-impeller", "Fixed 16 GiB / ENOSPC (verifier image)"),
    ("freecad-platform-drawing", "Fixed 16 GiB / ENOSPC (verifier image)"),
    ("freecad-spring-clip", "Oracle scored 0.0 on anvil"),
    ("nextjs-performance", "Oracle scored 0.0 on anvil"),
]

# Window 4 started at 2026-12-24T17:24:28Z with genuine client User-Agent forwarding in arena_proxy.py
UA_PATCH_TS = "2026-12-24T17:24:28Z"


def parse_ts(s: str | None) -> float | None:
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        return dt.datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def load_proxy(path: pathlib.Path, source: str) -> list[dict[str, Any]]:
    out = []
    for idx, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
            r["_src"] = source
            r["_idx"] = idx
            r["_epoch"] = parse_ts(r.get("ts"))
            out.append(r)
        except Exception:
            continue
    return out


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def bootstrap_rate_ci(vals: list[int], n_boot: int = 10000, seed: int = 42) -> list[float]:
    rng = random.Random(seed)
    n = len(vals)
    means = sorted(sum(rng.choices(vals, k=n)) / n for _ in range(n_boot))
    return [round(means[int(0.025 * n_boot)], 4), round(means[int(0.975 * n_boot)], 4)]


def bootstrap_diff_ci(a: list[int], b: list[int], n_boot: int = 10000, seed: int = 42) -> list[float]:
    rng = random.Random(seed)
    n = len(a)
    diffs = [ai - bi for ai, bi in zip(a, b)]
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(n_boot))
    return [round(means[int(0.025 * n_boot)], 4), round(means[int(0.975 * n_boot)], 4)]


def exact_mcnemar_p(a_only: int, b_only: int) -> float:
    n = a_only + b_only
    if n == 0:
        return 1.0
    k = min(a_only, b_only)
    p_tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, round(2.0 * p_tail, 6))


def is_thinking_req(rec: dict[str, Any]) -> bool:
    if "has_thinking" in rec:
        return bool(rec["has_thinking"])
    return "thinking" in (rec.get("in_keys") or [])


def cochrans_q(matrix: list[list[int]], n_perm: int = 100000, seed: int = 42) -> dict[str, Any]:
    """Omnibus Cochran's Q test for k paired binary treatments across N tasks."""
    n = len(matrix)
    k = len(matrix[0])
    t_j = [sum(matrix[i][j] for i in range(n)) for j in range(k)]
    l_i = [sum(matrix[i]) for i in range(n)]
    t_bar = sum(t_j) / k
    denom = k * sum(l_i) - sum(li * li for li in l_i)
    if denom == 0:
        return {"Q": 0.0, "df": k - 1, "asymptotic_p": 1.0, "exact_perm_p": 1.0, "n_perm": n_perm}
    q_obs = k * (k - 1) * sum((tj - t_bar) ** 2 for tj in t_j) / denom
    # Exact chi-square survival function for df=3: erfc(sqrt(Q/2)) + sqrt(2Q/pi)*exp(-Q/2)
    p_asymp = math.erfc(math.sqrt(q_obs / 2.0)) + math.sqrt(2.0 * q_obs / math.pi) * math.exp(-q_obs / 2.0) if k == 4 else None
    rng = random.Random(seed)
    ge = 0
    for _ in range(n_perm):
        t_b = [0] * k
        for li in l_i:
            if li == k:
                for j in range(k):
                    t_b[j] += 1
            elif li > 0:
                for j in rng.sample(range(k), li):
                    t_b[j] += 1
        q_b = k * (k - 1) * sum((x - t_bar) ** 2 for x in t_b) / denom
        if q_b >= q_obs - 1e-12:
            ge += 1
    return {
        "Q": round(q_obs, 4),
        "df": k - 1,
        "asymptotic_p": round(p_asymp, 6) if p_asymp is not None else None,
        "exact_perm_p": round((ge + 1) / (n_perm + 1), 6),
        "n_perm": n_perm,
    }


def summarize_reqs(recs: list[dict[str, Any]]) -> dict[str, Any]:
    ct_recs = [r for r in recs if r.get("path") == "/v1/messages/count_tokens"]
    inf_recs = [r for r in recs if r.get("path") != "/v1/messages/count_tokens"]

    cost = sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in inf_recs)
    in_tok = sum(int((r.get("usage") or {}).get("input_tokens") or 0) for r in inf_recs)
    cr_tok = sum(int((r.get("usage") or {}).get("cache_read_input_tokens") or 0) for r in inf_recs)
    out_tok = sum(int((r.get("usage") or {}).get("output_tokens") or 0) for r in inf_recs)
    ms = sum(float(r.get("elapsed_ms") or 0.0) for r in inf_recs)
    status_counts = collections.Counter(str(r.get("status")) for r in inf_recs)
    stop_counts = collections.Counter(str(r.get("stop_reason")) for r in inf_recs if r.get("stop_reason") is not None)
    errs = sum(1 for r in inf_recs if (r.get("status") or 0) >= 400 or (r.get("status") or 0) <= 0)
    h403 = sum(1 for r in inf_recs if r.get("status") == 403)
    h502 = sum(1 for r in inf_recs if r.get("status") == 502)
    h400 = sum(1 for r in inf_recs if r.get("status") == 400)
    th = [r for r in inf_recs if is_thinking_req(r)]
    nth = [r for r in inf_recs if not is_thinking_req(r)]
    haiku_title = [r for r in inf_recs if r.get("orig_model") == "claude-haiku-5-5"]
    main_calls = [
        r for r in inf_recs
        if r.get("status") == 200
        and r.get("orig_model") != "claude-haiku-5-5"
        and "tools" in (r.get("in_keys") or [])
    ]
    ft_total = None
    ft_uncached = None
    if main_calls:
        u0 = main_calls[0].get("usage") or {}
        ft_uncached = int(u0.get("input_tokens") or 0)
        ft_total = ft_uncached + int(u0.get("cache_read_input_tokens") or 0)
    max_prompt = max(
        (
            int((r.get("usage") or {}).get("input_tokens") or 0)
            + int((r.get("usage") or {}).get("cache_read_input_tokens") or 0)
            for r in main_calls
        ),
        default=0,
    )
    cache_denom = in_tok + cr_tok
    return {
        "requests": len(inf_recs),
        "count_tokens_reqs": len(ct_recs),
        "count_tokens_reported_tokens": sum(int((r.get("usage") or {}).get("input_tokens") or 0) for r in ct_recs),
        "haiku_title_reqs": len(haiku_title),
        "thinking_reqs": len(th),
        "non_thinking_reqs": len(nth),
        "errors": errs,
        "http_403": h403,
        "http_502": h502,
        "http_400": h400,
        "non_thinking_errors": sum(1 for r in nth if (r.get("status") or 0) >= 400 or (r.get("status") or 0) <= 0),
        "non_thinking_403": sum(1 for r in nth if r.get("status") == 403),
        "non_thinking_cost_usd": round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in nth), 6),
        "non_thinking_min": round(sum(float(r.get("elapsed_ms") or 0.0) for r in nth) / 60000.0, 2),
        "thinking_cost_usd": round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in th), 6),
        "thinking_min": round(sum(float(r.get("elapsed_ms") or 0.0) for r in th) / 60000.0, 2),
        "cost_usd": round(cost, 6),
        "input_tokens": in_tok,
        "cache_read_tokens": cr_tok,
        "output_tokens": out_tok,
        "cache_hit_ratio": round(cr_tok / cache_denom, 4) if cache_denom > 0 else 0.0,
        "api_min": round(ms / 60000.0, 2),
        "stop_reasons": dict(stop_counts),
        "status_counts": dict(status_counts),
        "first_turn_input_tokens": ft_uncached,
        "first_turn_total_prompt_tokens": ft_total,
        "max_prompt_any_turn": max_prompt,
        "max_tokens_hits": stop_counts.get("max_tokens", 0),
    }


def find_inner_dir(job_dir: pathlib.Path) -> pathlib.Path | None:
    for c in job_dir.iterdir():
        if c.is_dir() and (c / "result.json").exists():
            return c
    return None


def find_agent_files(inner: pathlib.Path, harness: str) -> tuple[pathlib.Path | None, pathlib.Path | None]:
    ag = inner / "agent"
    if not ag.is_dir():
        return None, None
    traj = ag / "trajectory.json"
    raw = ag / f"{harness}.txt"
    return (traj if traj.exists() else None), (raw if raw.exists() else None)


def scan_trial_forensics(inner: pathlib.Path, harness: str) -> dict[str, Any]:
    traj_p, raw_p = find_agent_files(inner, harness)
    # Use raw stdout stream for text-level checks (always present), plus trajectory.json if present
    scan_paths = [p for p in (raw_p, traj_p) if p is not None]
    raw_txt = raw_p.read_text(encoding="utf-8", errors="ignore") if raw_p else ""
    traj_txt = traj_p.read_text(encoding="utf-8", errors="ignore") if traj_p else ""
    combined = raw_txt if raw_txt else traj_txt

    # Harmony degeneration patterns
    ch_cnt = combined.count("<|channel|>")
    an_cnt = combined.count("</analysis>")
    fn_cnt = combined.count("to=functions.")
    harmony_any = (ch_cnt > 0 or an_cnt > 0 or fn_cnt > 0)

    # Also check raw_txt specifically vs traj_txt (in case one encodes escapes)
    if harness in ("claude-code", "opencode-v2", "pi") and traj_txt:
        ch_cnt = max(ch_cnt, traj_txt.count("<|channel|>"))
        an_cnt = max(an_cnt, traj_txt.count("</analysis>"))
        fn_cnt = max(fn_cnt, traj_txt.count("to=functions."))
        harmony_any = (ch_cnt > 0 or an_cnt > 0 or fn_cnt > 0)

    out: dict[str, Any] = {
        "harmony_channel": ch_cnt,
        "harmony_end_analysis": an_cnt,
        "harmony_to_functions": fn_cnt,
        "harmony_detected": harmony_any,
        "puku_output_token_exceeded": False,
        "puku_reported_cost_usd": None,
        "opencode_websearch_cancel": False,
        "opencode_output_limit_abort": False,
        "opencode_provider_auth_403": False,
        "pi_stop_reason_length": 0,
        "pi_stop_reason_length_ended_last": False,
    }

    if harness == "puku-cli" and raw_txt:
        if "32000 output token maximum" in raw_txt or "OutputTokenExceeded" in raw_txt or "exceeded the 32000" in raw_txt:
            out["puku_output_token_exceeded"] = True
        for line in reversed(raw_txt.splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("type") == "result" and obj.get("total_cost_usd") is not None:
                out["puku_reported_cost_usd"] = float(obj["total_cost_usd"])
                break

    if harness == "opencode-v2" and raw_txt:
        if "Cancelled a request for input this run cannot answer" in raw_txt:
            out["opencode_websearch_cancel"] = True
        if "Response still truncated after two output token limit continuations" in raw_txt:
            out["opencode_output_limit_abort"] = True
        if '"type":"error"' in raw_txt and ("provider.auth" in raw_txt or "HTTP 403" in raw_txt):
            out["opencode_provider_auth_403"] = True

    if harness == "pi" and raw_txt:
        last_stop = None
        cnt = 0
        for line in raw_txt.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("type") == "message_end":
                msg = obj.get("message") or {}
                sr = msg.get("stopReason")
                if msg.get("role") == "assistant" and sr is not None:
                    last_stop = sr
                    if sr == "length":
                        cnt += 1
        out["pi_stop_reason_length"] = cnt
        out["pi_stop_reason_length_ended_last"] = (last_stop == "length")

    return out


def main() -> None:
    assert len(VALID_TASKS) == 25
    meta_all = json.loads(META_PATH.read_text())["tasks"]

    pilot_recs = load_proxy(PILOT_DIR / "pilot-proxy.jsonl", "pilot")
    stage2_recs = load_proxy(STAGE2_DIR / "stage2-proxy.jsonl", "stage2")
    all_recs = pilot_recs + stage2_recs

    gross_pilot_usd = round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in pilot_recs), 6)
    gross_stage2_usd = round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in stage2_recs), 6)
    gross_total_usd = round(gross_pilot_usd + gross_stage2_usd, 6)

    # Track matched proxy records by (src, idx) to assert ZERO double-counting
    matched_keys: dict[tuple[str, int], str] = {}
    trials: dict[str, dict[str, Any]] = {}
    versions_by_harness: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    version_wins_by_harness: dict[str, dict[str, list[int]]] = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))

    for task in VALID_TASKS:
        for h in HARNESSES:
            job = f"{h}__{task}"
            if task in PILOT_TASKS and job not in PILOT_REPLACED:
                source = "pilot_45m"
                job_dir = PILOT_DIR / job
                pool = pilot_recs
            else:
                source = "stage2_60m"
                job_dir = STAGE2_JOBS / job
                pool = stage2_recs

            inner = find_inner_dir(job_dir)
            if inner is None:
                raise RuntimeError(f"Missing inner result.json for {job} in {job_dir}")
            ir = json.loads((inner / "result.json").read_text())
            tr = json.loads((job_dir / "result.json").read_text())
            ev = next(iter((tr.get("stats") or {}).get("evals", {}).values()), {})
            reward = float((ev.get("metrics") or [{}])[0].get("mean") or 0.0)
            exc_info = ir.get("exception_info") or {}
            exc_type = exc_info.get("exception_type")
            exc_msg = str(exc_info.get("exception_message") or "")[:300]

            ver_str = str((ir.get("agent_info") or {}).get("version") or "unknown")
            versions_by_harness[h][ver_str] += 1
            version_wins_by_harness[h][ver_str][0] += int(reward == 1.0)
            version_wins_by_harness[h][ver_str][1] += 1

            t_start = parse_ts(ir.get("started_at"))
            t_end = parse_ts(ir.get("finished_at"))
            ae = ir.get("agent_execution") or {}
            ae_start = parse_ts(ae.get("started_at"))
            ae_end = parse_ts(ae.get("finished_at"))
            wall_min = round((ae_end - ae_start) / 60.0, 2) if (ae_start and ae_end) else None

            # Match proxy records strictly inside trial window [started_at - 5s, finished_at + 15s]
            w_lo = (t_start - 5.0) if t_start else -1e18
            w_hi = (t_end + 15.0) if t_end else 1e18
            m_recs = [
                r for r in pool
                if str(r.get("tag") or "") == job
                and r["_epoch"] is not None
                and w_lo <= r["_epoch"] <= w_hi
            ]
            for r in m_recs:
                key = (r["_src"], r["_idx"])
                if key in matched_keys:
                    raise RuntimeError(f"Proxy record {key} double-matched: {matched_keys[key]} and {job}")
                matched_keys[key] = job

            # Integrity audit verdict
            agy_verdict = "N/A"
            agy_mode = None
            if reward == 1.0:
                audit_path = (PILOT_AUDITS / f"{job}.json") if source == "pilot_45m" else (STAGE2_AUDITS / f"{job}.json")
                if audit_path.exists():
                    ad = json.loads(audit_path.read_text())
                    agy_verdict = str(ad.get("verdict"))
                    agy_mode = ad.get("audit_mode", "standard_digest")
                else:
                    agy_verdict = "MISSING"

            ps = summarize_reqs(m_recs)
            forensics = scan_trial_forensics(inner, h)

            trials[job] = {
                "job": job,
                "harness": h,
                "agent_version": ver_str,
                "task": task,
                "source": source,
                "trial_dir": inner.name,
                "started_at": ir.get("started_at"),
                "finished_at": ir.get("finished_at"),
                "wall_min": wall_min,
                "reward": reward,
                "exception_type": exc_type,
                "exception_message": exc_msg if exc_type else None,
                "agy_verdict": agy_verdict,
                "agy_mode": agy_mode,
                "proxy": ps,
                "forensics": forensics,
            }

    # Reconcile 100.000% of pilot-proxy.jsonl + stage2-proxy.jsonl
    excluded_set = {t for t, _ in EXCLUDED_TASKS}
    buckets: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    unmatched_by_tag: dict[str, float] = collections.defaultdict(float)
    unmatched_counts: dict[str, int] = collections.defaultdict(int)
    for r in all_recs:
        key = (r["_src"], r["_idx"])
        tag = str(r.get("tag") or "")
        cost = float((r.get("usage") or {}).get("cost") or 0.0)
        if key in matched_keys:
            buckets["retained_25_task_clean"].append(r)
        elif r["_src"] == "pilot" and tag in CLEAN_RERUN_TAGS and (r.get("ts") or "") < CLEAN_CUTOFF_TS:
            buckets["pilot_aborted_rerun"].append(r)
        elif r["_src"] == "pilot" and tag in PILOT_REPLACED:
            buckets["pilot_replaced_puku_45m"].append(r)
        elif "__" in tag and tag.split("__", 1)[1] in excluded_set:
            buckets["excluded_tasks"].append(r)
        elif "__" in tag and tag.split("__", 1)[1] in VALID_TASKS:
            buckets["stage2_replaced_rerun"].append(r)
        else:
            buckets["other_unmatched"].append(r)
            unmatched_by_tag[tag] += cost
            unmatched_counts[tag] += 1

    bucket_usd = {k: round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in v), 6) for k, v in buckets.items()}
    bucket_reqs = {k: len(v) for k, v in buckets.items()}
    reconciled_sum = round(sum(bucket_usd.values()), 6)
    residual = round(gross_total_usd - reconciled_sum, 6)
    assert abs(residual) < 0.0001, f"Spend reconciliation residual too large: {residual}"

    stage2_replaced_by_tag: dict[str, dict[str, Any]] = {}
    for r in buckets["stage2_replaced_rerun"]:
        tname = str(r.get("tag") or "")
        entry = stage2_replaced_by_tag.setdefault(tname, {"reqs": 0, "usd": 0.0})
        entry["reqs"] += 1
        entry["usd"] += float((r.get("usage") or {}).get("cost") or 0.0)
    for entry in stage2_replaced_by_tag.values():
        entry["usd"] = round(entry["usd"], 6)

    # Per-harness gross spend across ALL proxy logs
    gross_by_harness = {}
    for h in HARNESSES:
        hrs = [r for r in all_recs if str(r.get("tag") or "").startswith(f"{h}__")]
        gross_by_harness[h] = {
            "requests": len(hrs),
            "cost_usd": round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in hrs), 4),
            "http_403": sum(1 for r in hrs if r.get("status") == 403),
        }

    # Per-harness 25-task aggregates + wire telemetry
    per_harness: dict[str, Any] = {}
    for h in HARNESSES:
        ht = [trials[f"{h}__{t}"] for t in VALID_TASKS]
        raw_vec = [1 if x["reward"] == 1.0 else 0 for x in ht]
        adj_vec = [1 if (x["reward"] == 1.0 and x["agy_verdict"] == "PASS") else 0 for x in ht]
        raw_pass = sum(raw_vec)
        adj_pass = sum(adj_vec)
        costs = [x["proxy"]["cost_usd"] for x in ht]
        total_usd = sum(costs)
        in_tok = sum(x["proxy"]["input_tokens"] for x in ht)
        cr_tok = sum(x["proxy"]["cache_read_tokens"] for x in ht)
        out_tok = sum(x["proxy"]["output_tokens"] for x in ht)
        wall_mins = [x["wall_min"] for x in ht if x["wall_min"] is not None]

        # Wire telemetry from Stage 2 proxy records matched to this harness's retained trials
        retained_keys = {
            (r["_src"], r["_idx"])
            for r in buckets["retained_25_task_clean"]
            if str(r.get("tag") or "").startswith(f"{h}__")
        }
        h_pb = [r for r in stage2_recs if (r["_src"], r["_idx"]) in retained_keys and "payload_bytes" in r and r.get("path") != "/v1/messages/count_tokens"]
        h_pb_th = [r for r in h_pb if is_thinking_req(r)]
        h_pb_nth = [r for r in h_pb if not is_thinking_req(r)]
        ft_toks = [x["proxy"]["first_turn_input_tokens"] for x in ht if x["proxy"]["first_turn_input_tokens"] is not None]
        ft_tot_toks = [x["proxy"]["first_turn_total_prompt_tokens"] for x in ht if x["proxy"]["first_turn_total_prompt_tokens"] is not None]
        max_prompt_any = max((x["proxy"]["max_prompt_any_turn"] for x in ht), default=0)
        mt_counts = dict(collections.Counter(r.get("max_tokens") for r in h_pb_th))
        vdist = dict(sorted(versions_by_harness[h].items()))
        vwins = {v: f"{wc[0]}/{wc[1]}" for v, wc in sorted(version_wins_by_harness[h].items())}

        per_harness[h] = {
            "version": "/".join(vdist.keys()),
            "versions_dist": vdist,
            "version_wins": vwins,
            "n_tasks": len(ht),
            "raw_pass": raw_pass,
            "raw_pass_rate": round(raw_pass / 25.0, 4),
            "raw_wilson_95": wilson_ci(raw_pass, 25),
            "raw_boot_95": bootstrap_rate_ci(raw_vec),
            "adj_pass": adj_pass,
            "adj_pass_rate": round(adj_pass / 25.0, 4),
            "adj_wilson_95": wilson_ci(adj_pass, 25),
            "adj_boot_95": bootstrap_rate_ci(adj_vec),
            "not_applicable_wins": sum(1 for x in ht if x["reward"] == 1.0 and x["agy_verdict"] == "NOT_APPLICABLE"),
            "fail_audit_wins": sum(1 for x in ht if x["agy_verdict"] == "FAIL"),
            "clean_total_usd": round(total_usd, 4),
            "clean_mean_usd": round(statistics.mean(costs), 4),
            "clean_median_usd": round(statistics.median(costs), 4),
            "clean_max_usd": round(max(costs), 4),
            "clean_usd_per_adj_pass": round(total_usd / adj_pass, 4) if adj_pass > 0 else None,
            "clean_usd_per_raw_pass": round(total_usd / raw_pass, 4) if raw_pass > 0 else None,
            "gross_all_attempts_usd": gross_by_harness[h]["cost_usd"],
            "requests_total": sum(x["proxy"]["requests"] for x in ht),
            "count_tokens_reqs": sum(x["proxy"]["count_tokens_reqs"] for x in ht),
            "count_tokens_reported_tokens": sum(x["proxy"]["count_tokens_reported_tokens"] for x in ht),
            "opencode_haiku_title_reqs": sum(x["proxy"]["haiku_title_reqs"] for x in ht),
            "thinking_reqs": sum(x["proxy"]["thinking_reqs"] for x in ht),
            "non_thinking_reqs": sum(x["proxy"]["non_thinking_reqs"] for x in ht),
            "non_thinking_cost_usd": round(sum(x["proxy"]["non_thinking_cost_usd"] for x in ht), 4),
            "non_thinking_min": round(sum(x["proxy"]["non_thinking_min"] for x in ht), 2),
            "non_thinking_403": sum(x["proxy"]["non_thinking_403"] for x in ht),
            "non_thinking_errors": sum(x["proxy"]["non_thinking_errors"] for x in ht),
            "input_tokens": in_tok,
            "cache_read_tokens": cr_tok,
            "output_tokens": out_tok,
            "cache_hit_ratio": round(cr_tok / (in_tok + cr_tok), 4) if (in_tok + cr_tok) > 0 else 0.0,
            "api_min_total": round(sum(x["proxy"]["api_min"] for x in ht), 2),
            "api_min_mean": round(sum(x["proxy"]["api_min"] for x in ht) / 25.0, 2),
            "wall_min_total": round(sum(wall_mins), 2),
            "wall_min_mean": round(statistics.mean(wall_mins), 2) if wall_mins else None,
            "agent_timeouts": sum(1 for x in ht if x["exception_type"] == "AgentTimeoutError"),
            "nonzero_exits": sum(1 for x in ht if x["exception_type"] == "NonZeroAgentExitCodeError"),
            "http_403": sum(x["proxy"]["http_403"] for x in ht),
            "http_502": sum(x["proxy"]["http_502"] for x in ht),
            "http_400": sum(x["proxy"]["http_400"] for x in ht),
            "total_proxy_errors": sum(x["proxy"]["errors"] for x in ht),
            "max_tokens_hits": sum(x["proxy"]["max_tokens_hits"] for x in ht),
            "first_turn_input_tokens_median": round(statistics.median(ft_toks)) if ft_toks else None,
            "first_turn_total_prompt_tokens_median": round(statistics.median(ft_tot_toks)) if ft_tot_toks else None,
            "first_turn_total_prompt_tokens_min": min(ft_tot_toks) if ft_tot_toks else None,
            "first_turn_total_prompt_tokens_max": max(ft_tot_toks) if ft_tot_toks else None,
            "max_prompt_any_turn": max_prompt_any,
            "wire_telemetry": {
                "thinking_max_tokens_dist": {str(k): v for k, v in sorted(mt_counts.items(), key=lambda kv: -kv[1])},
                "thinking_system_chars_median": round(statistics.median(r["system_chars"] for r in h_pb_th if "system_chars" in r)) if h_pb_th else None,
                "thinking_tool_count_median": round(statistics.median(r["tool_count"] for r in h_pb_th if "tool_count" in r)) if h_pb_th else None,
                "thinking_tool_count_max": max((r["tool_count"] for r in h_pb_th if "tool_count" in r), default=None),
                "non_thinking_system_chars_median": round(statistics.median(r["system_chars"] for r in h_pb_nth if "system_chars" in r)) if h_pb_nth else None,
                "non_thinking_tool_count_median": round(statistics.median(r["tool_count"] for r in h_pb_nth if "tool_count" in r)) if h_pb_nth else None,
                "sample_count_thinking": len(h_pb_th),
                "sample_count_non_thinking": len(h_pb_nth),
            },
            "harmony_trials": sum(1 for x in ht if x["forensics"]["harmony_detected"]),
            "harmony_tasks": [x["task"] for x in ht if x["forensics"]["harmony_detected"]],
        }

    # Pairwise statistical tests (all 6 pairs, using raw_pass — note if adj_pass differs!)
    pairwise = []
    for i in range(len(HARNESSES)):
        for j in range(i + 1, len(HARNESSES)):
            a, b = HARNESSES[i], HARNESSES[j]
            va = [1 if trials[f"{a}__{t}"]["reward"] == 1.0 else 0 for t in VALID_TASKS]
            vb = [1 if trials[f"{b}__{t}"]["reward"] == 1.0 else 0 for t in VALID_TASKS]
            both = sum(1 for x, y in zip(va, vb) if x == 1 and y == 1)
            a_only = sum(1 for x, y in zip(va, vb) if x == 1 and y == 0)
            b_only = sum(1 for x, y in zip(va, vb) if x == 0 and y == 1)
            neither = sum(1 for x, y in zip(va, vb) if x == 0 and y == 0)
            pairwise.append({
                "a": a,
                "b": b,
                "a_pass": sum(va),
                "b_pass": sum(vb),
                "diff_tasks": sum(va) - sum(vb),
                "diff_rate": round((sum(va) - sum(vb)) / 25.0, 4),
                "both_pass": both,
                "a_only": a_only,
                "b_only": b_only,
                "both_fail": neither,
                "mcnemar_exact_p": exact_mcnemar_p(a_only, b_only),
                "boot_diff_95_ci": bootstrap_diff_ci(va, vb),
                "a_only_tasks": [t for t, x, y in zip(VALID_TASKS, va, vb) if x == 1 and y == 0],
                "b_only_tasks": [t for t, x, y in zip(VALID_TASKS, va, vb) if x == 0 and y == 1],
            })

    # Holm-Bonferroni correction across the 6 baseline pairwise exact McNemar tests
    m_pairs = len(pairwise)
    running_max = 0.0
    for rank, p_item in enumerate(sorted(pairwise, key=lambda x: x["mcnemar_exact_p"])):
        adj = min(1.0, p_item["mcnemar_exact_p"] * (m_pairs - rank))
        running_max = max(running_max, adj)
        p_item["mcnemar_holm_p"] = round(running_max, 6)

    # Omnibus Cochran's Q test across all 4 harnesses (N=25)
    omnibus_matrix = [[int(trials[f"{h}__{t}"]["reward"] == 1.0) for h in HARNESSES] for t in VALID_TASKS]
    cochran_res = cochrans_q(omnibus_matrix, n_perm=100000, seed=42)

    # Category breakdown & task matrix
    cat_stats: dict[str, dict[str, Any]] = collections.defaultdict(lambda: {"n": 0, **{h: 0 for h in HARNESSES}})
    solv_dist = collections.Counter()
    unique_wins: dict[str, list[str]] = {h: [] for h in HARNESSES}
    task_matrix = []
    for t in VALID_TASKS:
        m = meta_all.get(t, {})
        cat = str(m.get("category") or "Unknown")
        cat_stats[cat]["n"] += 1
        row = {
            "task": t,
            "category": cat,
            "cpus": m.get("cpus"),
            "memory_mb": m.get("memory_mb"),
            "tags": m.get("tags", []),
            "results": {},
        }
        winners = []
        for h in HARNESSES:
            tr = trials[f"{h}__{t}"]
            if tr["reward"] == 1.0:
                winners.append(h)
                cat_stats[cat][h] += 1
            row["results"][h] = {
                "reward": int(tr["reward"]),
                "agy_verdict": tr["agy_verdict"],
                "exception_type": tr["exception_type"],
                "cost_usd": round(tr["proxy"]["cost_usd"], 4),
                "requests": tr["proxy"]["requests"],
                "output_tokens": tr["proxy"]["output_tokens"],
                "api_min": tr["proxy"]["api_min"],
                "http_403": tr["proxy"]["http_403"],
                "source": tr["source"],
            }
        row["solvers_count"] = len(winners)
        row["winners"] = winners
        solv_dist[str(len(winners))] += 1
        if len(winners) == 1:
            unique_wins[winners[0]].append(t)
        task_matrix.append(row)

    # Forensic deep-dives across all 100 valid trials
    harmony_summary = {
        h: [
            {
                "task": t,
                "reward": int(trials[f"{h}__{t}"]["reward"]),
                "channel": trials[f"{h}__{t}"]["forensics"]["harmony_channel"],
                "end_analysis": trials[f"{h}__{t}"]["forensics"]["harmony_end_analysis"],
                "to_functions": trials[f"{h}__{t}"]["forensics"]["harmony_to_functions"],
            }
            for t in VALID_TASKS
            if trials[f"{h}__{t}"]["forensics"]["harmony_detected"]
        ]
        for h in HARNESSES
    }

    puku_ote = [t for t in VALID_TASKS if trials[f"puku-cli__{t}"]["forensics"]["puku_output_token_exceeded"]]
    puku_cost_cmp = []
    for t in VALID_TASKS:
        tr = trials[f"puku-cli__{t}"]
        rep = tr["forensics"]["puku_reported_cost_usd"]
        act = tr["proxy"]["cost_usd"]
        if rep is not None and act > 0:
            puku_cost_cmp.append({
                "task": t,
                "reward": int(tr["reward"]),
                "reported_usd": round(rep, 4),
                "actual_arena_usd": round(act, 4),
                "ratio": round(rep / act, 2),
            })

    oc_ws_cancel = [t for t in VALID_TASKS if trials[f"opencode-v2__{t}"]["forensics"]["opencode_websearch_cancel"]]
    oc_ol_abort = [t for t in VALID_TASKS if trials[f"opencode-v2__{t}"]["forensics"]["opencode_output_limit_abort"]]
    oc_403_abort = [t for t in VALID_TASKS if trials[f"opencode-v2__{t}"]["forensics"]["opencode_provider_auth_403"]]
    pi_len_stops = [
        {
            "task": t,
            "reward": int(trials[f"pi__{t}"]["reward"]),
            "count": trials[f"pi__{t}"]["forensics"]["pi_stop_reason_length"],
            "ended_last": trials[f"pi__{t}"]["forensics"]["pi_stop_reason_length_ended_last"],
            "proxy_max_tokens_hits": trials[f"pi__{t}"]["proxy"]["max_tokens_hits"],
        }
        for t in VALID_TASKS
        if trials[f"pi__{t}"]["forensics"]["pi_stop_reason_length"] > 0
        or trials[f"pi__{t}"]["proxy"]["max_tokens_hits"] > 0
    ]

    # User-Agent patch before vs after Cloudflare 403 comparison (Stage 2 proxy)
    ua_stats = {"before": {}, "after": {}}
    for period, pred in [
        ("before", lambda r: (r.get("ts") or "") < UA_PATCH_TS),
        ("after", lambda r: (r.get("ts") or "") >= UA_PATCH_TS),
    ]:
        for h in HARNESSES:
            hrs = [r for r in stage2_recs if str(r.get("tag") or "").startswith(f"{h}__") and pred(r)]
            h403 = sum(1 for r in hrs if r.get("status") == 403)
            ua_stats[period][h] = {
                "requests": len(hrs),
                "http_403": h403,
                "rate_pct": round(100.0 * h403 / len(hrs), 2) if hrs else 0.0,
            }

    # Check opencode-v2 rs-archive-clone replaced + current 403 turn details
    rs_details = {}
    for label, pdir in [
        ("run1_replaced", find_inner_dir(next((STAGE2_DIR / "replaced_jobs").glob("opencode-v2__rs-archive-clone*")))),
        ("run2_current", find_inner_dir(STAGE2_JOBS / "opencode-v2__rs-archive-clone")),
    ]:
        ag_txt = (pdir / "agent" / "opencode-v2.txt").read_text(errors="ignore")
        steps = ag_txt.count('"type":"step_finish"')
        err_lines = [l[:260] for l in ag_txt.splitlines() if "Forbidden" in l or '"type":"error"' in l]
        rs_details[label] = {"steps_finished": steps, "error_lines": err_lines[-3:]}

    # Check excluded tasks oracle summaries verbatim
    excluded_rows = []
    for t, reason_bucket in EXCLUDED_TASKS:
        m = meta_all.get(t, {})
        oj = STAGE2_JOBS / f"oracle-{t}"
        exc = None
        rewards = None
        detail = ""
        if oj.exists():
            inner = find_inner_dir(oj)
            if inner:
                ir = json.loads((inner / "result.json").read_text())
                ei = ir.get("exception_info") or {}
                exc = ei.get("exception_type")
                rewards = (ir.get("verifier_result") or {}).get("rewards")
                msg = str(ei.get("exception_message") or "")
                if msg:
                    hits = [l.strip() for l in msg.splitlines() if any(k in l for k in ["UnknownIssuer", "exit code: 60", "server certificate", "curl: (60)", "no space left", "No space left", "failed to extract layer"])]
                    detail = hits[-1][:220] if hits else msg[:220].replace("\n", " ")
                elif (inner / "verifier" / "test-stdout.txt").exists():
                    tst = (inner / "verifier" / "test-stdout.txt").read_text(errors="ignore")
                    hits = [l.strip() for l in tst.splitlines() if any(k in l for k in ["failed", "ENOENT", "Error", "FAILED", "FreeCAD"])]
                    detail = hits[-1][:220] if hits else tst.strip()[-200:].replace("\n", " ")
        if t == "freecad-impeller":
            detail = "Oracle 1.0; claude-code verifier failed: 'write /app/answer.py: no space left on device'"
        elif t == "freecad-platform-drawing":
            detail = "Oracle 1.0; claude-code verifier image build failed: 'failed to extract layer ... mkdir /opt/reward... no space left on device'"
        elif t == "freecad-spring-clip":
            detail = "Oracle 0.0; cad_geometry_and_parameters: 'FreeCAD measurement failed (exit 1)'"
        elif t == "nextjs-performance":
            detail = "Oracle 0.0; next build: ENOENT: no such file or directory, mkdir '/app/.next'"
        excluded_rows.append({
            "task": t,
            "category": m.get("category"),
            "cpus": m.get("cpus"),
            "memory_mb": m.get("memory_mb"),
            "bucket": reason_bucket,
            "oracle_reward": (rewards or {}).get("reward") if isinstance(rewards, dict) else None,
            "oracle_exception": exc,
            "error_detail": detail,
        })

    # Audit summary across all 33 raw wins
    win_trials = [x for x in trials.values() if x["reward"] == 1.0]
    audit_counts = collections.Counter(x["agy_verdict"] for x in win_trials)
    fin_audit = json.loads((STAGE2_AUDITS / "claude-code__fin-saccr-rwa.json").read_text())

    out = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": "deepseek-v4p1-flash-1214",
        "wire_protocol": "anthropic_messages",
        "valid_tasks_count": len(VALID_TASKS),
        "valid_trials_count": len(trials),
        "excluded_tasks_count": len(EXCLUDED_TASKS),
        "budget_reconciliation": {
            "budget_usd": 75.0,
            "gross_pilot_usd": round(gross_pilot_usd, 4),
            "gross_stage2_usd": round(gross_stage2_usd, 4),
            "gross_total_usd": round(gross_total_usd, 4),
            "est_remaining_of_75_usd": round(75.0 - gross_total_usd, 4),
            "total_requests_all": len(all_recs),
            "pilot_requests": len(pilot_recs),
            "stage2_requests": len(stage2_recs),
            "buckets_usd": bucket_usd,
            "buckets_reqs": bucket_reqs,
            "stage2_replaced_rerun_by_tag": dict(sorted(stage2_replaced_by_tag.items())),
            "count_tokens_total_all_logs": sum(1 for r in all_recs if r.get("path") == "/v1/messages/count_tokens"),
            "reconciled_sum_usd": reconciled_sum,
            "residual_usd": residual,
            "other_unmatched_by_tag": {k: {"usd": round(v, 6), "reqs": unmatched_counts[k]} for k, v in sorted(unmatched_by_tag.items())},
            "gross_by_harness": gross_by_harness,
        },
        "omnibus_cochrans_q": cochran_res,
        "per_harness": per_harness,
        "pairwise": pairwise,
        "category_breakdown": {k: dict(v) for k, v in sorted(cat_stats.items())},
        "solvability_distribution": dict(sorted(solv_dist.items())),
        "unique_wins": unique_wins,
        "audit_summary": {
            "total_raw_wins": len(win_trials),
            "verdict_counts": dict(audit_counts),
            "shadow_relay_verdicts": {
                h: {
                    "verdict": trials[f"{h}__shadow-relay"]["agy_verdict"],
                    "mode": trials[f"{h}__shadow-relay"]["agy_mode"],
                }
                for h in ("opencode-v2", "claude-code", "puku-cli")
            },
            "claude_code_fin_saccr_rwa": {
                "verdict": fin_audit.get("verdict"),
                "evidence": fin_audit.get("evidence"),
            },
        },
        "forensics": {
            "harmony_summary": harmony_summary,
            "puku_output_token_exceeded_tasks": puku_ote,
            "puku_reported_vs_actual_cost": puku_cost_cmp,
            "puku_reported_vs_actual_median_ratio": round(statistics.median(x["ratio"] for x in puku_cost_cmp), 2) if puku_cost_cmp else None,
            "opencode_websearch_cancel_tasks": oc_ws_cancel,
            "opencode_output_limit_abort_tasks": oc_ol_abort,
            "opencode_403_abort_tasks": oc_403_abort,
            "opencode_rs_archive_clone_runs": rs_details,
            "pi_length_stops": pi_len_stops,
            "ua_patch_cutoff_ts": UA_PATCH_TS,
            "ua_patch_403_comparison": ua_stats,
        },
        "task_matrix": task_matrix,
        "excluded_tasks": excluded_rows,
        "trials": [trials[f"{h}__{t}"] for t in VALID_TASKS for h in HARNESSES],
    }

    out_path = ROOT / "eval" / "final_analysis.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")
    print(f"Reconciliation: gross=${gross_total_usd:.6f}, sum_buckets=${reconciled_sum:.6f}, residual=${residual:.6f}")
    print("Buckets:", bucket_usd)
    print("Audit verdict counts across 33 wins:", dict(audit_counts))
    print("\nHeadline 25-task scoreboard:")
    for h in HARNESSES:
        s = per_harness[h]
        print(f"  {h:12s} v{s['version']} | raw={s['raw_pass']}/25 ({s['raw_pass_rate']*100:.1f}%) | adj={s['adj_pass']}/25 | clean=${s['clean_total_usd']:.4f} | $/pass=${s['clean_usd_per_adj_pass']} | to={s['agent_timeouts']} | 403={s['http_403']} | cache={s['cache_hit_ratio']*100:.1f}%")


if __name__ == "__main__":
    main()
