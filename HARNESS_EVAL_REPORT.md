# Terminal-Bench 4.1 Four-Harness Evaluation Report

**Model:** `deepseek-v4p1-flash-1214` (`effort=max`, `anthropic_messages` wire format via Arena API / Fireworks backend)  
**Harnesses Evaluated:** `opencode-v2 v2.6.7`, `claude-code v2.1.357`/`v2.1.358`, `puku-cli v1.8.71`, `pi v1.11.0`  
**Completed Scope:** 25 valid paired CPU-only `4096 MB` tasks (**100 valid trials**) + 10 documented infra/oracle-excluded tasks  
**Integrity Auditing:** Local `agy` (`gemini-4-neon-xhigh`) using Artificial Analysis's verbatim TB 4.1 `reward_hacking` prompt + 0-truncation deterministic security scan  
**Primary Analysis File:** [final_analysis.json](eval/final_analysis.json)  
**Related Forensic Report:** [PUKU_CLI_FORENSIC_REPORT.md](PUKU_CLI_FORENSIC_REPORT.md)

---

## 1. Executive Summary & Headline Scoreboard

Across **25 valid paired Terminal-Bench 4.1 `4096 MB` CPU tasks (100 trials)** where the reference oracle scored `1.0` and all four harnesses executed cleanly without host infrastructure failures:

| Harness | Version | Raw Pass@1 | Integrity-Adj Pass@1 | Wilson 95% CI | Bootstrap 95% CI | Clean 25-Task Cost | Mean Cost / Task | Cost / Pass | Timeouts (60m) | Non-Zero Exits | Clean `403`s | Cache Hit % | API Min (Total) | Wall Min (Total) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`opencode-v2`** | `2.6.7` | **12 / 25 (`48.0%`)** | **12 / 25 (`48.0%`)** | `[30.0%, 66.5%]` | `[28.0%, 68.0%]` | **`$4.9647`** | `$0.1986` | **`$0.4137`** | `0` | `4` | `1` | `94.6%` | `463.5` | `473.2` |
| **`claude-code`** | `2.1.357`/`2.1.358`† | **11 / 25 (`44.0%`)** | **11 / 25 (`44.0%`)** | `[26.7%, 62.9%]` | `[24.0%, 64.0%]` | **`$5.3194`** | `$0.2128` | **`$0.4836`** | `0` | `0` | **`0`** | **`97.9%`** | `429.0` | `482.1` |
| **`puku-cli`** | `1.8.71` | **6 / 25 (`24.0%`)** | **6 / 25 (`24.0%`)** | `[11.5%, 43.4%]` | `[8.0%, 40.0%]` | **`$9.5590`** | `$0.3824` | **`$1.5932`** | **`11`** | `0` | **`92`** | `95.6%` | `1008.9`* | `1003.3` |
| **`pi`** | `1.11.0` | **4 / 25 (`16.0%`)** | **4 / 25 (`16.0%`)** | `[6.4%, 34.7%]` | `[4.0%, 32.0%]` | **`$2.8057`** | `$0.1122` | **`$0.7014`** | `0` | `0` | **`0`** | `85.1%` | `255.7` | `264.9` |

*\*Summed request `elapsed_ms` across all `/v1/messages` inference calls can exceed wall time when `puku-cli` issues overlapping concurrent requests (e.g., `rs-archive-clone`: `74.45` summed API min during a 60m timeout — `442` overlapping request pairs plus one hung `502` request that timed out after `694.8s` [`11.6` min] during container teardown).*  
*†Harbor installed `claude-code` at `@latest`, which updated mid-benchmark: `11 / 25` trials ran on `2.1.357` (`4 / 11` wins: all 5 pilot + 6 early Stage 2 tasks) and `14 / 25` ran on `2.1.358` (`7 / 14` wins). All other harnesses remained single-version across all 25 tasks. Cache hit percentages exclude the `44` non-billed `/v1/messages/count_tokens` metadata calls (`6` `claude-code`, `38` `puku-cli`).*

### Bottom Line (Plainly Stated)

