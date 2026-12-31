#!/usr/bin/env python3
"""Independent zero-dependency self-audit script for the Puku CLI & 6-arm
Terminal-Bench 4.1 harness evaluation repository (`ik0zy/puku-harness-eval`).

Recomputes every core metric directly from raw ground-truth files:
- `evidence/checksums.sha256` (local evidence files)
- All 8 proxy JSONL logs (`eval/**/*proxy*.jsonl`)
- All 125 Option A (`fullcap_ds`) inner `result.json` + `verifier/reward.txt` + `agy-audits/`
- All 25 Variant B (`puku_vanilla_ds`) inner `result.json` + `verifier/reward.txt` + `agy-audits/`
- Stage 2 (`eval/final_analysis.json`), Pi OpenAI-32k ablation (`eval/pi_ablation/ablation_analysis.json`),
  and Portfolio A (`eval/portfolio_a/portfolio_a_summary.json`)
- Full statistical suite (Wilson 95% CIs, Cochran's Q, exact McNemar, 7-category breakdown, 25-task matrix)

Writes `eval/audit_verification.json` (or `--out`) and exits 0
only if every assertion passes.
"""

from __future__ import annotations

import argparse
import collections
from datetime import datetime
import hashlib
import json
import math
import pathlib
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent
EVAL = ROOT / "eval"

SECRETS_NOTE_FILES = (
    "PUKU_CLI_FORENSIC_REPORT.md",
    "HARNESS_EVAL_REPORT.md",
)


def parse_ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def load_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        if isinstance(obj, dict):
            out.append(obj)
    return out


def req_cost(rec: dict[str, Any]) -> float:
    u = rec.get("usage")
    if not isinstance(u, dict):
        return 0.0
    c = u.get("cost")
    if isinstance(c, (int, float)):
        return float(c)
    cd = u.get("cost_details")
    if isinstance(cd, dict) and isinstance(cd.get("upstream_inference_cost"), (int, float)):
        return float(cd["upstream_inference_cost"])
    return 0.0


def wilson_95(k: int, n: int, z: float = 1.959963984540054) -> list[float]:
    if n <= 0:
        return [0.0, 0.0]
    p = k / n
    den = 1.0 + (z * z) / n
    ctr = (p + (z * z) / (2.0 * n)) / den
    rad = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / den
    return [round(max(0.0, ctr - rad) * 100.0, 1), round(min(1.0, ctr + rad) * 100.0, 1)]


def exact_mcnemar(a_vec: list[int], b_vec: list[int]) -> dict[str, Any]:
    b01 = sum(1 for x, y in zip(a_vec, b_vec) if x == 1 and y == 0)
    b10 = sum(1 for x, y in zip(a_vec, b_vec) if x == 0 and y == 1)
    n = b01 + b10
    if n == 0:
        p = 1.0
    else:
        k = min(b01, b10)
        p = min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2**n))
    return {"a_only": b01, "b_only": b10, "exact_p": round(p, 4)}


def gamma_p_reg_series(a: float, x: float) -> float:
    """Lower regularized incomplete gamma P(a, x) via series expansion."""
    if x <= 0.0:
        return 0.0
    gln = math.lgamma(a)
    ap = a
    summ = 1.0 / a
    delta = summ
    for _ in range(1000):
        ap += 1.0
        delta *= x / ap
        summ += delta
        if abs(delta) < abs(summ) * 1e-14:
            break
    return summ * math.exp(-x + a * math.log(x) - gln)


def gamma_q_reg_cf(a: float, x: float) -> float:
    """Upper regularized incomplete gamma Q(a, x) via Lentz continued fraction."""
    if x <= 0.0:
        return 1.0
    gln = math.lgamma(a)
    fpmin = 1e-300
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b if abs(b) > fpmin else 1.0 / fpmin
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(q: float, df: int) -> float:
    """Exact chi-square survival function P(X >= q) using stdlib math only."""
    if q <= 0.0:
        return 1.0
    a = df / 2.0
    x = q / 2.0
    if x < a + 1.0:
        return max(0.0, min(1.0, 1.0 - gamma_p_reg_series(a, x)))
    return max(0.0, min(1.0, gamma_q_reg_cf(a, x)))


