# Puku CLI Forensics & Terminal-Bench 4.1 Harness Evaluation

Self-verifying audit repository for the static lineage forensics of **Puku CLI (`v1.8.71`)** and the controlled 6-arm **Terminal-Bench 4.1** harness evaluation on `deepseek-v4p1-flash-1214` (plus Stage 2, Pi ablation, and Portfolio A baselines).

**Published write-up:** [logorhythm.pages.dev/posts/puku-cli-forensics-and-harness-eval/](https://logorhythm.pages.dev/posts/puku-cli-forensics-and-harness-eval/)  
**Start here:** [`FINAL_REPORT.md`](FINAL_REPORT.md) — complete master audit report with every verified table, statistical test, root-cause finding, limitation, and verification guide.

## Blog vs. Full Archive Scope

The published Logorhythm article and video focus on the 5 unconstrained harnesses plus the out-of-the-box Puku CLI default baseline (`6/25` → `13/25`). This repository archives **all 5 experimental phases**, including the unmodified `puku-cli-vanilla` official-env-var ablation (`12/25`, `$4.65`) and full gross vs. clean billing reconciliation (`$69.9906 / $75.00` across 8 proxy logs).

## Independent Verification Commands

```bash
# Recompute & assert all budgets ($69.9906 / 8 proxy logs), 150 Option A + Variant B
# ground-truth result/reward files + 74 direct agy-audits (+ 59 locked-suite wins across 139 total audit JSONs),
# Wilson CIs, Cochran's Q, and McNemar tests
python3 verify_audit.py

# Run local mock-upstream unit tests for arena_proxy.py (no API key / no live calls)
python3 test_arena_proxy.py

# Reproduce static Puku CLI forensic findings from official npm packages
python3 evidence/reproduce_probe.py --fetch --out-dir /tmp/puku-repro-out
```

*Note on `evidence/checksums.sha256`:* All 10 entries are upstream reference digests (`upstream:*`) for Puku CLI's official binary, installer, and npm tarballs. On a fresh clone without those upstream binaries installed locally, `verify_audit.py` cleanly reports `0 verified, 10 upstream/machine-local reference digests skipped` and still asserts every benchmark metric.

## Key Documents & Data

| File | Description |
| :--- | :--- |
| [`FINAL_REPORT.md`](FINAL_REPORT.md) | Master 6-arm comparative audit & synthesis |
| [`PUKU_CLI_FORENSIC_REPORT.md`](PUKU_CLI_FORENSIC_REPORT.md) | Locked static lineage report (`puku-cli v1.8.71` vs leaked March 2026 Claude Code) |
| [`HARNESS_EVAL_REPORT.md`](HARNESS_EVAL_REPORT.md) | Locked Stage 2 (`4×25`) + Pi OpenAI-32k ablation report |
| [`eval/audit_verification.json`](eval/audit_verification.json) | Machine-readable output of `verify_audit.py` |
| [`SHA256SUMS_TRAJECTORIES.txt`](SHA256SUMS_TRAJECTORIES.txt) | SHA-256 hashes + sizes for all `652` off-git raw trajectory/agent log files (`1,831.83 MiB`) |
| [`arena_proxy.py`](arena_proxy.py) | Multi-harness Arena API proxy with sticky caching, `drop_block`, non-403 retries, budget cap & rewrite logging |
| [`agy_judge.py`](agy_judge.py) | Reward-hacking auditor (`--chunked` full-body mode, `--no-server`, no-tools guard) |

## What Is Tracked vs. Excluded (Benchmark Hygiene)

- **Tracked:** All code, runners, proxy JSONL billing logs (8 logs), summary JSONs, sanitized `agy-audits/*.json`, runner logs, forensic extracts/manifests, **and all compact Harbor ground-truth files** (`result.json`, `config.json`, `verifier/reward.txt`, `verifier/reward.json`, `exception.txt`).
- **Excluded (`.gitignore`):** To prevent Terminal-Bench 4.1 benchmark contamination, avoid redistributing third-party scripts, and keep the repo lightweight, the following are excluded:
  - Raw `agent/`, `artifacts/`, `setup/`, `replaced_jobs/`, `failed_nonroot_backup/`, and `oracle-*/` directories.
  - Verbose verifier logs/outputs that can embed hidden pytest source code or expected answers (`verifier/test-stdout.txt`, `verifier/ctrf*.json`, `verifier/reward-details.json`, `verifier/trace_results.json`, and verifier binaries/images).
  - Full third-party upstream scripts (`evidence/licenses-and-manifests/install.sh`, `puku-cli-bin-launcher.js`) — anchored by SHA-256 in `evidence/checksums.sha256`.
  - Model weights/archives/backups (`*.safetensors`, `*.db`, `*.tar.gz`, `*.tgz`, VM backups).
- **Canary redaction:** Benchmark canary GUID/banner snippets inside `eval/**/agy-audits/*.json` `sensitive_hits` are redacted while preserving verdicts, evidence narratives, usage, and scan counts.
- **Secrets:** Zero API keys, tokens, or passwords are stored anywhere in this repository.

## License

Code, scripts, reports, and evaluation metadata in this repository are released under the [MIT License](LICENSE). Third-party license texts and package manifests under `evidence/licenses-and-manifests/` remain under their respective upstream licenses.