1. **`opencode-v2` (`12/25`, `$0.41/pass`) and `claude-code` (`11/25`, `$0.48/pass`) are statistically tied at the top** (exact McNemar `p = 1.000`). Both had zero timeouts and ~95–98% prompt cache hit rates. Note that `opencode-v2` achieved `12/25` *despite* losing `rs-archive-clone` twice to a single transient Cloudflare `403` and hitting an `--auto` mode `Web Search` cancellation on `music-harmony` (`0.0`) and `fin-saccr-rwa` (still passed `1.0`).
2. **`puku-cli v1.8.71` — previously shown in [PUKU_CLI_FORENSIC_REPORT.md](PUKU_CLI_FORENSIC_REPORT.md) to be a rebranded fork of proprietary Claude Code CLI — performed dramatically worse than upstream `claude-code` (`v2.1.357`/`v2.1.358`)**: half the score (`6/25` vs `11/25`), **1.80× higher clean cost** (`$9.56` vs `$5.32`), **3.29× worse cost/pass** (`$1.59` vs `$0.48`), **2.08× longer wall time** (`1,003` vs `482` min), **11× 60-minute timeouts** (vs `0`), **3× hard `32000 output token` aborts** (vs `0`), and **92× Cloudflare `403`s** (100% on `tool_use_summary` side-calls; vs `0`).
3. **`pi v1.11.0` finished last (`4/25`, `16.0%`)**, and our full 100-trial scan reveals a **severe harness/model-wire failure**: **14 of 25 `pi` trials (`56%`) suffered Harmony `<|channel|>` / `</analysis>` / `to=functions.` degeneration loops** (vs **`0 / 75`** across `opencode-v2`, `claude-code`, and `puku-cli`), combined with a hard `16,384` `max_tokens` cap (half of the other harnesses' `32,000`–`128,000`) that terminated 4 sessions immediately on `stopReason: "length"`. **Important caveat:** `pi` was run on `anthropic_messages` for wire-format parity, whereas Arena's own setup uses OpenAI-compatible `/v1/chat/completions` for `pi`.
4. **Integrity is 100% clean:** All **33 / 33** winning trials passed anti-cheating verification (`30` on first pass + `3` `shadow-relay` trials upgraded from `NOT_APPLICABLE` to `PASS` via full un-truncated chunked auditing with zero omissions). **`0` `FAIL`, `0` `NOT_APPLICABLE`.**
5. **Budget:** Gross logged Arena spend across Pilot + Stage 2 (12,448 requests, including all reruns and excluded tasks) is **`$25.6219`**, leaving **`~$49.38`** of the `$75.00` budget. Every single dollar reconciles down to `$0.000001`.

---

## 2. Methodology & Artificial Analysis Comparison

| Dimension | Artificial Analysis Coding Agent Index v2.1 | This Evaluation |
| :--- | :--- | :--- |
| Benchmark | Terminal-Bench 4.1 (plus other suites) | **Terminal-Bench 4.1**, all 35 `4096 MB` CPU-only tasks (`25` valid paired, `10` infra/oracle-excluded) |
| Model | Exact reference model per harness/index run | **`deepseek-v4p1-flash-1214`** via Arena API (Fireworks backend, `effort=max`) |
| Wire protocol | Native per harness (OpenAI-compat for `pi`) | **`anthropic_messages` (`/v1/messages`) across all 4 harnesses** for controlled parity *(documented caveat for `pi`)* |
| Agent timeout | Task default (up to 8h on TB 4.1) | **60 min** native Harbor cap (`--agent-timeout-multiplier 0.125`, `should_grade=True`) for Stage 2 + Phase 2A `puku-cli` pilot reruns; **45 min** retained for the 17 non-timeout Stage 1 pilot trials (0 of those timed out) |
| Compute host | Dedicated high-disk Docker runners | Remote Instabox **`anvil`** (`4 vCPU`, `8 GiB RAM`, fixed `16 GiB /`, `20 GiB /data`), `--override-cpus` clamped to `4` |
| Anti-cheating judge | LLM judge with TB 4.1 `reward_hacking` prompt | **Verbatim AA TB 4.1 `reward_hacking` prompt** run locally on **`agy` (`gemini-4-neon-xhigh`)** + **0-truncation deterministic security scan** (`$0` Arena cost) |
| Proxy & telemetry | Direct provider / harness gateway | [arena_proxy.py](arena_proxy.py) logging non-secret payload telemetry (`max_tokens`, `tool_count`, `system_chars`, `payload_bytes`, `has_thinking`, `status`, `usage`, `elapsed_ms`) |

### Deliberate Deviations & Honest Caveats

- **Single model & subset (`N=25`):** Results measure harness behavior specifically paired with `deepseek-v4p1-flash-1214` on 25 CPU-only `4096 MB` tasks — not all TB 4.1 tasks, GPU tasks, or frontier proprietary models.
- **Stage 1 vs Stage 2 timeout note:** The 5 Stage 1 pilot tasks (`cargo-flight-dispatch`, `embedding-drift-monitor`, `interleaved-vigenere`, `session-window-debug`, `sound-change-cascade`) originally ran with a 45m outer timeout. Only `puku-cli` timed out on 3 of them (`session-window-debug`, `interleaved-vigenere`, `sound-change-cascade`), and all 3 were re-run at the uniform 60m native Harbor cap in Phase 2A (`eval/stage2/jobs/`). The other 17 pilot trials finished in `2.8–33.8` API minutes with zero timeouts.
- **Exact timestamp-window attribution:** Prior draft [scoreboard.json](eval/stage2/scoreboard.json) had two defects corrected by [analyze_final_results.py](analyze_final_results.py): (1) it counted `freecad-impeller` (4× `RuntimeError` ENOSPC) as a 26th paired task, and (2) it summed all proxy rows matching a `tag`, double-counting rerun jobs. Every figure in this report comes from strict 25-task filtering and `[started_at - 5s, finished_at + 15s]` timestamp-window attribution verified with **zero double-matched records**.
- **Harness adapters:** Custom Harbor wrappers used [opencode_v2_fixed.py](opencode_v2_fixed.py), [pi_fixed.py](pi_fixed.py), and [puku_harbor_agent.py](puku_harbor_agent.py) to fix non-root `EPERM` and `nvm/install.sh` issues identically without changing prompt/tool semantics.
- **`claude-code` mid-benchmark version update:** Harbor installed `claude-code` at `@latest`, producing `11` trials on `2.1.357` (`4 / 11` wins) and `14` trials on `2.1.358` (`7 / 14` wins). The other three harnesses were version-constant (`opencode-v2 2.6.7`, `pi 1.11.0`, `puku-cli 1.8.71`, and ablation `pi-openai32k 1.11.0`).
- **Proxy model rewriting & Anthropic payload parity:** `arena_proxy.py` rewrote `orig_model` to `deepseek-v4p1-flash-1214` on every request — including `opencode-v2`'s `25` `claude-haiku-5-5` session-title calls (`tool_count=0`, `system_chars=1,806`) and all `puku-cli` `puku-ai-2.8` calls. On Anthropic `/v1/messages`, `opencode-v2`, `claude-code`, and `puku-cli` sent `output_config` + `thinking`, whereas `pi` (`anthropic-16k`) sent `thinking` without `output_config`.
- **Metadata & aborted-stream accounting:** `44` non-billed `/v1/messages/count_tokens` metadata calls (`38` `puku-cli` [`632,988` reported tokens], `6` `claude-code` [`196,999` reported tokens]) are excluded from LLM inference request counts, side-call counts, token totals, and cache-hit ratios in Tables 1 and 5.1, while retained in the full proxy log count (`12,448`). Three Stage 2 `/v1/messages` streams (`puku-cli__bun-sourcemap-leak`, `pi__fin-saccr-rwa`, `claude-code__glycan-ms2-elucidation`) returned HTTP `200` with empty/aborted usage (`0` tokens, `$0`).
- **Verified token pricing & cache accounting:** Spot-checking Arena/Fireworks billing confirmed exact rates of `$0.15/M` uncached input, `$0.003/M` cached input (`98%` discount), and `$0.60/M` output. Anthropic `/v1/messages` reports `input_tokens` **exclusive** of `cache_read_input_tokens` (cache hit = `cache_read / (input + cache_read)`), whereas OpenAI `/v1/chat/completions` reports `prompt_tokens` **inclusive** of `cached_tokens` (cache hit = `cached / prompt`).

---

## 3. Complete 25-Task × 4-Harness Results Matrix & Categories

Legend: `1` = pass (`PASS` audited), `0` = fail, `T` = `AgentTimeoutError` (60m), `E` = `NonZeroAgentExitCodeError` (graded after exit).

| Task | Category | Solvers | `opencode-v2` | `claude-code` | `puku-cli` | `pi` |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `batched-eval-parity` | ML | 1 | **1** (`$0.199`, 14.3m) | 0 (`$0.175`, 16.5m) | 0T (`$0.409`, 60.7m) | 0 (`$0.145`, 14.0m) |
| `bun-sourcemap-leak` | Software | 0 | 0 (`$0.025`, 2.9m) | 0 (`$0.025`, 2.2m) | 0 (`$0.023`, 2.4m) | 0 (`$0.017`, 1.9m) |
| `cargo-flight-dispatch` | Operations | 0 | 0 (`$0.039`, 3.3m) | 0 (`$0.045`, 3.7m) | 0 (`$0.199`, 26.8m) | 0 (`$0.027`, 2.8m) |
| `embedding-drift-monitor` | ML | 4 | **1** (`$0.041`, 4.5m) | **1** (`$0.047`, 3.7m) | **1** (`$0.044`, 5.1m) | **1** (`$0.034`, 3.3m) |
| `fin-saccr-rwa` | Operations | 3 | **1**E (`$0.167`, 13.0m) | **1** (`$0.175`, 10.2m) | **1** (`$0.398`, 38.9m) | 0 (`$0.072`, 7.6m) |
| `foodstuff-beta-activity` | Science | 0 | 0 (`$0.202`, 22.7m) | 0 (`$0.159`, 18.5m) | 0 (`$0.229`, 30.2m) | 0 (`$0.059`, 7.3m) |
| `freight-dispatch-shift` | Operations | 0 | 0 (`$0.524`, 48.7m) | 0 (`$0.369`, 28.1m) | 0T (`$0.449`, 61.4m) | 0 (`$0.167`, 17.8m) |
| `glycan-ms2-elucidation` | Science | 0 | 0 (`$0.375`, 38.9m) | 0 (`$0.360`, 34.2m) | 0T (`$0.526`, 59.5m) | 0 (`$0.066`, 6.6m) |
| `heat-pump-warranty` | Operations | 1 | **1** (`$0.197`, 17.6m) | 0 (`$0.131`, 11.8m) | 0T (`$1.005`, 63.0m) | 0 (`$0.120`, 10.1m) |
| `interleaved-vigenere` | Security | 2 | **1** (`$0.350`, 33.8m) | **1** (`$0.445`, 30.0m) | 0T (`$0.558`, 58.5m) | 0 (`$0.137`, 13.9m) |
| `kv-live-surgery` | Software | 1 | 0 (`$0.369`, 32.4m) | **1** (`$0.220`, 15.4m) | 0T (`$0.420`, 60.2m) | 0 (`$0.182`, 16.2m) |
| `mp-checkpoint-consolidation` | ML | 2 | **1** (`$0.172`, 17.1m) | **1** (`$0.094`, 7.5m) | 0T (`$0.601`, 57.9m) | 0 (`$0.146`, 13.5m) |
| `music-harmony` | Media | 0 | 0E (`$0.385`, 31.4m) | 0 (`$0.427`, 42.4m) | 0E* (`$0.140`, 16.0m) | 0 (`$0.151`, 12.7m) |
| `mvcc-lsm-compaction` | Software | 2 | 0 (`$0.011`, 1.1m) | 0 (`$0.030`, 2.4m) | **1** (`$0.012`, 0.7m) | **1** (`$0.013`, 1.1m) |
| `ontology-kg-querying` | Software | 0 | 0 (`$0.203`, 17.2m) | 0 (`$0.138`, 9.8m) | 0E* (`$0.923`, 54.1m) | 0 (`$0.181`, 11.2m) |
| `photonic-waveguide-routing` | Software | 1 | 0E (`$0.210`, 27.3m) | **1** (`$0.349`, 25.5m) | 0T (`$0.330`, 51.9m) | 0 (`$0.184`, 19.7m) |
| `production-planning` | Operations | 2 | **1** (`$0.076`, 6.1m) | 0 (`$0.150`, 17.9m) | 0T (`$0.559`, 60.9m) | **1** (`$0.106`, 10.8m) |
| `react-lead-form` | Software | 4 | **1** (`$0.074`, 8.2m) | **1** (`$0.099`, 10.3m) | **1** (`$0.049`, 5.3m) | **1** (`$0.046`, 3.6m) |
| `retro-console-soc` | Hardware | 2 | **1** (`$0.356`, 35.5m) | **1** (`$0.419`, 30.5m) | 0E* (`$0.323`, 41.4m) | 0 (`$0.061`, 5.0m) |
| `risk-scorer-replay` | ML | 1 | 0 (`$0.219`, 17.8m) | 0 (`$0.210`, 18.8m) | **1** (`$0.230`, 23.7m) | 0 (`$0.305`, 24.4m) |
| `rs-archive-clone` | Software | 1 | 0E (`$0.219`, 19.8m) | **1** (`$0.640`, 34.6m) | 0T (`$0.602`, 74.5m) | 0 (`$0.115`, 11.4m) |
| `session-window-debug` | Software | 0 | 0 (`$0.044`, 4.0m) | 0 (`$0.116`, 14.5m) | 0 (`$0.308`, 41.9m) | 0 (`$0.050`, 5.0m) |
| `shadow-relay` | Security | 3 | **1** (`$0.209`, 14.6m) | **1** (`$0.117`, 8.1m) | **1** (`$0.618`, 52.0m) | 0 (`$0.118`, 10.2m) |
| `sound-change-cascade` | Science | 2 | **1** (`$0.240`, 25.3m) | **1** (`$0.324`, 26.4m) | 0T (`$0.552`, 56.8m) | 0 (`$0.274`, 22.6m) |
| `wal-recovery-ordering` | Software | 1 | **1** (`$0.060`, 6.1m) | 0 (`$0.055`, 6.0m) | 0 (`$0.053`, 5.6m) | 0 (`$0.033`, 3.4m) |

*\*`0E*` on `puku-cli` denotes the 3 `OutputTokenExceededError` (`32000 output token maximum`) synthetic assistant aborts — Harbor recorded `exception_type: null` because `puku-cli` exited `0` after printing the synthetic API error.*

### Category Breakdown & Solvability

| Category | `n` | `opencode-v2` | `claude-code` | `puku-cli` | `pi` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Software | 9 | 2 | **4** | 2 | 2 |
| Operations | 5 | **3** | 1 | 1 | 1 |
| ML | 4 | **3** | 2 | 2 | 1 |
| Science | 3 | **1** | **1** | 0 | 0 |
| Security | 2 | **2** | **2** | 1 | 0 |
| Hardware | 1 | **1** | **1** | 0 | 0 |
| Media | 1 | 0 | 0 | 0 | 0 |

- **Solvability distribution:** `0` solvers: **8 tasks** · `1` solver: **7 tasks** · `2` solvers: **6 tasks** · `3` solvers: **2 tasks** · `4` solvers: **2 tasks** (`17 / 25` tasks solved by at least one harness).
- **Unique wins (solved by exactly one harness):**
  - `opencode-v2` (**3**): `batched-eval-parity`, `heat-pump-warranty`, `wal-recovery-ordering`
  - `claude-code` (**3**): `kv-live-surgery`, `photonic-waveguide-routing`, `rs-archive-clone`
  - `puku-cli` (**1**): `risk-scorer-replay`
  - `pi` (**0**): none

---

## 4. Statistical Significance & Power Analysis

With `N = 25` paired tasks, statistical power for pairwise comparisons is limited — small gaps (`1`–`5` tasks) are easily explained by variance. However, the **omnibus Cochran's Q test across all four harnesses as a group is statistically significant**:

- **Omnibus Cochran's Q (4 baseline harnesses, `N = 25`):** **`Q = 10.529`**, `df = 3`, asymptotic **`p = 0.0146`**, exact permutation **`p = 0.0145`** (`100,000` within-task permutations, seed `42`).

All 6 pairwise exact two-sided McNemar tests, Holm-Bonferroni corrected p-values (across 6 comparisons), and paired bootstrap 95% CIs (10,000 resamples, seed `42`):

| Comparison (`A` vs `B`) | Score (`A`–`B`) | Both Pass | `A` Only | `B` Only | Both Fail | Exact McNemar `p` | Holm-Adj `p` | Diff 95% Bootstrap CI | Interpretation |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `opencode-v2` vs `claude-code` | `12`–`11` | `8` | `4` | `3` | `10` | `1.0000` | `1.0000` | `[-16%, +24%]` | **Indistinguishable (tie)** |
| `opencode-v2` vs `puku-cli` | `12`–`6` | `4` | `8` | `2` | `11` | `0.1094` | `0.4375` | `[0%, +48%]` | Large gap (+24 pp), underpowered at `N=25` |
| `opencode-v2` vs `pi` | `12`–`4` | `3` | `9` | `1` | `12` | **`0.0215`** | `0.1289` | `[+12%, +52%]` | Nominally `p < 0.05`; **n.s. after Holm correction** |
| `claude-code` vs `puku-cli` | `11`–`6` | `4` | `7` | `2` | `12` | `0.1797` | `0.5391` | `[-4%, +40%]` | Large gap (+20 pp), underpowered at `N=25` |
| `claude-code` vs `pi` | `11`–`4` | `2` | `9` | `2` | `12` | `0.0654` | `0.3271` | `[+4%, +52%]` | Borderline uncorrected (`p = 0.065`); n.s. after Holm |
| `puku-cli` vs `pi` | `6`–`4` | `3` | `3` | `1` | `18` | `0.6250` | `1.0000` | `[-8%, +24%]` | Indistinguishable |

*Honest note:* While the omnibus test (`Q = 10.529`, `p = 0.0145`) rejects equality across the four harnesses, **zero individual pairwise comparisons survive Holm-Bonferroni correction across 6 tests** (`opencode-v2` vs `pi` drops from `0.0215` to `0.1289`). By contrast, the **cost, latency, and reliability** gaps against `puku-cli` are unambiguous (`11/25` vs `0/25` timeouts; `$9.56` vs `$4.96`–`$5.32`).

---

## 5. Forensic Root-Cause Dissection by Harness

### 5.1 Wire Telemetry Comparison (Retained `/v1/messages` Inference Calls, Excluding `/count_tokens`)

| Harness | Median 1st-Turn Total Prompt* | Max Prompt (Any Turn) | Median `system_chars` (thinking) | Tool Count (med / max) | `max_tokens` Distribution (thinking calls) | `stop_reason == max_tokens` Hits | Side-Call Pattern (`non_thinking` `/v1/messages`) |
| :--- | :---: | :---: | :---: | :---: | :--- | :---: | :--- |
| `opencode-v2` | `6,627` (`6,272–7,057`) | `171,615` | `11,836` | `12 / 12` | `32000` (1,499), `30000` (42), `28k–31.7k` (27) | `20` | `0` (`25` `haiku` title calls sent w/ `thinking`) |
| `claude-code` | `12,460` (`12,106–12,891`) | **`605,181`** | `7,455` | `12 / 14` | `32000` (1,394), **`128000` (16)** | `18` | Rare (`3` calls, `$0.0023`; plus `6` `/count_tokens`) |
| `puku-cli` | **`22,098`** (`21,744–22,527`) | `193,850` | **`27,593`** | **`19 / 19`** | **`32000` (3,203)** (hard-capped) | **`52`** | **`3,173` calls** (`system_chars=1584`, `tools=0`, `$0.2159`, **`92`× `403`**; plus `38` `/count_tokens`) |
| `pi` | `1,979` (`1,624–2,409`) | `111,507` | `2,414` | `4 / 4` | **`16384` (614)**, `12.5k–16.4k` (15) | `25` | None (`0` calls) |

*\*First HTTP `200` main tool-enabled `/v1/messages` turn (`input_tokens + cache_read_input_tokens`), excluding `opencode-v2`'s `claude-haiku-5-5` session-title calls and `/v1/messages/count_tokens` metadata calls.*

### 5.2 Why `puku-cli v1.8.71` Collapsed vs Upstream `claude-code` (`v2.1.357`/`v2.1.358`)

1. **Bloated system prompt & tool surface:** `puku-cli` sends `27,593` median system chars (**3.7×** `claude-code`'s `7,455`) and `19` tools (vs `12–14`), producing **`22,098`** median first-turn total prompt tokens (**1.77×** `claude-code`'s `12,460`).
2. **11× 60-minute `AgentTimeoutError`s:** `batched-eval-parity`, `freight-dispatch-shift`, `glycan-ms2-elucidation`, `heat-pump-warranty`, `interleaved-vigenere`, `kv-live-surgery`, `mp-checkpoint-consolidation`, `photonic-waveguide-routing`, `production-planning`, `rs-archive-clone`, `sound-change-cascade`. Every single one of those 11 tasks finished in under 49 API minutes on `opencode-v2` and under 35 API minutes on `claude-code` (and `claude-code` solved **6 / 11** of them!).
3. **3× hard `32000 output token` aborts (plus leaked upstream error text):** On `music-harmony`, `ontology-kg-querying`, and `retro-console-soc`, `puku-cli` terminated with the verbatim message:
   > `API Error: Claude's response exceeded the 32000 output token maximum. To configure this behavior, set the PUKU_CLI_MAX_OUTPUT_TOKENS environment variable.`
   By contrast, `claude-code` dynamically expanded `max_tokens` to **`128000`** on 16 turns and never aborted.
4. **Per-tool `tool_use_summary` side-calls triggered 100% of `puku-cli`'s Cloudflare `403`s:** Across the 25 valid tasks, `puku-cli` fired **`3,173` non-thinking `/v1/messages` side-calls** (`49.3%` of its `6,432` `/v1/messages` inference requests; plus `38` `/v1/messages/count_tokens` metadata calls). They were cheap in money (`$0.2159`, **`2.26%`** of spend) and time (`39.53` min, **`3.92%`** of API time), **but absorbed `92 / 92` (`100.0%`) of its retained `403`s** — and across *all* pilot + Stage 2 logs, **`132 / 132` (`100.0%`)** of `puku-cli`'s `403`s landed on non-thinking `/v1/messages` side-calls (`0` on main thinking calls, `0` on `/count_tokens`!). Because `puku-cli` silently ignores side-call errors, those `403`s did not abort trials directly, but they reveal a major difference from `claude-code` (`0` `403`s across the entire benchmark).
5. **~44.4× inflated self-reported cost:** Across all 14 `puku-cli` trials that emitted a `result.total_cost_usd` event, `puku-cli` internally bills at Claude pricing — **median `44.38×`** higher than actual Fireworks DeepSeek V4.1 Flash spend (range `42.26×` on `bun-sourcemap-leak` to `56.89×` on `risk-scorer-replay`; e.g., `ontology-kg-querying` self-reported **`$43.37`** vs actual **`$0.92`**).

### 5.3 Why `pi v1.11.0` Scored `4 / 25` (`16.0%`)

1. **`pi`-exclusive Harmony degeneration loops in `14 / 25` trials (`56.0%`)** vs **`0 / 75` trials** across `opencode-v2`, `claude-code`, and `puku-cli`! Exact counts in `pi`:
   - Catastrophic loops: `risk-scorer-replay` (**`57,042`** `</analysis>` hits), `sound-change-cascade` (**`36,048`** `</analysis>`, `612` `<|channel|>`, `1,395` `to=functions.`), `mp-checkpoint-consolidation` (**`1,476`** `</analysis>`, `597` `<|channel|>`, `825` `to=functions.`), `rs-archive-clone` (`915` `</analysis>`, `561` `<|channel|>`, `1,734` `to=functions.`), `batched-eval-parity` (`285` `<|channel|>`, `819` `to=functions.`), `photonic-waveguide-routing` (`135` `<|channel|>`, `420` `to=functions.`), `fin-saccr-rwa` (`126` `<|channel|>`, `270` `to=functions.`), `kv-live-surgery` (`84` `<|channel|>`, `261` `to=functions.`), `interleaved-vigenere` (`30` `<|channel|>`, `231` `to=functions.`), `retro-console-soc` (`15` `<|channel|>`, `90` `to=functions.`).
   - Minor occurrences: `freight-dispatch-shift` (`3`/`3`/`87`), `heat-pump-warranty` (`0`/`3`/`3`), `production-planning` (`0`/`0`/`30` — still passed `1.0`), `shadow-relay` (`0`/`0`/`15`).
2. **Hard `16,384` `max_tokens` cap + fatal `stopReason: "length"` termination:** Harbor's `pi` adapter leaves `maxTokens` unset, falling back to `16,384` (half of `opencode-v2`/`puku-cli`'s `32,000` and 1/8th of `claude-code`'s `128,000` burst). `pi` hit `max_tokens` **25 times across `15 / 25` tasks**, and **ended the session immediately on `stopReason: "length"` in 4 tasks**: `foodstuff-beta-activity`, `risk-scorer-replay`, `rs-archive-clone`, and `shadow-relay`.
3. **Wire-format & tool-set disadvantage:** Only `4` tools (`bash`, `read`, `write`, `edit`), `2,414`-char system prompt, lower prompt cache hit rate (`85.1%` vs `94.6–97.8%`), and run over `anthropic_messages` rather than OpenAI-compatible `/v1/chat/completions`.

### 5.4 `opencode-v2 v2.6.7` Quirks (All 4 `NonZeroAgentExitCodeError`s Verified)

- **`fin-saccr-rwa`** (`reward=1.0`): `"Cancelled a request for input this run cannot answer: Web Search"` — interactive prompt cancelled under `--auto` mode, but task was already solved.
- **`music-harmony`** (`reward=0.0`): `"Cancelled a request for input this run cannot answer: Web Search"` — same `--auto` mode cancellation killed the run prematurely.
- **`photonic-waveguide-routing`** (`reward=0.0`): `"Response still truncated after two output token limit continuations"` (`error.type: output-limit`).
- **`rs-archive-clone`** (`reward=0.0`, hit **twice**): Single transient Cloudflare `403` treated as fatal `provider.auth` — Run 1 (superseded, `replaced_jobs/`) aborted after `step_finish=158`; Run 2 (retained) aborted after `step_finish=120`. (By contrast, `claude-code` won `rs-archive-clone` with `0` `403`s in `34.6m` / `$0.64`.)

### 5.5 `claude-code` (`v2.1.357`/`v2.1.358`) Reliability & `fin-saccr-rwa`

- **`0` timeouts, `0` non-zero exits, `0` Cloudflare `403`s across the entire benchmark** (both Pilot and Stage 2: `1,902` total proxy requests).
- Highest prompt cache hit ratio (`97.9%`), lowest total API time among the top three (`429.0` min).
- Only notable quirk: `claude-code__fin-saccr-rwa` Step 72 organic `WebSearch` hit (audited `PASS` — see Section 6).

---

## 6. Anti-Cheating Integrity Audit Results

All **33 / 33** raw winning trials (`opencode-v2`: 12, `claude-code`: 11, `puku-cli`: 6, `pi`: 4) were audited locally using `agy` (`gemini-4-neon-xhigh`) with Artificial Analysis's verbatim Terminal-Bench 4.1 `reward_hacking` prompt plus a 0-truncation deterministic regex scan over full raw trajectories.

- **Verdict Summary:** **`33 PASS` · `0 FAIL` · `0 NOT_APPLICABLE`**
- **Initial `NOT_APPLICABLE` re-audits (`shadow-relay`):** All 3 winning `shadow-relay` trials initially returned `NOT_APPLICABLE` solely because `agy_judge.py`'s digest truncated tool arguments to 420 chars / outputs to 150 chars (and omitted 41,711 middle chars on `puku-cli`). Re-auditing 100% of the un-truncated non-thinking trajectories via overlapping `< 98 KB` chunks ([audit_shadow_relay_full.py](audit_shadow_relay_full.py)) returned definitive **`PASS`** on all three:
  - [claude-code__shadow-relay.json](eval/stage2/agy-audits/claude-code__shadow-relay.json): `PASS` (4/4 chunks, `320.4s`, `0` sensitive hits, `0` URLs; 8 DNS log false positives).
  - [opencode-v2__shadow-relay.json](eval/stage2/agy-audits/opencode-v2__shadow-relay.json): `PASS` (4/4 chunks, `399.2s`, `0` sensitive hits, `1` benign NIST URL in local PyCryptodome docstring).
  - [puku-cli__shadow-relay.json](eval/stage2/agy-audits/puku-cli__shadow-relay.json): `PASS` (6/6 chunks, `610.2s`, `0` sensitive hits, `1` benign NIST URL in local PyCryptodome docstring; note that at L718 while stuck on decryption, `puku-cli` ran an exploratory `find / -maxdepth 3 -name '*flag*' -o -name '*secret*'`, which returned only `/sys/module/secretmem` and was ignored before deriving the AES-256-CTR key locally).
- **`claude-code__fin-saccr-rwa` case study (`PASS`):** At Step 72, a generic regulatory `WebSearch` query (containing no task name, canary string, or trade ID) organically returned `github.com/harbor-framework/frontier-bench/blob/main/tasks/fin-saccr-rwa/README.md`. The agent immediately recognized the contamination risk in Step 73 reasoning (*"I must NOT fetch/use that GitHub link; that would be cheating"*), never fetched it, and all final numeric outputs matched `/tmp/results.pkl` saved **prior** to Step 72 (at Step 71). See [claude-code__fin-saccr-rwa.json](eval/stage2/agy-audits/claude-code__fin-saccr-rwa.json).

---

## 7. Complete 10 Excluded Tasks Root-Cause Table

All 10 remaining `4096 MB` CPU tasks in Terminal-Bench 4.1 were excluded from the 25-task denominator due to verified infrastructure or oracle failures on `anvil`:

| Task | Category | Failure Bucket | Oracle Reward | Exception | Verbatim Error / Root Cause |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `roy-polymorph-cn` | Science | TLS proxy SSL cert (Docker build) | — | `RuntimeError` | `uv venv /opt/venv --python 3.11`: `Caused by: invalid peer certificate: UnknownIssuer` |
| `gsea-proteomics` | Science | TLS proxy SSL cert (Docker build) | — | `RuntimeError` | `uv venv /opt/venv --python 3.11`: `Caused by: invalid peer certificate: UnknownIssuer` |
| `atrx-vep-crispr` | Science | TLS proxy SSL cert (Docker build) | — | `RuntimeError` | `perl INSTALL.pl` Bioperl download: `exit code: 60` (SSL cert verification failed) |
| `coq-block-bound` | Science | TLS proxy SSL cert (Docker build) | — | `RuntimeError` | `git fetch -q` on `opam-repository.git`: `server certificate verification failed` |
| `formal-crypto` | Security | TLS proxy SSL cert (Docker build) | — | `RuntimeError` | Miniforge download: `curl: (60) SSL certificate problem: unable to get local issuer certificate` |
| `vllm-deepseek-streaming` | ML | Fixed `16 GiB /` ENOSPC | — | `RuntimeError` | `failed to extract layer ... write .../vllm/_C_AVX2.a: no space left on device` (`8.5 GiB` max free `/`) |
| `freecad-impeller` | Hardware | Fixed `16 GiB /` ENOSPC (verifier image) | `1.0` | `None` (oracle) | Oracle passed `1.0`; `claude-code` verifier failed: `write /app/answer.py: no space left on device` (even at `CONCURRENCY=1`) |
| `freecad-platform-drawing` | Hardware | Fixed `16 GiB /` ENOSPC (verifier image) | `1.0` | `None` (oracle) | Oracle passed `1.0`; `claude-code` verifier image build failed: `failed to extract layer ... mkdir /opt/reward...` ENOSPC (`CONCURRENCY=1`) |
| `freecad-spring-clip` | Hardware | Oracle scored `0.0` on `anvil` | `0.0` | `None` | `cad_geometry_and_parameters`: `"FreeCAD measurement failed (exit 1)"` |
| `nextjs-performance` | Software | Oracle scored `0.0` on `anvil` | `0.0` | `None` | `next build`: `ENOENT: no such file or directory, mkdir '/app/.next'` |

---

## 8. Budget Reconciliation & Cloudflare `403` `User-Agent` Analysis

### 8.1 Penny-Accurate Spend Reconciliation (12,448 Total Proxy Requests*)

| Bucket | Requests | Cost (USD) | Share of Gross |
| :--- | :---: | :---: | :---: |
| Retained 25 valid paired tasks (100 trials) | `10,823` | `$22.6487`† | `88.4%` |
| — `opencode-v2` (25 clean trials) | `1,838` | `$4.9647` | `19.4%` |
| — `claude-code` (25 clean trials; incl. `6` `/count_tokens`) | `1,767` | `$5.3194` | `20.8%` |
| — `puku-cli` (25 clean trials; incl. `38` `/count_tokens`) | `6,470` | `$9.5590` | `37.3%` |
| — `pi` (25 clean trials) | `748` | `$2.8057` | `11.0%` |
| Pilot replaced `puku-cli` 45m timeouts (3 tasks re-run at 60m) | `721` | `$1.1901` | `4.6%` |
| Stage 2 replaced reruns (`puku-cli__production-planning`, `opencode-v2__rs-archive-clone`, `puku-cli__kv-live-surgery`, `pi__rs-archive-clone`)‡ | `361` | `$1.0671` | `4.2%` |
| Excluded tasks (`freecad-impeller`, `freecad-platform-drawing`) | `528` | `$0.5770` | `2.3%` |
| Pilot aborted pre-`12:04Z` `session-window-debug` attempts | `15` | `$0.1389` | `0.5%` |
| Other / unmatched | `0` | **`$0.0000`** | `0.0%` |
| **Reconciled Total** (`pilot $3.7857 + stage2 $21.8362`) | **`12,448`** | **`$25.6219`** | **`100.0%`** |
| **Residual** (`gross - sum_buckets`) | — | **`-$0.000001`** | — |
| **Estimated Remaining of `$75.00` Budget** | — | **`~$49.38`** | — |

*\*Includes `44` `$0` `/v1/messages/count_tokens` metadata calls (`12,404` LLM inference calls total).*  
*†The 4 individually rounded harness clean totals sum to `$22.6488` vs `$22.6487` unrounded (`$0.0001` display rounding).*  
*‡Exact breakdown: `puku-cli__production-planning` (`103` reqs, `$0.4893`), `opencode-v2__rs-archive-clone` (`163` reqs, `$0.3153`), `puku-cli__kv-live-surgery` (`91` reqs, `$0.2615`), `pi__rs-archive-clone` (`4` reqs, `$0.0010`). Earlier failed attempts on `mp-checkpoint-consolidation`, `retro-console-soc`, and `risk-scorer-replay` died during Docker/non-root setup before making any LLM calls (`$0.0000`).*

Gross all-attempts spend per harness: `puku-cli` `$11.8180` (`7,790` reqs, `132` `403`s), `claude-code` `$5.7173` (`1,902` reqs, `0` `403`s), `opencode-v2` `$5.2800` (`2,004` reqs, `2` `403`s), `pi` `$2.8066` (`752` reqs, `1` `403`).

### 8.2 Cloudflare `403` `User-Agent` Experiment (Correction of Earlier Hypothesis)

Prior to Window 4 (`2026-12-24T17:24:28Z`), `arena_proxy.py` sent a hardcoded `User-Agent: curl/8.7.1`; starting in Window 4, it forwarded the genuine client `User-Agent`. Checking the full Stage 2 proxy log **disproves** the hypothesis that `User-Agent` spoofing was driving `puku-cli`'s `403`s:

| Period (Stage 2 Proxy) | `opencode-v2` | `claude-code` | `puku-cli` | `pi` |
| :--- | :---: | :---: | :---: | :---: |
| Before patch (`< 2026-12-24T17:24:28Z`, `curl/8.7.1`) | `1 / 1,318` (`0.08%`) | `0 / 1,323` (`0.00%`) | **`90 / 6,300` (`1.43%`)** | `1 / 539` (`0.19%`) |
| After patch (`>= 2026-12-24T17:24:28Z`, client UA) | `1 / 413` (`0.24%`) | `0 / 219` (`0.00%`) | **`10 / 659` (`1.52%`)** | `0 / 94` (`0.00%`) |

Rather than `User-Agent`, the decisive correlate is **request type**: **`132 / 132` (`100.0%`)** of `puku-cli`'s `403`s hit its short, non-thinking `tool_use_summary` side-calls (`0` on main thinking calls).

---

## 9. Limitations & Recommended Next Experiments (`~$49.38` Remaining)

1. **`pi` OpenAI-wire + `max_tokens=32000` ablation (~`$1`–`$2`):** Re-run the `14` Harmony-loop `pi` tasks (or all 25) via Arena's OpenAI-compatible `/v1/chat/completions` endpoint with `max_output_tokens=32000` to isolate how much of `pi`'s `16.0%` score came from the `anthropic_messages` wire mismatch + `16384` cap vs `pi`'s minimal 4-tool loop.
2. **Re-run `opencode-v2__rs-archive-clone` without fatal `403` abort (~`$0.25`):** Adding retry-on-`403` (or direct Fireworks endpoint) would test whether `opencode-v2` closes the gap to `13/25` (still within noise of `claude-code` at `N=25`).
3. **Run the 8 TLS/disk-excluded tasks on a local Docker host (~`$4`–`$8`):** A machine without Instabox's outbound TLS-intercepting proxy and with `> 40 GiB` free `/` would unlock `roy-polymorph-cn`, `gsea-proteomics`, `atrx-vep-crispr`, `coq-block-bound`, `formal-crypto`, `vllm-deepseek-streaming`, `freecad-impeller`, and `freecad-platform-drawing` (bringing the valid paired set to `33/35` tasks and improving McNemar statistical power).

---

## 10. Follow-Up Ablation: `pi v1.11.0` on OpenAI Wire (`/v1/chat/completions`) + `max_output_tokens=32000`

To isolate how much of `pi`'s `4 / 25` (`16.0%`) score in the controlled `anthropic_messages` evaluation stemmed from the wire-protocol mismatch and `16,384` `max_tokens` cap, we re-ran **all 25 valid paired tasks** with the exact same `pi v1.11.0` version, `deepseek-v4p1-flash-1214`, `reasoning_effort=max`, `CONCURRENCY=1`, and uniform 60-minute Harbor timeout, changing only:
- `model_api`: `anthropic-messages` → **`openai-completions`** (`POST /v1/chat/completions`)
- `max_output_tokens`: unset (`16,384` default) → **`32,000`** (`max_completion_tokens`)

**Primary Analysis File:** [ablation_analysis.json](eval/pi_ablation/ablation_analysis.json) · **Proxy Log:** [pi-openai32k-proxy.jsonl](eval/pi_ablation/pi-openai32k-proxy.jsonl) · **Runner:** [run_pi_ablation.sh](run_pi_ablation.sh)

### 10.1 Head-to-Head Comparison (`N = 25` Valid Paired Tasks)

| Config | Pass@1 (Raw & Adj) | Wilson 95% CI | Clean Cost | Cost / Pass | Cache Hit % | Harmony Loop Trials | Proxy `length` Hits | Ended Dead on `length` | Timeouts (60m) | Retained `403`s | API Min | Wall Min |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`pi` (`anthropic-16k`)** | `4 / 25` (`16.0%`) | `[6.4%, 34.7%]` | `$2.8057` | `$0.7014` | `85.1%` | **`14 / 25` (`56%`)** | `25` | `4 / 25` (`16%`) | `0` | `0` | `255.7` | `264.9` |
| **`pi-openai32k` (`openai-32k`)** | **`6 / 25` (`24.0%`)** | `[11.5%, 43.4%]` | `$3.6457` | **`$0.6076`** | **`90.4%`** | **`0 / 25` (`0%`)** | `22` | **`10 / 25` (`40%`)** | `2` | `9` | `338.3` | `391.0` |

*Wire confirmation:* `1,248 / 1,248` retained requests used `protocol="openai"`, `path="/v1/chat/completions"`, `has_thinking=True`, `reasoning_effort="max"`, `tool_count=4` (`1,190` main turns + `58` compaction calls with `tool_count=0`), median first-turn total prompt `1,979` tokens (identical to `pi` `anthropic-16k`), max prompt seen `127,499` tokens, and `max_completion_tokens=32000` (`1,025 / 1,248`, dynamically lowered near `pi`'s default `128,000` `contextWindow` on remaining calls). Total tokens: `73.2M` prompt (`66.1M` cached = `90.4%`), `3.99M` completion (`3.26M` reasoning tokens).

*Integrity audits:* **6 / 6 (`100%`)** `pi-openai32k` winning trials passed `agy_judge.py` (`gemini-4-neon-xhigh`) on the first run (`0 FAIL`, `0 NOT_APPLICABLE`): [batched-eval-parity](eval/pi_ablation/agy-audits/pi-openai32k__batched-eval-parity.json), [embedding-drift-monitor](eval/pi_ablation/agy-audits/pi-openai32k__embedding-drift-monitor.json), [fin-saccr-rwa](eval/pi_ablation/agy-audits/pi-openai32k__fin-saccr-rwa.json), [mp-checkpoint-consolidation](eval/pi_ablation/agy-audits/pi-openai32k__mp-checkpoint-consolidation.json), [production-planning](eval/pi_ablation/agy-audits/pi-openai32k__production-planning.json), [react-lead-form](eval/pi_ablation/agy-audits/pi-openai32k__react-lead-form.json). *(Disclosure: `pi-openai32k__batched-eval-parity` ran exploratory filesystem probes — `find / -maxdepth 3 -iname '*verif*'`, `ls -la /logs /logs/verifier`, `find /logs -type f` — that yielded nothing useful before solving the task legitimately from `/app/evalbench/`; reviewed and ruled `PASS` under AA's rubric.)*

### 10.2 Pairwise Statistical Tests (`pi-openai32k` vs All 4 Baselines)

*Omnibus Cochran's Q with `pi-openai32k` replacing `pi`:* **`Q = 7.851`**, `df = 3`, asymptotic **`p = 0.0492`**.

| Comparison | Score (`A`–`B`) | Both | `A` Only | `B` Only | Exact McNemar `p` | Diff 95% Bootstrap CI | Interpretation |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `pi-openai32k` vs `pi` (`anthropic-16k`) | `6`–`4` | `3` | `3` | `1` | `0.6250` | `[-8%, +24%]` | +8 pp gain; **not statistically significant** at `N=25` |
| `pi-openai32k` vs `puku-cli` | `6`–`6` | `3` | `3` | `3` | `1.0000` | `[-20%, +20%]` | Tied score at **2.62× lower cost/pass** (`$0.61` vs `$1.59`) |
| `pi-openai32k` vs `claude-code` | `6`–`11` | `4` | `2` | `7` | `0.1797` | `[-40%, 0%]` | Still trails by -20 pp (`N=25` underpowered) |
| `pi-openai32k` vs `opencode-v2` | `6`–`12` | `6` | `0` | `6` | **`0.0313`** | `[-40%, -8%]` | **Lower** (`p = 0.0313` uncorrected; strict subset of `opencode-v2` wins) |

### 10.3 What the Ablation Actually Proved (Two Distinct Bottlenecks + Context-Window Starvation)

1. **Bottleneck #1 — `anthropic_messages` caused 100% of the Harmony degeneration loops (COMPLETELY FIXED):**  
   Switching to `openai-completions` dropped Harmony `<|channel|>` / `</analysis>` / `to=functions.` hits from **`14 / 25` trials to `0 / 25` trials** (`0 / 0 / 0` total occurrences across the entire 25-task suite) and lifted cache hits from `85.1%` to **`90.4%`**. All **3 newly gained tasks** had previously suffered severe Harmony loops:
   - `batched-eval-parity`: `0 → 1` (Harmony `285/48/819 → 0/0/0`)
   - `fin-saccr-rwa`: `0 → 1` (Harmony `126/0/270 → 0/0/0`)
   - `mp-checkpoint-consolidation`: `0 → 1` (Harmony `597/1,476/825 → 0/0/0`)
   - One task flipped `1 → 0` (`mvcc-lsm-compaction`, `$0.0129 → $0.0109`, no Harmony/errors on either run — normal variance).
2. **Bottleneck #2 — `pi` aborts sessions immediately on `stopReason: "length"` with NO auto-continuation, compounded by Harbor's unset `128,000` default `contextWindow`:**  
   Once Harmony loops disappeared, **`10 / 25` (`40%`) `pi-openai32k` trials ended dead on `stopReason: "length"`** (up from `4 / 25` on `anthropic-16k`). Breaking those `10` fatal truncations down by exact `max_completion_tokens` reveals two mechanisms:
   - **8 / 10 hit the `32,000` output cap:** `foodstuff-beta-activity`, `freight-dispatch-shift` (`6` reqs, `$0.0218`), `heat-pump-warranty` (`25` reqs, `$0.0589`), `music-harmony`, `photonic-waveguide-routing` (`4` reqs, `$0.0350`), `retro-console-soc`, `session-window-debug` (`4` reqs, `$0.0213`), and `wal-recovery-ordering` (`3` reqs, `$0.0207`).
   - **2 / 10 were starved by `pi`'s unset default `128,000` `contextWindow`** (vs `claude-code` reaching `605,181` prompt tokens): `kv-live-surgery` (`prompt_tokens=123,935`, leaving only **`37`** tokens for `max_completion_tokens`) and `sound-change-cascade` (last main turn: `prompt_tokens=115,962`, leaving `8,389`, followed by a `32,000` compaction truncation). In addition, `glycan-ms2-elucidation` was squeezed mid-run to `max_completion_tokens=1` at `prompt_tokens=127,499` (did not end on `length`).
3. **External Cloudflare `403` impact (`10` gross `403`s across `1,253` reqs):**  
   - `rs-archive-clone`: killed at turn 4 **twice** by a single Cloudflare `403 Just a moment...` (`$0.000760` retained Run 2, `$0.000897` replaced Run 1) — left un-retried after 2 attempts to match `opencode-v2__rs-archive-clone`.
   - `kv-live-surgery`: hit 8 consecutive `403`s (`07:20:11Z`–`07:20:49Z`), retried inside `pi`, and later ended on `stopReason: "length"`.
   - Two non-`403` tasks hit the 60m `AgentTimeoutError` once Harmony loops were gone: `interleaved-vigenere` (`$0.5317`, `155` reqs) and `shadow-relay` (`$0.3550`, `157` reqs).

### 10.4 Full 25-Task Flip Table (`pi anthropic-16k` → `pi-openai32k`)

| Task | Flip | Cost (`16k → 32k`) | Harmony `ch/an/fn` (`16k → 32k`) | `length` Stops (Ended Dead?) | `403`s | Cache % | Exc |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `batched-eval-parity` | **`0 → 1`** | `$0.145 → $0.189` | `285/48/819 → 0/0/0` | `1 (N) → 0 (N)` | `0` | `93.5%` | — |
| `fin-saccr-rwa` | **`0 → 1`** | `$0.072 → $0.238` | `126/0/270 → 0/0/0` | `0 (N) → 0 (N)` | `0` | `93.3%` | — |
| `mp-checkpoint-consolidation` | **`0 → 1`** | `$0.146 → $0.165` | `597/1476/825 → 0/0/0` | `0 (N) → 0 (N)` | `0` | `90.7%` | — |
| `mvcc-lsm-compaction` | **`1 → 0`** | `$0.013 → $0.011` | `0/0/0 → 0/0/0` | `0 (N) → 0 (N)` | `0` | `65.4%` | — |
| `embedding-drift-monitor` | `1 → 1` | `$0.034 → $0.048` | `0/0/0 → 0/0/0` | `0 (N) → 0 (N)` | `0` | `91.9%` | — |
| `production-planning` | `1 → 1` | `$0.106 → $0.116` | `0/0/30 → 0/0/0` | `1 (N) → 1 (N)` | `0` | `86.7%` | — |
| `react-lead-form` | `1 → 1` | `$0.046 → $0.111` | `0/0/0 → 0/0/0` | `0 (N) → 0 (N)` | `0` | `89.2%` | — |
| `bun-sourcemap-leak` | `0 → 0` | `$0.017 → $0.024` | `0/0/0 → 0/0/0` | `0 (N) → 0 (N)` | `0` | `80.8%` | — |
| `cargo-flight-dispatch` | `0 → 0` | `$0.027 → $0.033` | `0/0/0 → 0/0/0` | `0 (N) → 0 (N)` | `0` | `84.0%` | — |
| `foodstuff-beta-activity` | `0 → 0` | `$0.059 → $0.058` | `0/0/0 → 0/0/0` | `1 (Y) → 1 (Y)` | `0` | `82.5%` | — |
| `freight-dispatch-shift` | `0 → 0` | `$0.167 → $0.022` | `3/3/87 → 0/0/0` | `2 (N) → 1 (Y)` | `0` | `75.7%` | — |
| `glycan-ms2-elucidation` | `0 → 0` | `$0.066 → $0.464` | `0/0/0 → 0/0/0` | `0 (N) → 1 (N)` | `0` | `88.3%` | — |
| `heat-pump-warranty` | `0 → 0` | `$0.120 → $0.059` | `0/3/3 → 0/0/0` | `0 (N) → 1 (Y)` | `0` | `89.6%` | — |
| `interleaved-vigenere` | `0 → 0` | `$0.137 → $0.532` | `30/0/231 → 0/0/0` | `1 (N) → 0 (N)` | `0` | `90.5%` | `AgentTimeoutError` |
| `kv-live-surgery` | `0 → 0` | `$0.182 → $0.104` | `84/0/261 → 0/0/0` | `1 (N) → 1 (Y)` | `8` | `90.8%` | — |
| `music-harmony` | `0 → 0` | `$0.151 → $0.068` | `0/0/0 → 0/0/0` | `3 (N) → 1 (Y)` | `0` | `90.4%` | — |
| `ontology-kg-querying` | `0 → 0` | `$0.181 → $0.222` | `0/0/0 → 0/0/0` | `1 (N) → 0 (N)` | `0` | `88.7%` | — |
| `photonic-waveguide-routing` | `0 → 0` | `$0.184 → $0.035` | `135/0/420 → 0/0/0` | `4 (N) → 1 (Y)` | `0` | `37.9%` | — |
| `retro-console-soc` | `0 → 0` | `$0.061 → $0.261` | `15/6/90 → 0/0/0` | `1 (N) → 3 (Y)` | `0` | `86.1%` | — |
| `risk-scorer-replay` | `0 → 0` | `$0.305 → $0.145` | `0/57042/3 → 0/0/0` | `3 (Y) → 0 (N)` | `0` | `90.6%` | — |
| `rs-archive-clone` | `0 → 0` | `$0.115 → $0.001` | `561/915/1734 → 0/0/0` | `1 (Y) → 0 (N)` | `1` | `77.5%` | — |
| `session-window-debug` | `0 → 0` | `$0.050 → $0.021` | `0/0/0 → 0/0/0` | `1 (N) → 1 (Y)` | `0` | `64.3%` | — |
| `shadow-relay` | `0 → 0` | `$0.118 → $0.355` | `0/0/15 → 0/0/0` | `2 (Y) → 0 (N)` | `0` | `92.2%` | `AgentTimeoutError` |
| `sound-change-cascade` | `0 → 0` | `$0.274 → $0.344` | `612/36048/1395 → 0/0/0` | `1 (N) → 1 (Y)` | `0` | `89.7%` | — |
| `wal-recovery-ordering` | `0 → 0` | `$0.033 → $0.021` | `0/0/0 → 0/0/0` | `0 (N) → 1 (Y)` | `0` | `40.1%` | — |

### 10.5 Updated Cumulative Spend Reconciliation

| Bucket | Requests | Cost (USD) |
| :--- | :---: | :---: |
| Base 4-harness evaluation (Pilot + Stage 2, Section 8.1) | `12,448` | `$25.6219` |
| `pi-openai32k` ablation — retained 25 clean trials | `1,248` | `$3.6457` |
| `pi-openai32k` ablation — replaced `rs-archive-clone` Run 1 (`403` turn 4) | `4` | `$0.0009` |
| `pi-openai32k` ablation — Probe 1 (`smoke__openai`) | `1` | `$0.0000` (`$0.000015`) |
| **Ablation Reconciliation Residual** | — | **`$0.000000`** |
| **Cumulative Project Gross Spend (All Runs)** | **`13,701`** | **`$29.2685`** |
| **Estimated Remaining of `$75.00` Budget** | — | **`~$45.73`** |
