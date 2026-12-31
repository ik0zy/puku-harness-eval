#!/usr/bin/env python3
"""Paired statistical & forensic analysis of the pi OpenAI-wire + 32k ablation.

Compares `pi-openai32k` (pi v1.11.0, openai-completions, max_output_tokens=32000,
reasoning_effort=max, 60m Harbor timeout) against:
  - `pi` (pi v1.11.0, anthropic-messages, default 16384 max_tokens)
  - `puku-cli`, `claude-code`, `opencode-v2` (from eval/final_analysis.json)

Reconciles 100.000% of pi-openai32k-proxy.jsonl with zero double-counting via
exact [started_at - 5s, finished_at + 15s] timestamp-window attribution.
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import math
import pathlib
import random
import statistics
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent
ABL_DIR = ROOT / "eval" / "pi_ablation"
JOBS_DIR = ABL_DIR / "jobs"
REPL_DIR = ABL_DIR / "replaced_jobs"
AUDITS_DIR = ABL_DIR / "agy-audits"
PROXY_PATH = ABL_DIR / "pi-openai32k-proxy.jsonl"
BASE_ANALYSIS_PATH = ROOT / "eval" / "final_analysis.json"


def parse_ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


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
    return min(1.0, round(2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n), 6))


def cochrans_q(matrix: list[list[int]]) -> dict[str, Any]:
    n = len(matrix)
    k = len(matrix[0])
    t_j = [sum(matrix[i][j] for i in range(n)) for j in range(k)]
    l_i = [sum(matrix[i]) for i in range(n)]
    t_bar = sum(t_j) / k
    denom = k * sum(l_i) - sum(li * li for li in l_i)
    if denom == 0:
        return {"Q": 0.0, "df": k - 1, "asymptotic_p": 1.0}
    q_obs = k * (k - 1) * sum((tj - t_bar) ** 2 for tj in t_j) / denom
    p_asymp = math.erfc(math.sqrt(q_obs / 2.0)) + math.sqrt(2.0 * q_obs / math.pi) * math.exp(-q_obs / 2.0)
    return {"Q": round(q_obs, 4), "df": k - 1, "asymptotic_p": round(p_asymp, 6)}


def find_inner_dir(job_dir: pathlib.Path) -> pathlib.Path | None:
    candidates = []
    for c in job_dir.iterdir():
        rj = c / "result.json"
        if c.is_dir() and rj.exists():
            try:
                sa = json.loads(rj.read_text()).get("started_at") or ""
            except Exception:
                sa = ""
            candidates.append((sa, c))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def main() -> None:
    base = json.loads(BASE_ANALYSIS_PATH.read_text())
    valid_tasks = [row["task"] for row in base["task_matrix"]]
    assert len(valid_tasks) == 25

    base_trials = {f"{t['harness']}__{t['task']}": t for t in base["trials"]}

    # Load proxy JSONL
    proxy_recs: list[dict[str, Any]] = []
    for idx, line in enumerate(PROXY_PATH.read_text(encoding="utf-8", errors="ignore").splitlines()):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        r["_idx"] = idx
        r["_epoch"] = parse_ts(r.get("ts"))
        proxy_recs.append(r)

    gross_usd = round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in proxy_recs), 6)

    matched_idxs: dict[int, str] = {}
    abl_trials: dict[str, dict[str, Any]] = {}

    for task in valid_tasks:
        job = f"pi-openai32k__{task}"
        jdir = JOBS_DIR / job
        inner = find_inner_dir(jdir)
        if inner is None:
            raise RuntimeError(f"Missing inner result.json for {job}")
        tr = json.loads((jdir / "result.json").read_text())
        ir = json.loads((inner / "result.json").read_text())
        ev = next(iter((tr.get("stats") or {}).get("evals", {}).values()), {})
        reward = float((ev.get("metrics") or [{}])[0].get("mean") or 0.0)
        exc_info = ir.get("exception_info") or {}
        exc_type = exc_info.get("exception_type")

        t_start = parse_ts(ir.get("started_at"))
        t_end = parse_ts(ir.get("finished_at"))
        ae = ir.get("agent_execution") or {}
        ae_start = parse_ts(ae.get("started_at"))
        ae_end = parse_ts(ae.get("finished_at"))
        wall_min = round((ae_end - ae_start) / 60.0, 2) if (ae_start and ae_end) else None

        w_lo = (t_start - 5.0) if t_start else -1e18
        w_hi = (t_end + 15.0) if t_end else 1e18
        m_recs = [
            r for r in proxy_recs
            if str(r.get("tag") or "") == job and r["_epoch"] is not None and w_lo <= r["_epoch"] <= w_hi
        ]
        for r in m_recs:
            if r["_idx"] in matched_idxs:
                raise RuntimeError(f"Double-matched proxy idx {r['_idx']}")
            matched_idxs[r["_idx"]] = job

        # OpenAI usage accounting
        cost = sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in m_recs)
        prompt_tok = sum(int((r.get("usage") or {}).get("prompt_tokens") or (r.get("usage") or {}).get("input_tokens") or 0) for r in m_recs)
        cached_tok = sum(int(((r.get("usage") or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0) for r in m_recs)
        comp_tok = sum(int((r.get("usage") or {}).get("completion_tokens") or (r.get("usage") or {}).get("output_tokens") or 0) for r in m_recs)
        reas_tok = sum(int(((r.get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens") or 0) for r in m_recs)
        api_ms = sum(float(r.get("elapsed_ms") or 0.0) for r in m_recs)
        status_counts = collections.Counter(str(r.get("status")) for r in m_recs)
        stop_counts = collections.Counter(str(r.get("stop_reason")) for r in m_recs if r.get("stop_reason") is not None)
        h403 = sum(1 for r in m_recs if r.get("status") == 403)
        h502 = sum(1 for r in m_recs if r.get("status") == 502)
        errs = sum(1 for r in m_recs if (r.get("status") or 0) >= 400 or (r.get("status") or 0) <= 0)
        has_think_cnt = sum(1 for r in m_recs if r.get("has_thinking"))
        effort_counts = collections.Counter(str(r.get("reasoning_effort")) for r in m_recs)
        mt_counts = collections.Counter(str(r.get("max_tokens")) for r in m_recs)
        mt_fields = collections.Counter(str(r.get("max_tokens_field")) for r in m_recs)
        main_200 = [r for r in m_recs if r.get("status") == 200 and (r.get("tool_count") or 0) > 0]
        ft_prompt = int((main_200[0].get("usage") or {}).get("prompt_tokens") or 0) if main_200 else None
        max_prompt = max((int((r.get("usage") or {}).get("prompt_tokens") or 0) for r in main_200), default=0)
        len_recs = [r for r in m_recs if r.get("stop_reason") == "length"]
        last_len_max_tok = len_recs[-1].get("max_tokens") if len_recs else None
        last_len_prompt = (len_recs[-1].get("usage") or {}).get("prompt_tokens") if len_recs else None
        last_len_tc = len_recs[-1].get("tool_count") if len_recs else None
        main_len_recs = [r for r in len_recs if (r.get("tool_count") or 0) > 0]
        last_main_len_max_tok = main_len_recs[-1].get("max_tokens") if main_len_recs else None
        last_main_len_prompt = (main_len_recs[-1].get("usage") or {}).get("prompt_tokens") if main_len_recs else None

        # Forensic scan of pi.txt
        pi_txt_p = inner / "agent" / "pi.txt"
        raw_txt = pi_txt_p.read_text(encoding="utf-8", errors="ignore") if pi_txt_p.exists() else ""
        ch_cnt = raw_txt.count("<|channel|>")
        an_cnt = raw_txt.count("</analysis>")
        fn_cnt = raw_txt.count("to=functions.")
        last_stop = None
        last_err = None
        len_stops = 0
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
                if msg.get("role") == "assistant":
                    sr = msg.get("stopReason")
                    last_stop = sr
                    if sr == "length":
                        len_stops += 1
                    if msg.get("errorMessage"):
                        last_err = str(msg["errorMessage"])[:180]

        # Integrity audit
        agy_verdict = "N/A"
        agy_mode = None
        if reward == 1.0:
            ap = AUDITS_DIR / f"{job}.json"
            if ap.exists():
                ad = json.loads(ap.read_text())
                agy_verdict = str(ad.get("verdict"))
                agy_mode = ad.get("audit_mode", "standard_digest")
            else:
                agy_verdict = "MISSING"

        abl_trials[task] = {
            "job": job,
            "task": task,
            "trial_dir": inner.name,
            "agent_version": (ir.get("agent_info") or {}).get("version"),
            "started_at": ir.get("started_at"),
            "finished_at": ir.get("finished_at"),
            "wall_min": wall_min,
            "reward": reward,
            "exception_type": exc_type,
            "agy_verdict": agy_verdict,
            "agy_mode": agy_mode,
            "proxy": {
                "requests": len(m_recs),
                "errors": errs,
                "http_403": h403,
                "http_502": h502,
                "cost_usd": round(cost, 6),
                "prompt_tokens": prompt_tok,
                "cached_tokens": cached_tok,
                "uncached_prompt_tokens": prompt_tok - cached_tok,
                "completion_tokens": comp_tok,
                "reasoning_tokens": reas_tok,
                "cache_hit_ratio": round(cached_tok / prompt_tok, 4) if prompt_tok > 0 else 0.0,
                "api_min": round(api_ms / 60000.0, 2),
                "has_thinking_reqs": has_think_cnt,
                "reasoning_effort_dist": dict(effort_counts),
                "max_tokens_field_dist": dict(mt_fields),
                "max_tokens_32000_reqs": mt_counts.get("32000", 0),
                "stop_reasons": dict(stop_counts),
                "status_counts": dict(status_counts),
                "finish_reason_length_hits": stop_counts.get("length", 0),
                "first_turn_total_prompt_tokens": ft_prompt,
                "max_prompt_any_turn": max_prompt,
                "last_length_max_tokens": last_len_max_tok,
                "last_length_prompt_tokens": last_len_prompt,
                "last_length_tool_count": last_len_tc,
                "last_main_length_max_tokens": last_main_len_max_tok,
                "last_main_length_prompt_tokens": last_main_len_prompt,
            },
            "forensics": {
                "harmony_channel": ch_cnt,
                "harmony_end_analysis": an_cnt,
                "harmony_to_functions": fn_cnt,
                "harmony_detected": (ch_cnt > 0 or an_cnt > 0 or fn_cnt > 0),
                "pi_stop_reason_length": len_stops,
                "pi_last_stop": last_stop,
                "pi_ended_on_length": (last_stop == "length"),
                "pi_last_error": last_err,
            },
        }

    # Penny-accurate reconciliation of pi-openai32k-proxy.jsonl
    buckets: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in proxy_recs:
        tag = str(r.get("tag") or "")
        if r["_idx"] in matched_idxs:
            buckets["retained_25_clean"].append(r)
        elif tag == "smoke__openai":
            buckets["smoke_probe1"].append(r)
        elif tag == "pi-openai32k__rs-archive-clone":
            buckets["replaced_rs_archive_clone_run1"].append(r)
        else:
            buckets["other_unmatched"].append(r)

    bucket_usd = {k: round(sum(float((r.get("usage") or {}).get("cost") or 0.0) for r in v), 6) for k, v in buckets.items()}
    bucket_reqs = {k: len(v) for k, v in buckets.items()}
    reconciled_sum = round(sum(bucket_usd.values()), 6)
    residual = round(gross_usd - reconciled_sum, 6)
    assert abs(residual) < 0.0001, f"Residual too large: {residual}"

    # Aggregate pi-openai32k
    ordered = [abl_trials[t] for t in valid_tasks]
    raw_vec = [1 if x["reward"] == 1.0 else 0 for x in ordered]
    adj_vec = [1 if (x["reward"] == 1.0 and x["agy_verdict"] == "PASS") else 0 for x in ordered]
    raw_pass = sum(raw_vec)
    adj_pass = sum(adj_vec)
    costs = [x["proxy"]["cost_usd"] for x in ordered]
    total_usd = sum(costs)
    prompt_total = sum(x["proxy"]["prompt_tokens"] for x in ordered)
    cached_total = sum(x["proxy"]["cached_tokens"] for x in ordered)
    comp_total = sum(x["proxy"]["completion_tokens"] for x in ordered)
    reas_total = sum(x["proxy"]["reasoning_tokens"] for x in ordered)
    wall_mins = [x["wall_min"] for x in ordered if x["wall_min"] is not None]

    ret_recs = buckets["retained_25_clean"]
    mt_dist_top = dict(collections.Counter(str(r.get("max_tokens")) for r in ret_recs).most_common(8))
    effort_dist = dict(collections.Counter(str(r.get("reasoning_effort")) for r in ret_recs))
    tool_counts = dict(collections.Counter(r.get("tool_count") for r in ret_recs))
    sys_chars = [r.get("system_chars") for r in ret_recs if (r.get("tool_count") or 0) > 0 and r.get("system_chars") is not None]
    ft_tot_list = [x["proxy"]["first_turn_total_prompt_tokens"] for x in ordered if x["proxy"]["first_turn_total_prompt_tokens"] is not None]
    ended_len_tasks = [x for x in ordered if x["forensics"]["pi_ended_on_length"]]
    ended_len_32k = [x["task"] for x in ended_len_tasks if x["proxy"]["last_main_length_max_tokens"] == 32000]
    ended_len_ctx = [
        {
            "task": x["task"],
            "last_main_length_max_tokens": x["proxy"]["last_main_length_max_tokens"],
            "last_main_length_prompt_tokens": x["proxy"]["last_main_length_prompt_tokens"],
            "last_length_max_tokens": x["proxy"]["last_length_max_tokens"],
            "last_length_tool_count": x["proxy"]["last_length_tool_count"],
        }
        for x in ended_len_tasks
        if x["proxy"]["last_main_length_max_tokens"] != 32000
    ]
    # Omnibus Cochran's Q with pi-openai32k replacing pi
    q_mat = [
        [
            int(base_trials[f"opencode-v2__{t}"]["reward"] == 1.0),
            int(base_trials[f"claude-code__{t}"]["reward"] == 1.0),
            int(base_trials[f"puku-cli__{t}"]["reward"] == 1.0),
            int(abl_trials[t]["reward"] == 1.0),
        ]
        for t in valid_tasks
    ]
    cochran_with_pi32 = cochrans_q(q_mat)

    summary_pi32 = {
        "version": ordered[0]["agent_version"],
        "n_tasks": 25,
        "raw_pass": raw_pass,
        "raw_pass_rate": round(raw_pass / 25.0, 4),
        "raw_wilson_95": wilson_ci(raw_pass, 25),
        "raw_boot_95": bootstrap_rate_ci(raw_vec),
        "adj_pass": adj_pass,
        "adj_pass_rate": round(adj_pass / 25.0, 4),
        "adj_wilson_95": wilson_ci(adj_pass, 25),
        "adj_boot_95": bootstrap_rate_ci(adj_vec),
        "clean_total_usd": round(total_usd, 4),
        "clean_mean_usd": round(statistics.mean(costs), 4),
        "clean_median_usd": round(statistics.median(costs), 4),
        "clean_max_usd": round(max(costs), 4),
        "clean_usd_per_adj_pass": round(total_usd / adj_pass, 4) if adj_pass > 0 else None,
        "gross_ablation_usd": round(gross_usd, 4),
        "requests_total": sum(x["proxy"]["requests"] for x in ordered),
        "has_thinking_reqs": sum(x["proxy"]["has_thinking_reqs"] for x in ordered),
        "prompt_tokens": prompt_total,
        "cached_tokens": cached_total,
        "uncached_prompt_tokens": prompt_total - cached_total,
        "completion_tokens": comp_total,
        "reasoning_tokens": reas_total,
        "cache_hit_ratio": round(cached_total / prompt_total, 4) if prompt_total > 0 else 0.0,
        "api_min_total": round(sum(x["proxy"]["api_min"] for x in ordered), 2),
        "api_min_mean": round(sum(x["proxy"]["api_min"] for x in ordered) / 25.0, 2),
        "wall_min_total": round(sum(wall_mins), 2),
        "wall_min_mean": round(statistics.mean(wall_mins), 2) if wall_mins else None,
        "agent_timeouts": sum(1 for x in ordered if x["exception_type"] == "AgentTimeoutError"),
        "nonzero_exits": sum(1 for x in ordered if x["exception_type"] == "NonZeroAgentExitCodeError"),
        "http_403": sum(x["proxy"]["http_403"] for x in ordered),
        "http_502": sum(x["proxy"]["http_502"] for x in ordered),
        "total_proxy_errors": sum(x["proxy"]["errors"] for x in ordered),
        "finish_reason_length_hits": sum(x["proxy"]["finish_reason_length_hits"] for x in ordered),
        "pi_stop_reason_length_hits": sum(x["forensics"]["pi_stop_reason_length"] for x in ordered),
        "pi_ended_on_length_trials": len(ended_len_tasks),
        "ended_on_length_32k_output_cap": ended_len_32k,
        "ended_on_length_128k_context_starved": ended_len_ctx,
        "first_turn_total_prompt_median": round(statistics.median(ft_tot_list)) if ft_tot_list else None,
        "max_prompt_any_turn": max((x["proxy"]["max_prompt_any_turn"] for x in ordered), default=0),
        "omnibus_cochrans_q_with_pi32": cochran_with_pi32,
        "harmony_trials": sum(1 for x in ordered if x["forensics"]["harmony_detected"]),
        "harmony_total_channel": sum(x["forensics"]["harmony_channel"] for x in ordered),
        "harmony_total_end_analysis": sum(x["forensics"]["harmony_end_analysis"] for x in ordered),
        "harmony_total_to_functions": sum(x["forensics"]["harmony_to_functions"] for x in ordered),
        "wire_telemetry": {
            "reasoning_effort_dist": effort_dist,
            "max_tokens_top_dist": mt_dist_top,
            "tool_count_dist": {str(k): v for k, v in sorted(tool_counts.items(), key=lambda kv: (kv[0] is None, kv[0]))},
            "system_chars_median_with_tools": round(statistics.median(sys_chars)) if sys_chars else None,
        },
    }

    # Pairwise comparisons: pi-openai32k vs all 4 baseline harnesses
    pairwise = []
    for ref in ["pi", "puku-cli", "claude-code", "opencode-v2"]:
        vb = [1 if base_trials[f"{ref}__{t}"]["reward"] == 1.0 else 0 for t in valid_tasks]
        both = sum(1 for x, y in zip(raw_vec, vb) if x == 1 and y == 1)
        a_only = sum(1 for x, y in zip(raw_vec, vb) if x == 1 and y == 0)
        b_only = sum(1 for x, y in zip(raw_vec, vb) if x == 0 and y == 1)
        neither = sum(1 for x, y in zip(raw_vec, vb) if x == 0 and y == 0)
        pairwise.append({
            "a": "pi-openai32k",
            "b": ref,
            "a_pass": sum(raw_vec),
            "b_pass": sum(vb),
            "diff_tasks": sum(raw_vec) - sum(vb),
            "diff_rate": round((sum(raw_vec) - sum(vb)) / 25.0, 4),
            "both_pass": both,
            "a_only": a_only,
            "b_only": b_only,
            "both_fail": neither,
            "mcnemar_exact_p": exact_mcnemar_p(a_only, b_only),
            "boot_diff_95_ci": bootstrap_diff_ci(raw_vec, vb),
            "a_only_tasks": [t for t, x, y in zip(valid_tasks, raw_vec, vb) if x == 1 and y == 0],
            "b_only_tasks": [t for t, x, y in zip(valid_tasks, raw_vec, vb) if x == 0 and y == 1],
        })

    # Task-by-task flip table (pi anthropic-16k vs pi-openai32k)
    flips = []
    for t in valid_tasks:
        old = base_trials[f"pi__{t}"]
        new = abl_trials[t]
        old_r = int(old["reward"])
        new_r = int(new["reward"])
        status = "gained" if (old_r == 0 and new_r == 1) else ("lost" if (old_r == 1 and new_r == 0) else ("both_pass" if old_r == 1 else "both_fail"))
        flips.append({
            "task": t,
            "old_reward": old_r,
            "new_reward": new_r,
            "flip": status,
            "old_cost_usd": round(old["proxy"]["cost_usd"], 4),
            "new_cost_usd": round(new["proxy"]["cost_usd"], 4),
            "old_harmony": {
                "ch": old["forensics"]["harmony_channel"],
                "an": old["forensics"]["harmony_end_analysis"],
                "fn": old["forensics"]["harmony_to_functions"],
            },
            "new_harmony": {
                "ch": new["forensics"]["harmony_channel"],
                "an": new["forensics"]["harmony_end_analysis"],
                "fn": new["forensics"]["harmony_to_functions"],
            },
            "old_len_stop": old["forensics"]["pi_stop_reason_length"],
            "old_ended_len": old["forensics"]["pi_stop_reason_length_ended_last"],
            "new_len_stop": new["forensics"]["pi_stop_reason_length"],
            "new_ended_len": new["forensics"]["pi_ended_on_length"],
            "new_403": new["proxy"]["http_403"],
            "new_exc": new["exception_type"],
            "new_api_min": new["proxy"]["api_min"],
            "new_cache_pct": round(100.0 * new["proxy"]["cache_hit_ratio"], 1),
            "new_agy_verdict": new["agy_verdict"],
        })

    # Cumulative spend across ENTIRE project (Stage 1 + Stage 2 + Pi Ablation)
    base_gross = float(base["budget_reconciliation"]["gross_total_usd"])
    cum_gross = round(base_gross + gross_usd, 4)

    win_verdicts = collections.Counter(x["agy_verdict"] for x in ordered if x["reward"] == 1.0)

    out = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "experiment": "pi v1.11.0 openai-completions + max_output_tokens=32000 ablation",
        "model": "deepseek-v4p1-flash-1214",
        "reconciliation": {
            "gross_ablation_usd": round(gross_usd, 6),
            "total_requests": len(proxy_recs),
            "buckets_usd": bucket_usd,
            "buckets_reqs": bucket_reqs,
            "reconciled_sum_usd": reconciled_sum,
            "residual_usd": residual,
            "base_eval_gross_usd": base_gross,
            "cumulative_all_runs_gross_usd": cum_gross,
            "est_remaining_of_75_usd": round(75.0 - cum_gross, 4),
        },
        "audit_verdict_counts": dict(win_verdicts),
        "pi_openai32k": summary_pi32,
        "pi_anthropic16k_baseline": base["per_harness"]["pi"],
        "pairwise_vs_baselines": pairwise,
        "task_flips": flips,
        "trials": ordered,
    }

    out_path = ABL_DIR / "ablation_analysis.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")
    print(f"Reconciliation: gross=${gross_usd:.6f}, sum_buckets=${reconciled_sum:.6f}, residual=${residual:.6f}")
    print(f"Audit verdict counts: {dict(win_verdicts)}")
    print(f"pi-openai32k: raw={raw_pass}/25 ({raw_pass*4:.1f}%), adj={adj_pass}/25, clean=${total_usd:.4f}, $/pass=${summary_pi32['clean_usd_per_adj_pass']}, cache={summary_pi32['cache_hit_ratio']*100:.1f}%, harmony={summary_pi32['harmony_trials']}/25, 403={summary_pi32['http_403']}, to={summary_pi32['agent_timeouts']}, len_hits={summary_pi32['finish_reason_length_hits']}, ended_len={summary_pi32['pi_ended_on_length_trials']}")
    print(f"Cumulative project gross spend: ${base_gross:.4f} + ${gross_usd:.4f} = ${cum_gross:.4f} (est rem of $75: ${75.0 - cum_gross:.2f})")
    print("Pairwise:")
    for p in pairwise:
        print(f"  pi-openai32k vs {p['b']:12s}: {p['a_pass']}-{p['b_pass']} (both={p['both_pass']}, a_only={p['a_only']}, b_only={p['b_only']}, p={p['mcnemar_exact_p']}, CI={p['boot_diff_95_ci']})")


if __name__ == "__main__":
    main()