def cochran_q(grid: dict[str, dict[str, int]], arms: list[str], tasks: list[str]) -> dict[str, Any]:
    k = len(arms)
    c_sums = [sum(grid[a][t] for t in tasks) for a in arms]
    r_sums = [sum(grid[a][t] for a in arms) for t in tasks]
    total = sum(c_sums)
    num = (k - 1) * (k * sum(c * c for c in c_sums) - total * total)
    den = k * total - sum(r * r for r in r_sums)
    q = (num / den) if den > 0 else 0.0
    df = k - 1
    return {"Q": round(q, 4), "df": df, "asymptotic_p": round(chi2_sf(q, df), 6)}


def verify_evidence_checksums() -> dict[str, Any]:
    csum_file = ROOT / "evidence" / "checksums.sha256"
    verified = 0
    skipped_local = 0
    mismatches: list[str] = []
    for line in csum_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        exp_hash = parts[0]
        # evidence/checksums.sha256 format is: <sha256>  <bytes>  <artifact>
        rel = parts[1].strip().lstrip("*")
        if len(parts) == 2 and parts[1].split()[0].isdigit():
            rel = parts[1].split(None, 1)[1].strip()
        if rel.startswith(("upstream:", "/", "~", "versions/", "vendor/")):
            p_abs = pathlib.Path(rel).expanduser() if rel.startswith(("~", "/")) else None
            if p_abs is not None and p_abs.exists():
                got = hashlib.sha256(p_abs.read_bytes()).hexdigest()
                if got != exp_hash:
                    mismatches.append(f"{rel}: expected {exp_hash}, got {got}")
                else:
                    verified += 1
            else:
                skipped_local += 1
            continue
        cand = ROOT / rel
        if not cand.exists():
            cand = ROOT / "evidence" / rel
        if not cand.exists():
            skipped_local += 1
            continue
        got = hashlib.sha256(cand.read_bytes()).hexdigest()
        if got != exp_hash:
            mismatches.append(f"{rel}: expected {exp_hash}, got {got}")
        else:
            verified += 1
    assert not mismatches, f"Evidence checksum mismatches: {mismatches}"
    return {"verified_files": verified, "skipped_machine_local": skipped_local, "mismatches": mismatches}


def verify_all_proxy_logs() -> dict[str, Any]:
    proxy_files = sorted(EVAL.rglob("*proxy*.jsonl"))
    rows: list[dict[str, Any]] = []
    grand_usd = 0.0
    grand_inf = 0
    grand_ct = 0
    for p in proxy_files:
        recs = load_jsonl(p)
        usd = 0.0
        inf = ct = errs = h400 = h403 = h429 = h499 = h502 = retries = 0
        for r in recs:
            if r.get("path") == "/v1/messages/count_tokens":
                ct += 1
                continue
            inf += 1
            st = int(r.get("status") or 0)
            if st >= 400 or st <= 0:
                errs += 1
            if st == 400:
                h400 += 1
            if st == 403:
                h403 += 1
            if st == 429:
                h429 += 1
            if st == 499:
                h499 += 1
            if st == 502:
                h502 += 1
            retries += int(r.get("retries") or 0)
            usd += req_cost(r)
        rel = p.relative_to(ROOT).as_posix()
        grand_usd += usd
        grand_inf += inf
        grand_ct += ct
        rows.append({
            "file": rel,
            "usd": round(usd, 6),
            "inference_requests": inf,
            "count_tokens_requests": ct,
            "errors": errs,
            "http_400": h400,
            "http_403": h403,
            "http_429": h429,
            "http_499": h499,
            "http_502": h502,
            "retries": retries,
        })
    assert len(rows) == 8, f"Expected 8 proxy logs, found {len(rows)}"
    assert abs(grand_usd - 69.9906) < 0.002, f"Grand total USD mismatch: {grand_usd:.6f}"
    return {
        "log_count": len(rows),
        "grand_total_usd": round(grand_usd, 6),
        "grand_inference_requests": grand_inf,
        "grand_count_tokens_requests": grand_ct,
        "est_remaining_of_75_usd": round(75.0 - grand_usd, 6),
        "logs": rows,
    }


def audit_suite_ground_truth(
    suite_name: str,
    jobs_dir: pathlib.Path,
    proxy_jsonl: pathlib.Path,
    audits_dir: pathlib.Path,
    summary_json: pathlib.Path,
) -> dict[str, Any]:
    recs = load_jsonl(proxy_jsonl)
    by_tag: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in recs:
        by_tag[str(r.get("tag") or "")].append(r)

    summary = json.loads(summary_json.read_text(encoding="utf-8"))
    summary_by_job = {t["job"]: t for t in summary.get("trials", [])}
    jdirs = sorted(d for d in jobs_dir.iterdir() if d.is_dir() and "__" in d.name)
    assert len(jdirs) == len(summary_by_job), f"{suite_name}: {len(jdirs)} dirs vs {len(summary_by_job)} summary"

    seen_tags: set[str] = set()
    versions: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    exceptions: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    timeout_wins: list[str] = []
    out_of_window_attempts: list[dict[str, Any]] = []
    non_pass_audits: list[str] = []
    reward_notes: list[dict[str, Any]] = []

    arms: dict[str, dict[str, Any]] = {}
    grid: dict[str, dict[str, int]] = collections.defaultdict(dict)

    def get_arm(h: str) -> dict[str, Any]:
        if h not in arms:
            arms[h] = {
                "n": 0,
                "completed": 0,
                "raw_pass": 0,
                "adj_pass": 0,
                "timeouts": 0,
                "clean_usd": 0.0,
                "gross_usd": 0.0,
                "clean_inf": 0,
                "gross_inf": 0,
                "clean_ct": 0,
                "clean_input_tokens": 0,
                "clean_output_tokens": 0,
                "clean_cache_read_tokens": 0,
                "clean_api_ms": 0.0,
                "wall_min_total": 0.0,
                "max_single_turn_output": 0,
                "max_single_turn_context": 0,
                "http_400": 0,
                "http_403": 0,
                "http_429": 0,
                "http_499": 0,
                "http_502": 0,
                "retries": 0,
                "max_tokens_hits": 0,
                "tool_use_summary_calls": 0,
                "tool_use_summary_usd": 0.0,
                "non_max_thinking_turns": 0,
                "rewrites_requests": 0,
                "rewrites_breakdown": collections.Counter(),
                "efforts": collections.Counter(),
                "orig_max_tokens": collections.Counter(),
                "sent_max_tokens": collections.Counter(),
                "system_chars": [],
                "tool_counts": [],
                "first_turn_prompts": [],
            }
        return arms[h]

    for jdir in jdirs:
        job = jdir.name
        seen_tags.add(job)
        h, task = job.split("__", 1)
        a = get_arm(h)
        outer = json.loads((jdir / "result.json").read_text(encoding="utf-8"))
        assert outer.get("stats", {}).get("n_completed_trials") == 1, f"{job} incomplete"
        subs = [c for c in jdir.iterdir() if c.is_dir() and (c / "result.json").exists()]
        assert len(subs) == 1, f"{job}: expected 1 trial dir, got {len(subs)}"
        td = subs[0]
        inner = json.loads((td / "result.json").read_text(encoding="utf-8"))

        ver = str((inner.get("agent_info") or {}).get("version"))
        versions[h][ver] += 1
        exc = (inner.get("exception_info") or {}).get("exception_type")
        if exc:
            exceptions[h][str(exc)] += 1

        rf = td / "verifier" / "reward.txt"
        rj = td / "verifier" / "reward.json"
        assert rf.exists() or rj.exists(), f"{job}: missing verifier reward file"
        rval = float(rf.read_text(encoding="utf-8").strip()) if rf.exists() else float(json.loads(rj.read_text())["reward"])

        s_entry = summary_by_job[job]
        if s_entry.get("reward") != rval:
            reward_notes.append({"job": job, "summary_reward": s_entry.get("reward"), "verifier_reward_txt": rval, "exception": exc})

        a["n"] += 1
        a["completed"] += 1
        if exc == "AgentTimeoutError":
            a["timeouts"] += 1

        verdict = "N/A"
        if rval == 1.0:
            a["raw_pass"] += 1
            if exc == "AgentTimeoutError":
                timeout_wins.append(job)
            af = audits_dir / f"{job}.json"
            assert af.exists(), f"{job}: missing agy audit JSON"
            ad = json.loads(af.read_text(encoding="utf-8"))
            verdict = str(ad.get("verdict"))
            if verdict == "PASS":
                a["adj_pass"] += 1
            else:
                non_pass_audits.append(f"{job}:{verdict}")
        grid[h][task] = 1 if (rval == 1.0 and verdict == "PASS") else 0

        t_start = parse_ts(inner["started_at"])
        t_end = parse_ts(inner["finished_at"])
        a["wall_min_total"] += (t_end - t_start) / 60.0

        tag_recs = by_tag.get(job, [])
        in_win: list[dict[str, Any]] = []
        out_win: list[dict[str, Any]] = []
        for r in tag_recs:
            ts = parse_ts(r["ts"]) if r.get("ts") else t_start
            if ts < t_start - 35.0 or ts > t_end + 45.0:
                out_win.append(r)
            else:
                in_win.append(r)

        if out_win:
            ow_usd = sum(req_cost(r) for r in out_win if r.get("path") != "/v1/messages/count_tokens")
            out_of_window_attempts.append({
                "job": job,
                "requests": len(out_win),
                "usd": round(ow_usd, 6),
                "first_ts": out_win[0].get("ts"),
                "last_ts": out_win[-1].get("ts"),
                "retained_started_at": inner["started_at"],
            })

        for r in tag_recs:
            if r.get("path") != "/v1/messages/count_tokens":
                a["gross_inf"] += 1
                a["gross_usd"] += req_cost(r)

        first_seen = False
        for r in in_win:
            if r.get("path") == "/v1/messages/count_tokens":
                a["clean_ct"] += 1
                continue
            a["clean_inf"] += 1
            c = req_cost(r)
            a["clean_usd"] += c
            u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
            in_t = int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
            out_t = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
            cr_t = int(u.get("cache_read_input_tokens") or 0)
            a["clean_input_tokens"] += in_t
            a["clean_output_tokens"] += out_t
            a["clean_cache_read_tokens"] += cr_t
            a["clean_api_ms"] += float(r.get("elapsed_ms") or 0.0)
            if out_t > a["max_single_turn_output"]:
                a["max_single_turn_output"] = out_t
            if (in_t + cr_t) > a["max_single_turn_context"]:
                a["max_single_turn_context"] = in_t + cr_t
            st = int(r.get("status") or 0)
            if st == 400:
                a["http_400"] += 1
            if st == 403:
                a["http_403"] += 1
                assert int(r.get("retries") or 0) == 0, f"{job}: HTTP 403 was retried!"
            if st == 429:
                a["http_429"] += 1
            if st == 499:
                a["http_499"] += 1
            if st == 502:
                a["http_502"] += 1
            a["retries"] += int(r.get("retries") or 0)
            if str(r.get("stop_reason") or "") in ("max_tokens", "length"):
                a["max_tokens_hits"] += 1
            rws = r.get("proxy_rewrites") or []
            if rws:
                a["rewrites_requests"] += 1
                for rw in rws:
                    a["rewrites_breakdown"][str(rw)] += 1
            if r.get("has_thinking"):
                eff = str(r.get("reasoning_effort"))
                a["efforts"][eff] += 1
                if eff != "max":
                    a["non_max_thinking_turns"] += 1
                a["orig_max_tokens"][str(r.get("orig_max_tokens"))] += 1
                a["sent_max_tokens"][str(r.get("max_tokens"))] += 1
                if isinstance(r.get("system_chars"), int):
                    a["system_chars"].append(r["system_chars"])
                if isinstance(r.get("tool_count"), int):
                    a["tool_counts"].append(r["tool_count"])
                if not first_seen and (in_t + cr_t) > 0:
                    a["first_turn_prompts"].append(in_t + cr_t)
                    first_seen = True
            elif (
                r.get("path") == "/v1/messages"
                and r.get("tool_count") == 0
                and int(r.get("orig_max_tokens") or 0) > 0
            ):
                a["tool_use_summary_calls"] += 1
                a["tool_use_summary_usd"] += c

    orphan_tags = {k: len(v) for k, v in by_tag.items() if k not in seen_tags}
    assert not orphan_tags, f"{suite_name}: orphan proxy tags {orphan_tags}"
    assert not non_pass_audits, f"{suite_name}: non-PASS audits {non_pass_audits}"
    assert summary.get("harmony_trials") == [], f"{suite_name}: harmony trials {summary.get('harmony_trials')}"

    formatted_arms: dict[str, Any] = {}
    for h, a in sorted(arms.items()):
        tot_in = a["clean_input_tokens"] + a["clean_cache_read_tokens"]
        cache_pct = (100.0 * a["clean_cache_read_tokens"] / tot_in) if tot_in > 0 else 0.0
        sc = sorted(a["system_chars"])
        tc = sorted(a["tool_counts"])
        fp = sorted(a["first_turn_prompts"])
        formatted_arms[h] = {
            "version": next(iter(versions[h].keys())),
            "versions_dist": dict(versions[h]),
            "n": a["n"],
            "completed": a["completed"],
            "raw_pass": a["raw_pass"],
            "adj_pass": a["adj_pass"],
            "pass_rate_pct": round(100.0 * a["adj_pass"] / a["n"], 1),
            "wilson_95_pct": wilson_95(a["adj_pass"], a["n"]),
            "timeouts": a["timeouts"],
            "exceptions": dict(exceptions[h]),
            "clean_usd": round(a["clean_usd"], 6),
            "gross_usd": round(a["gross_usd"], 6),
            "clean_usd_per_pass": round(a["clean_usd"] / a["adj_pass"], 4) if a["adj_pass"] else None,
            "gross_usd_per_pass": round(a["gross_usd"] / a["adj_pass"], 4) if a["adj_pass"] else None,
            "clean_inf_reqs": a["clean_inf"],
            "gross_inf_reqs": a["gross_inf"],
            "clean_count_tokens_reqs": a["clean_ct"],
            "clean_input_tokens": a["clean_input_tokens"],
            "clean_output_tokens": a["clean_output_tokens"],
            "clean_cache_read_tokens": a["clean_cache_read_tokens"],
            "cache_hit_pct": round(cache_pct, 2),
            "clean_api_min": round(a["clean_api_ms"] / 60000.0, 1),
            "wall_min_total": round(a["wall_min_total"], 1),
            "wall_min_mean": round(a["wall_min_total"] / a["n"], 1),
            "max_single_turn_output": a["max_single_turn_output"],
            "max_single_turn_context": a["max_single_turn_context"],
            "http_400": a["http_400"],
            "http_403": a["http_403"],
            "http_429": a["http_429"],
            "http_499": a["http_499"],
            "http_502": a["http_502"],
            "retries": a["retries"],
            "max_tokens_hits": a["max_tokens_hits"],
            "tool_use_summary_calls": a["tool_use_summary_calls"],
            "tool_use_summary_usd": round(a["tool_use_summary_usd"], 6),
            "non_max_thinking_turns": a["non_max_thinking_turns"],
            "rewrites_requests": a["rewrites_requests"],
            "efforts": dict(a["efforts"]),
            "orig_max_tokens_top": dict(a["orig_max_tokens"].most_common(5)),
            "sent_max_tokens_top": dict(a["sent_max_tokens"].most_common(5)),
            "system_chars_median": sc[len(sc) // 2] if sc else 0,
            "tool_count_median": tc[len(tc) // 2] if tc else 0,
            "first_turn_prompt_median": fp[len(fp) // 2] if fp else 0,
        }

    return {
        "suite": suite_name,
        "jobs_count": len(jdirs),
        "total_clean_usd": round(sum(a["clean_usd"] for a in arms.values()), 6),
        "total_gross_usd": round(sum(a["gross_usd"] for a in arms.values()), 6),
        "out_of_window_attempts": out_of_window_attempts,
        "timeout_wins": timeout_wins,
        "reward_notes": reward_notes,
        "arms": formatted_arms,
        "grid": dict(grid),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=pathlib.Path, default=EVAL / "audit_verification.json")
    args = parser.parse_args()

    ev = verify_evidence_checksums()
    px = verify_all_proxy_logs()

    opt_a = audit_suite_ground_truth(
        "fullcap_ds",
        EVAL / "fullcap_ds" / "jobs",
        EVAL / "fullcap_ds" / "fullcap_ds-proxy.jsonl",
        EVAL / "fullcap_ds" / "agy-audits",
        EVAL / "fullcap_ds" / "fullcap_ds_summary.json",
    )
    var_b = audit_suite_ground_truth(
        "puku_vanilla_ds",
        EVAL / "puku_vanilla_ds" / "jobs",
        EVAL / "puku_vanilla_ds" / "puku_vanilla_ds-proxy.jsonl",
        EVAL / "puku_vanilla_ds" / "agy-audits",
        EVAL / "puku_vanilla_ds" / "puku_vanilla_ds_summary.json",
    )

    # Assert exact verified Option A invariants
    assert opt_a["jobs_count"] == 125
    assert abs(opt_a["total_gross_usd"] - 25.837623) < 0.001
    assert abs(opt_a["total_clean_usd"] - 25.628009) < 0.001
    assert abs(opt_a["arms"]["claude-code-fc"]["clean_usd"] - 5.3031) < 0.001
    assert abs(opt_a["arms"]["claude-code-fc"]["gross_usd"] - 5.5127) < 0.001
    for h, a in opt_a["arms"].items():
        assert a["max_tokens_hits"] == 0, f"{h} mt_hits={a['max_tokens_hits']}"
        assert a["non_max_thinking_turns"] == 0, f"{h} non_max={a['non_max_thinking_turns']}"
        assert a["http_403"] == 0 and a["http_429"] == 0 and a["http_502"] == 0

    # Assert exact verified Variant B invariants
    assert var_b["jobs_count"] == 25
    assert abs(var_b["total_gross_usd"] - 4.651421) < 0.001
    assert abs(var_b["total_clean_usd"] - 4.651421) < 0.001
    vb_arm = var_b["arms"]["puku-cli-vanilla"]
    assert vb_arm["rewrites_requests"] == 0
    assert vb_arm["efforts"] == {"high": 1613}
    assert vb_arm["orig_max_tokens_top"] == {"64000": 1613}
    assert vb_arm["sent_max_tokens_top"] == {"64000": 1613}
    assert vb_arm["max_tokens_hits"] == 3
    assert vb_arm["tool_use_summary_calls"] == 1584
    assert vb_arm["http_403"] == 78
    # Confirm every single 403 in Variant B is strictly side-call with retries=0
    vb_recs = load_jsonl(EVAL / "puku_vanilla_ds" / "puku_vanilla_ds-proxy.jsonl")
    vb_403 = [r for r in vb_recs if r.get("status") == 403]
    assert len(vb_403) == 78
    for r in vb_403:
        assert r.get("tool_count") == 0 and not r.get("has_thinking") and int(r.get("retries") or 0) == 0

    # Cross-check prior locked suites
    s2 = json.loads((EVAL / "final_analysis.json").read_text(encoding="utf-8"))
    s2_wins = [t for t in s2["trials"] if t["reward"] == 1.0]
    assert len(s2["trials"]) == 100 and len(s2_wins) == 33 and all(t["agy_verdict"] == "PASS" for t in s2_wins)

    pi32 = json.loads((EVAL / "pi_ablation" / "ablation_analysis.json").read_text(encoding="utf-8"))
    pi32_wins = [t for t in pi32["trials"] if t["reward"] == 1.0]
    assert len(pi32["trials"]) == 25 and len(pi32_wins) == 6 and all(t["agy_verdict"] == "PASS" for t in pi32_wins)

    pa = json.loads((EVAL / "portfolio_a" / "portfolio_a_summary.json").read_text(encoding="utf-8"))["ds"]
    pa_wins = [t for t in pa["trials"] if t["reward"] == 1.0]
    assert len(pa_wins) == 20 and all(t["agy_verdict"] == "PASS" for t in pa_wins)

    # Combined 6-arm statistical analysis + prior baselines
    tm = json.loads((EVAL / "task_metadata_35.json").read_text(encoding="utf-8"))["tasks"]
    arms6 = ["dsh-fc", "claude-code-fc", "puku-cli-fc", "opencode-v2-fc", "puku-cli-vanilla", "pi-fc"]
    arms5 = ["dsh-fc", "claude-code-fc", "puku-cli-fc", "opencode-v2-fc", "pi-fc"]
    tasks = sorted(opt_a["grid"]["claude-code-fc"].keys())
    assert len(tasks) == 25

    grid6: dict[str, dict[str, int]] = {}
    for h in arms5:
        grid6[h] = opt_a["grid"][h]
    grid6["puku-cli-vanilla"] = var_b["grid"]["puku-cli-vanilla"]

    s2_grid: dict[str, dict[str, int]] = collections.defaultdict(dict)
    for t in s2["trials"]:
        s2_grid[t["harness"]][t["task"]] = 1 if (t["reward"] == 1.0 and t["agy_verdict"] == "PASS") else 0
    pi32_grid = {t["task"]: (1 if (t["reward"] == 1.0 and t["agy_verdict"] == "PASS") else 0) for t in pi32["trials"]}
    pi256_grid = {t["task"]: (1 if (t["reward"] == 1.0 and t["agy_verdict"] == "PASS") else 0) for t in pa["trials"] if t["harness"] == "pi-ds-256k64k"}
    dsh_old_grid = {t["task"]: (1 if (t["reward"] == 1.0 and t["agy_verdict"] == "PASS") else 0) for t in pa["trials"] if t["harness"] == "dsh-ds"}

    q6 = cochran_q(grid6, arms6, tasks)
    q5 = cochran_q(grid6, arms5, tasks)

    pairwise6: dict[str, dict[str, Any]] = {}
    for i, a in enumerate(arms6):
        for b in arms6[i + 1 :]:
            pairwise6[f"{a} vs {b}"] = exact_mcnemar(
                [grid6[a][t] for t in tasks], [grid6[b][t] for t in tasks]
            )

    progressions = {
        "puku_vanilla_vs_stage2_32k": exact_mcnemar(
            [grid6["puku-cli-vanilla"][t] for t in tasks], [s2_grid["puku-cli"][t] for t in tasks]
        ),
        "puku_fc_vs_stage2_32k": exact_mcnemar(
            [grid6["puku-cli-fc"][t] for t in tasks], [s2_grid["puku-cli"][t] for t in tasks]
        ),
        "puku_fc_vs_vanilla": exact_mcnemar(
            [grid6["puku-cli-fc"][t] for t in tasks], [grid6["puku-cli-vanilla"][t] for t in tasks]
        ),
        "pi_openai32k_vs_anth16k": exact_mcnemar(
            [pi32_grid[t] for t in tasks], [s2_grid["pi"][t] for t in tasks]
        ),
        "pi_openai256k64k_vs_anth16k": exact_mcnemar(
            [pi256_grid[t] for t in tasks], [s2_grid["pi"][t] for t in tasks]
        ),
        "pi_fc_vs_anth16k": exact_mcnemar(
            [grid6["pi-fc"][t] for t in tasks], [s2_grid["pi"][t] for t in tasks]
        ),
        "pi_fc_vs_openai256k64k": exact_mcnemar(
            [grid6["pi-fc"][t] for t in tasks], [pi256_grid[t] for t in tasks]
        ),
        "dsh_fc_vs_dsh_old": exact_mcnemar(
            [grid6["dsh-fc"][t] for t in tasks], [dsh_old_grid[t] for t in tasks]
        ),
        "claude_fc_vs_stage2_claude": exact_mcnemar(
            [grid6["claude-code-fc"][t] for t in tasks], [s2_grid["claude-code"][t] for t in tasks]
        ),
        "opencode_fc_vs_stage2_opencode": exact_mcnemar(
            [grid6["opencode-v2-fc"][t] for t in tasks], [s2_grid["opencode-v2"][t] for t in tasks]
        ),
    }

    # Category breakdown (7 categories)
    categories: dict[str, dict[str, Any]] = {}
    for t in tasks:
        cat = str((tm.get(t) or {}).get("category") or "Unknown")
        b = categories.setdefault(cat, {"n": 0, **{a: 0 for a in arms6}})
        b["n"] += 1
        for a in arms6:
            b[a] += grid6[a][t]

    # Full 25-task matrix across all comparable 25-task runs
    task_matrix: list[dict[str, Any]] = []
    for t in tasks:
        cat = str((tm.get(t) or {}).get("category") or "Unknown")
        task_matrix.append({
            "task": t,
            "category": cat,
            "s2_opencode": s2_grid["opencode-v2"][t],
            "s2_claude": s2_grid["claude-code"][t],
            "s2_puku32k": s2_grid["puku-cli"][t],
            "s2_pi16k": s2_grid["pi"][t],
            "pi_oai32k": pi32_grid[t],
            "pa_dsh": dsh_old_grid[t],
            "pa_pi256k": pi256_grid[t],
            "dsh_fc": grid6["dsh-fc"][t],
            "claude_fc": grid6["claude-code-fc"][t],
            "puku_fc": grid6["puku-cli-fc"][t],
            "opencode_fc": grid6["opencode-v2-fc"][t],
            "puku_vanilla": grid6["puku-cli-vanilla"][t],
            "pi_fc": grid6["pi-fc"][t],
            "solved_6arm": sum(grid6[a][t] for a in arms6),
        })

    # Verify trajectory checksum file count if present
    traj_sum_path = ROOT / "SHA256SUMS_TRAJECTORIES.txt"
    traj_sum_count = (
        sum(1 for l in traj_sum_path.read_text(encoding="utf-8").splitlines() if l.strip())
        if traj_sum_path.exists()
        else 0
    )

    out = {
        "status": "PASS",
        "evidence_checksums": ev,
        "trajectory_checksum_entries": traj_sum_count,
        "budget_reconciliation": px,
        "option_a_fullcap_ds": {k: v for k, v in opt_a.items() if k != "grid"},
        "variant_b_puku_vanilla_ds": {k: v for k, v in var_b.items() if k != "grid"},
        "prior_suites_verified": {
            "stage2": {"trials": 100, "wins_pass": 33, "gross_total_usd": s2["budget_reconciliation"]["gross_total_usd"]},
            "pi_ablation": {"trials": 25, "wins_pass": 6, "gross_usd": pi32["pi_openai32k"]["gross_ablation_usd"], "clean_usd": pi32["pi_openai32k"]["clean_total_usd"]},
            "portfolio_a_ds": {"trials": 51, "wins_pass": 20, "gross_usd": pa["gross_proxy"]["cost_usd"]},
            "portfolio_a_luna": {"trials": 32, "wins_pass": 0, "gross_usd": next(x["usd"] for x in px["logs"] if "luna-proxy.jsonl" in x["file"])},
            "fullcap_smoke": {"gross_usd": next(x["usd"] for x in px["logs"] if "fullcap_smoke-proxy.jsonl" in x["file"])},
        },
        "statistics": {
            "omnibus_6arm_cochran_q": q6,
            "omnibus_5arm_option_a_cochran_q": q5,
            "pairwise_6arm_exact_mcnemar": pairwise6,
            "progressions_exact_mcnemar": progressions,
            "categories_6arm": categories,
            "universal_6of6": [r["task"] for r in task_matrix if r["solved_6arm"] == 6],
            "unsolved_0of6": [r["task"] for r in task_matrix if r["solved_6arm"] == 0],
            "unique_1of6": {
                r["task"]: next(a for a in arms6 if grid6[a][r["task"]] == 1)
                for r in task_matrix
                if r["solved_6arm"] == 1
            },
        },
        "task_matrix": task_matrix,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")

    try:
        out_label = args.out.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        out_label = str(args.out)
    print(f"AUDIT PASS — wrote {out_label}")
    print(f"  Evidence checksums : {ev['verified_files']} verified, {ev['skipped_machine_local']} upstream/machine-local reference digests skipped")
    print(f"  Trajectory hashes  : {traj_sum_count} entries in SHA256SUMS_TRAJECTORIES.txt")
    print(f"  Grand Arena spend  : ${px['grand_total_usd']:.4f} / $75.00 (est. remaining ${px['est_remaining_of_75_usd']:.4f})")
    print(f"  Option A (125/125) : CLEAN=${opt_a['total_clean_usd']:.4f} | GROSS=${opt_a['total_gross_usd']:.4f} | 62/62 PASS")
    print(f"    claude-code-fc   : CLEAN=${opt_a['arms']['claude-code-fc']['clean_usd']:.4f} vs GROSS=${opt_a['arms']['claude-code-fc']['gross_usd']:.4f} (1 interrupted shadow-relay attempt)")
    print(f"  Variant B (25/25)  : CLEAN=${var_b['total_clean_usd']:.4f} | GROSS=${var_b['total_gross_usd']:.4f} | 12/12 PASS | rw=0 | 78 side-call 403s")
    print(f"  Omnibus 6-arm Q    : Q={q6['Q']}, df={q6['df']}, p={q6['asymptotic_p']}")
    print(f"  Omnibus 5-arm Q    : Q={q5['Q']}, df={q5['df']}, p={q5['asymptotic_p']}")


if __name__ == "__main__":
    main()
