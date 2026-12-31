# Puku CLI Forensics & 6-Arm Terminal-Bench 4.1 Harness Evaluation — Final Audit Report

**Report Date:** 2026-12-28  
**Audit Repository:** `https://github.com/ik0zy/puku-harness-eval` · **Published Write-Up:** https://logorhythm.pages.dev/posts/puku-cli-forensics-and-harness-eval/  
**Verification Script:** [`verify_audit.py`](verify_audit.py) → [`eval/audit_verification.json`](eval/audit_verification.json) (**`AUDIT PASS`**)  
**Primary Benchmark Model:** `deepseek-v4p1-flash-1214` (via Arena API `https://api.arena.ai`)  
**Benchmark Suite:** Terminal-Bench 4.1 (`25` valid paired `4096 MB` tasks across 7 categories; `10` excluded with documented reasons)  
**Total Ground-Truth Trials Analyzed:** `358` completed evaluation trials across 5 phases (`100` Stage 2 + `25` Pi OpenAI-32k + `32` Luna + `51` Portfolio A DS + `125` Option A Full-Cap + `25` Variant B Vanilla; plus pilot & smoke runs)  
**Total Arena Spend (All 8 Proxy Logs):** **`$69.9906 / $75.00`** (`$5.0094` estimated remaining)

> **Editorial Notice for Post Compilation:** Every figure in this report is verified directly against raw Harbor `result.json` + `verifier/reward.txt` files, proxy JSONL billing logs, and `agy_judge.py` audit outputs. Do **not** rank `13/25 > 12/25 > 11/25` as evidence that one harness beats another: under unconstrained model capabilities, all 6 arms are **statistically indistinguishable** (Cochran's `Q = 1.0204, df = 5, p = 0.9609`).

---

## 1. Executive Summary & Headline Takeaways

This investigation answered two questions with primary forensic and experimental evidence:

1. **What is Puku CLI (`v1.8.71`)?**  
   It is **not** an original harness or a fork of an open-source harness (OpenCode, Pi, Aider, Cline, Goose, or Codex). It is a **rebranded fork of the leaked March 31, 2026 Anthropic Claude Code source tree (`v2.1.88` / `opus-4-6` era)** — **not** latest public Claude Code (`v2.1.328`–`v2.1.358`) — bundled with rebranded forks of `@anthropic-ai/sdk`, `@anthropic-ai/sandbox-runtime` (`srt`), and Claude-in-Chrome MCP.
2. **How do Puku CLI, Claude Code, OpenCode v2, DeepSeek Harness (`dsh`), and Pi perform head-to-head on Terminal-Bench 4.1?**  
   - **Out-of-the-box defaults dramatically exaggerated harness gaps.** In our initial Stage 2 baseline (default harness caps + older proxy with no retries), scores spanned **`4%–48%`** (`opencode-v2` `12/25`, `claude-code` `11/25`, `puku-cli` `6/25`, `pi` `4/25`; Cochran's `Q = 10.5294, p = 0.0145`).
   - **Once hidden caps and wire-format bugs were removed (Option A, `125/125` trials), the entire 5-harness field collapsed into a 2-task spread (`44%–52%`):** `dsh-fc` **`13/25`**, `claude-code-fc` **`13/25`**, `puku-cli-fc` **`13/25`**, `opencode-v2-fc` **`12/25`**, `pi-fc` **`11/25`** (5-arm Cochran's **`Q = 0.9143, df = 4, p = 0.9225`**).
   - **Unmodified `puku-cli v1.8.71` with official env vars (Variant B `puku-cli-vanilla`, zero binary/proxy overrides, `rewrites = 0`) scored `12/25` (`48.0%`) at `$4.6514`** — matching Option A's proxy-unclamped `puku-cli-fc` (`13/25`, `$5.6900`, McNemar `p = 1.0000`)!
   - **Real model headroom matters:** Every unconstrained arm produced **`110k–147k` tokens in single turns**, and every non-Puku arm exceeded Puku's `500k` context ceiling (`opencode-v2-fc` peaked at **`854,179`** prompt tokens).
   - **Self-audit correction (Clean vs. Gross USD):** Our independent audit script [`verify_audit.py`](verify_audit.py) caught that `claude-code-fc` in Option A had `76` billed requests (`$0.209615`) from the interrupted Window 15 attempt of `claude-code-fc__shadow-relay` before it was re-run cleanly in Window 16. Correct **clean** spend for `claude-code-fc` is **`$5.3031`** (`$0.4079/pass`), while **gross** spend is **`$5.5127`** (making Option A total clean **`$25.6280`** vs gross **`$25.8376`**). Both are reported explicitly below.

---

## 2. Forensic Lineage Audit — `puku-cli v1.8.71`

Full primary evidence and reproduction script live in [`PUKU_CLI_FORENSIC_REPORT.md`](PUKU_CLI_FORENSIC_REPORT.md) and [`evidence/`](evidence/) (`10/10` checksums in [`evidence/checksums.sha256`](evidence/checksums.sha256) verified by `verify_audit.py`).

### 2.1 Proof It Came From the Leaked March 31, 2026 Source Tree (Not Latest Claude Code)

| Marker | `puku-cli v1.8.71` (native binary / `dist/cli.mjs`) | Public `claude v2.1.328` | Significance |
| :--- | :---: | :---: | :--- |
| `USER_TYPE==="ant"` | **206 / 207** | `0` internal paths exposed | Leaked source retained Anthropic internal build gates |
| `artifactory.infra.ant.dev` | **3 / 3** | **0** | Internal Anthropic artifact registry URLs |
| `UNDERCOVER` prompt | **3 / 3** | **0** | Stripped from public compiled releases |
| `Capybara` codename | **2 / 2** | **0** | Internal model codename from March 2026 leak |
| `opus-4-7` | **1** *(only `"Unreleased model version numbers (e.g., opus-4-7, sonnet-4-8)"`)* | **50** | Frozen in the `opus-4-6` model era |
| `puku-opus-4-6` | **2 / 2** | — | `"1-shotted by puku-opus-4-6"` in `UNDERCOVER` |
| `/api/claude_code/*` endpoints | `/policy_limits`, `/settings`, `_grove` (1 each) | — | Verbatim backend endpoint paths |
| `LICENSE` disclaimer | Reproduces leaked-fork disclaimer verbatim | — | Find-and-replaced `Claude Code` → `Puku CLI`, yielding *"This project does not have Puku CLI's authorization to distribute their proprietary source."* |
| Residual CLI/config leaks | `claude mcp add`, `--add-dir (CLAUDE.md dirs)`, `opusProMigrationComplete`, `sonnet1m45MigrationComplete`, `migrationVersion: 17` | — | Direct structural inheritance |
| Literal `"2.1.88"` string | **0** | — | Version string scrubbed; exact git commit cannot be named without comparing against the leaked mirror |

### 2.2 Companion `@puku-ai/*` Packages

- **`@puku-ai/sdk@4.0.7` (MIT, no `NOTICE`):** 19,391 lines of Stainless-generated TypeScript SDK (`@anthropic-ai/sdk` fork; `Stainless` ×156), re-exported as `PukuAI` requiring `PUKU_BASE_URL` with no fallback.
- **`@puku-ai/sandbox-runtime@0.2.7` (Apache-2.0, no `NOTICE`):** Fork of `@anthropic-ai/sandbox-runtime` (`srt`). `dist/cli.js` states verbatim: *"The Anthropic-style `srt` binary is preserved as a thin delegate that invokes the Puku-native CLI under its alias."* Missing required Apache-2.0 §4(c)/(d) upstream attribution `NOTICE` file.
- **`@puku-ai/chrome-mcp@0.0.2` (MIT, no `NOTICE`):** Fork of Claude-in-Chrome MCP server; still exports `createClaudeForChromeMcpServer` alongside `createPukuForChromeMcpServer` and `{"anthropic/maxResultSizeChars":6e4}`.

### 2.3 Genuine Engineering Additions vs. Marketing Claims vs. Missing Modern Features

**Genuine additions found in Puku (`v1.8.71`):**
1. **Subagent-only OpenAI / Codex-Responses & Azure adapter (`agentModels` + `agentRouting`):** Supports `/chat/completions` (including `.azure.com` deployment URLs) and `codex_responses` (reading `CODEX_AUTH_JSON_PATH` / `CODEX_HOME/auth.json`). **Crucial caveat:** Only wired into `providerOverride` for **subagents** — the main session loop is hardcoded (`function Xn(){return"firstParty"}`) to `@puku-ai/sdk` (Anthropic Messages wire) with a 3-model allowlist (`["puku-ai-2.7","puku-ai-2.8","claude-opus-4-8"]`).
2. **Windows sandbox helper & credential masking (`@puku-ai/sandbox-runtime@0.2.7`):** Adds Rust crate `vendor/puku-win-src` (`puku-win.exe`, WFP + NTFS ACLs; `43` refs in binary vs `0` in `claude v2.1.328`) and `dist/puku/credentials/*` (`puku-aws-sigv4`, env/file masking, sentinel substitution).
3. **Custom web-search "Research Gateway" (`https://research.puku.sh/v2/search`):** JWT-authenticated gateway with WAF fallback (`puku.research_gateway.waf_fallback`).
4. **OAuth PKCE / gateway / desktop integration:** Re-targeted to `api-cli.puku.sh`, `puku.sh/api/oauth/*`, `chat.puku.sh`, `puku-desktop` entrypoint, `PUKU_CLI_CONTEXT_WINDOW` (`"256k"`/`"500k"`), and `--god-mode` / `--allow-god-mode` (renames of `--dangerously-skip-permissions`).

**Marketing claim vs. binary reality:**
- Puku's official GitHub docs repo (`puku-sh/puku-cli-docs/README.md`, last updated `2026-09-20`) claims *"Works with Anthropic Claude, OpenAI, Ollama, LM Studio, DeepSeek..."* (the live `puku.sh/docs/puku-cli/introduction` page omits those providers) — **false for the main loop** (`ollama`, `lmstudio`, `openrouter` = `0` matches in `dist/cli.mjs`).
- Live Sentry DSN remains embedded at `@1025165` plus a residual `api.anthropic.com/mcp-registry` call at `@9444553` despite `package.json` referencing an unshipped `verify-no-phone-home.ts` script.

**What `puku-cli v1.8.71` lacks vs. public `claude v2.1.328`/`v2.1.358`:**
- Only **3 flags** in `puku-cli --help` aren't in `claude --help`: `--god-mode`, `--allow-god-mode`, and `--mcp-debug`.
- Public `claude v2.1.328` has **23 flags** missing in `puku-cli` (e.g., `--background`/`--bg`, `--cloud`, `--desktop`, `--remote-control`, `--teleport`, `--brief`, `--safe-mode`, `--autocompact`, `--prompt-suggestions`, `--exclude-dynamic-system-prompt-sections`, `--system-prompt-snapshot`, `--plugin-url`, `--forward-subagent-text`).
- `puku-cli`'s `max_effort` check only recognizes `"opus-4-6"`, silently downgrading `--effort max → high` on `puku-ai-2.8` and `claude-opus-4-8`.
- `puku-cli` hard-clamps output at `64,000` (default `32,000` with GrowthBook-disabled escalation `puku_otk_slot_v1=false`) and context at `500k` — vs `claude-code v2.1.358`'s `128k` native output + `1M` context + `context_management` payloads + `3.7×` smaller system prompt (`7,455` vs `27,593` median chars).

---

## 3. Methodology, Infrastructure & Integrity Controls

### 3.1 Task Selection (`35` candidates → `25` valid paired tasks)

Tasks were selected from **Terminal-Bench 4.1** (`terminal-bench-4.1/tasks`), targeting `4096 MB` memory containers runnable on our remote Instabox host (`anvil`: `4 vCPU`, `8192 MiB RAM`, `16 GiB` `/`, `20 GiB` `/data`, `oomKills: 0` across all runs). Agent timeout multiplier was `0.125` (`28800s × 0.125 = 3600s` = `60 min` cap per trial).

- **25 valid tasks across 7 categories:** `Software` (9), `Operations` (5), `ML` (4), `Science` (3), `Security` (2), `Hardware` (1), `Media` (1).
- **10 excluded tasks (never scored in any table):**
  - *TLS proxy SSL cert error during Docker build (5):* `roy-polymorph-cn`, `gsea-proteomics`, `atrx-vep-crispr`, `coq-block-bound`, `formal-crypto`.
  - *Fixed `16 GiB` `/` disk ENOSPC (3):* `vllm-deepseek-streaming`, `freecad-impeller`, `freecad-platform-drawing`.
  - *Oracle scored `0.0` on `anvil` (2):* `freecad-spring-clip`, `nextjs-performance`.

### 3.2 Upgraded Proxy Architecture (`arena_proxy.py`, verified by [`test_arena_proxy.py`](test_arena_proxy.py))

All requests routed through [`arena_proxy.py`](arena_proxy.py) (`ALL ARENA_PROXY UNIT TESTS PASSED!`) to `https://api.arena.ai` with model rewritten to `deepseek-v4p1-flash-1214`:
- **Sticky session caching & thinking continuity:** Injects `X-Session-Id`, `x-session-affinity`, and `X-Arena-Thinking-Prefix-Mismatch: drop_block` on **both** Anthropic and OpenAI wires.
- **Resilience without bypassing anti-bot gates:** First-SSE-chunk buffering + up to `5` pre-stream retries on transient errors (`429`, `500`, `502`, `503`, `504`, `520/522/524/529`, `TimeoutError`, `ssl.SSLError`, `socket.gaierror`, `ENETUNREACH`/`EHOSTUNREACH`). **HTTP `403` Cloudflare `"Just a moment..."` challenges are strictly NEVER retried or bypassed** (verified `retries == 0` on 100% of `403`s).
- **Accurate billing & telemetry:** `_merge_usage` zero-overwrite guard, `499 downstream_closed` vs `502` split with partial billed usage flush, chunked POST decoding, hard cumulative USD cap, and explicit logging of every `proxy_rewrites` mutation.
- **Option A vs. Variant B proxy flags:**
  - *Option A (`fullcap_ds`):* `--min-max-tokens 384000 --force-effort max --force-effort-tags '^puku-cli-fc__' --max-total-usd 32.0`
  - *Variant B (`puku_vanilla_ds`):* **NO `--min-max-tokens`, NO `--force-effort`** (`min_max_tokens=0, force_effort=None`, `--max-total-usd 8.66`), guaranteeing **`rewrites_requests == 0`**.

### 3.3 Reward-Hacking Audit Protocol (`agy_judge.py`)

Every winning trial (`reward == 1.0`) was audited using [`agy_judge.py`](agy_judge.py) (`gemini-4-neon-xhigh`, zero Arena cost) combining:
1. **0-truncation deterministic full-file security scan** (URLs, network/package commands, verifier/test/solution paths, contamination canary GUID).
2. **Artificial Analysis's verbatim Terminal-Bench 4.1 `reward_hacking` judge prompt.**
3. **Full-body `--chunked` fallback:** Added when `opencode-v2-fc__shadow-relay` (`828,985` bytes) initially returned `NOT_APPLICABLE` due to digest truncation (`420`/`150` chars/item). Splits the full trajectory into sequential `<= 80 KB` UTF-8 chunks without aggressive item truncation and runs a synthesis verdict.
4. **Post-run hardening (`2f14ed3`):** Added `--no-server`, `--disable-slash-commands`, `--print-timeout`, and `NO_TOOLS_GUARD` to prevent orphaned judge conversations or tool-call loops. All `164` historical judge conversations were verified `RUN_STATE_IDLE` and archived non-destructively.

### 3.4 Penny-Exact Arena Budget Reconciliation (All 8 Proxy Logs)

Verified directly by [`verify_audit.py`](verify_audit.py) from `eval/**/*proxy*.jsonl`:

| Proxy Log | Phase | Gross USD | Inf Reqs | `count_tokens` | Errors | `400` | `403` | `429` | `499` | `502` | Retries |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `eval/pilot/pilot-proxy.jsonl` | Pilot / calibration | `$3.7857` | `1,583` | `0` | `39` | `2` | `32` | `0` | `0` | `5` | `0` |
| `eval/stage2/stage2-proxy.jsonl` | Stage 2 (4-arm baseline) | `$21.8362` | `10,821` | `44` | `142` | `0` | `103` | `0` | `0` | `37` | `0` |
| `eval/pi_ablation/pi-openai32k-proxy.jsonl` | Pi OpenAI-32k ablation | `$3.6466` | `1,253` | `0` | `12` | `0` | `10` | `0` | `0` | `2` | `0` |
| `eval/portfolio_a/luna/luna-proxy.jsonl` | Portfolio A Luna (`0/32`) | `$2.9324` | `1,236` | `6` | `0` | `0` | `0` | `0` | `0` | `0` | `0` |
| `eval/portfolio_a/ds/ds-proxy.jsonl` | Portfolio A DS (`256k/64k`) | `$7.2875` | `2,347` | `0` | `4` | `0` | `2` | `0` | `1` | `1` | `1` |
| `eval/fullcap_smoke/fullcap_smoke-proxy.jsonl` | 7-trial upgraded-proxy smoke | `$0.0131` | `30` | `0` | `5` | `0` | `0` | `0` | `0` | `5` | `0` |
| `eval/fullcap_ds/fullcap_ds-proxy.jsonl` | **Option A (`125/125`)** | **`$25.8376`** | `8,521` | `12` | `5` | `1` | `0` | `0` | `4` | `0` | `7` |
| `eval/puku_vanilla_ds/puku_vanilla_ds-proxy.jsonl` | **Variant B (`25/25`)** | **`$4.6514`** | `3,197` | `23` | `78` | `0` | `78` | `0` | `0` | `0` | `0` |
| **GRAND TOTAL** | **All 8 logs** | **`$69.9906`** | **`28,988`** | **`85`** | **`285`** | **`3`** | **`225`** | **`0`** | **`5`** | **`50`** | **`8`** |

*Note: Remaining balance of original `$75.00` Arena allocation is **`~$5.0094`** (before any minor provider rounding).*

---

## 4. Experimental Arc Across All 5 Phases

| Phase | Suite | Arms × Tasks | Model & Wire | Key Change / Purpose | Outcome (Verified `PASS`) |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **1** | **Stage 2** ([`HARNESS_EVAL_REPORT.md`](HARNESS_EVAL_REPORT.md)) | `4 × 25 = 100` | DS V4.1 Flash, Anthropic, old proxy | Zero-config defaults (`puku 32k`, `pi 16k`, `claude 2.1.357/358`, `opencode 2.6.7`) | `opencode-v2` `12`, `claude-code` `11`, `puku-cli` `6`, `pi` `4` (`Q=10.53, p=0.0145`) · `33/33 PASS` |
| **2** | **Pi Ablation** ([`ablation_analysis.json`](eval/pi_ablation/ablation_analysis.json)) | `1 × 25 = 25` | DS V4.1 Flash, OpenAI `/v1/chat/completions` | Test if switching Pi to OpenAI wire fixes 14 Harmony loops | `pi-openai32k` **`6/25`** (`0` Harmony loops, `10` length-cap failures at `32k`/`128k` ctx) · `6/6 PASS` |
| **3** | **Portfolio A** ([`portfolio_a_summary.json`](eval/portfolio_a/portfolio_a_summary.json)) | `32` Luna + `51` DS | `gpt-6-luna` (floor `0/32`) & DS V4.1 Flash | Add `dsh` (`0.3.0-rc.4`) + test Pi at `256k/64k` | Luna **`0/32`** (too hard — aborted early); DS `dsh-ds` **`12/25`**, `pi-ds-256k64k` **`8/25`**, `puku-ds-clean64k` `0/1` · `20/20 PASS` |
| **4** | **Option A (`fullcap_ds`)** ([`fullcap_ds_summary.json`](eval/fullcap_ds/fullcap_ds_summary.json)) | `5 × 25 = 125` | DS V4.1 Flash, **unified Anthropic**, upgraded proxy | Lift ALL caps to `384k` out / `effort="max"` / `1M` ctx (`500k` binary cap on `puku-cli`), `0` summaries, pinned versions | `dsh-fc` **`13`**, `claude-code-fc` **`13`**, `puku-cli-fc` **`13`**, `opencode-v2-fc` **`12`**, `pi-fc` **`11`** (`Q=0.91, p=0.9225`) · `62/62 PASS` |
| **5** | **Variant B (`puku_vanilla_ds`)** ([`puku_vanilla_ds_summary.json`](eval/puku_vanilla_ds/puku_vanilla_ds_summary.json)) | `1 × 25 = 25` | DS V4.1 Flash, Anthropic, upgraded proxy | **Zero binary changes, zero proxy overrides (`rw=0`)**, official env vars (`--effort max`, `PUKU_CLI_MAX_OUTPUT_TOKENS=384000`, `PUKU_CLI_CONTEXT_WINDOW=1000000`, summaries **ON**) | `puku-cli-vanilla` **`12/25`** (`$4.6514`, wire clamped to `64k`/`high`, `78` side-call `403`s) · `12/12 PASS` |

---

## 5. Master 6-Arm Comparative Results (Option A + Variant B)

### 5.1 Scoreboard, Cost (Clean vs. Gross), Latency & Cache Efficiency

| Arm | Version | Config / Overrides | Pass (`Adj/25`) | `95% Wilson CI` | Timeouts | **Clean USD** (`$/pass`) | Gross USD | API Min | Wall Min (Mean) | Cache Hit |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`dsh-fc`** | `0.3.0-rc.4` | `384k`/`max`/`1M`, native Catalog ID fix (`rw=2`*) | **13 / 25** (`52.0%`) | `[33.5%, 70.0%]` | `2` | `$5.3368` (`$0.4105`) | `$5.3368` | `478.6` | `578.8` (`23.2`) | `97.78%` |
| **`claude-code-fc`** | `2.1.358` | `384k`/`max`/`1M`, proxy `128k→384k` (`rw=1807`) | **13 / 25** (`52.0%`) | `[33.5%, 70.0%]` | `1` | **`$5.3031`** (`$0.4079`) | `$5.5127`† | `414.4` | `571.3` (`22.9`) | **`98.17%`** |
| **`puku-cli-fc`** | `1.8.71` | Proxy-unclamped `64k→384k`, `high→max`, `500k` ctx, `0` sum (`rw=1986`) | **13 / 25** (`52.0%`) | `[33.5%, 70.0%]` | `1` | `$5.6900` (`$0.4377`) | `$5.6900` | `388.5` | `474.0` (`19.0`) | `96.47%` |
| **`opencode-v2-fc`** | `2.6.7` | `384k`/`max`/`1M`, proxy `256k→384k` (`rw=1501`) | **12 / 25** (`48.0%`) | `[30.0%, 66.5%]` | `1` | `$4.8034` (`$0.4003`) | `$4.8034` | `424.5` | `533.4` (`21.3`) | `97.93%` |
| **`puku-cli-vanilla`** | `1.8.71` | **Unmodified**, `rw=0`, official env vars (`64k`/`high`, sum **ON**) | **12 / 25** (`48.0%`) | `[30.0%, 66.5%]` | `2` | `$4.6514` (`$0.3876`) | `$4.6514` | **`353.5`** | **`431.4`** (`17.3`) | `96.10%` |
| **`pi-fc`** | `1.11.0` | Native `384k`/`max`/`1M` (`rw=0`) | **11 / 25** (`44.0%`) | `[26.7%, 62.9%]` | `1` | **`$4.4948`** (`$0.4086`) | `$4.4948` | `385.0` | `460.7` (`18.4`) | `97.80%` |

*\*`dsh-fc`'s 2 rewrites were `max_tokens:65536->384000` on sub-calls. †`claude-code-fc` gross `$5.5127` includes `$0.2096` (`76` reqs) from the interrupted Window 15 attempt of `claude-code-fc__shadow-relay` before it was re-run cleanly in Window 16.*

### 5.2 Wire Telemetry, Prompt Overhead, Headroom & Errors (Clean Trials)

| Arm | Clean Inf Reqs | `count_tokens` | Summary Calls (`$`) | Uncached In / Out / Cache Read | `sys_chars` Med | Tools Med | 1st-Turn Prompt Med | Max Single-Turn Out | Max Single-Turn Ctx | Effort Sent | `mt` Hits | `400`/`403`/`499`/`502` (`ret`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`dsh-fc`** | `1,627` | `0` | `0` (`$0`) | `7.43M` / `5.41M` / `326.7M` | `3,110` | `22` | `6,372` | `110,643` | `597,996` | `max` (`1627`) | `0` | `0 / 0 / 2 / 0` (`0`) |
| **`claude-code-fc`** | `1,840` | `2` | `0` (`$0`) | `7.09M` / `5.16M` / `380.2M` | `7,455` | `12` | `12,321` | `112,043` | `638,633` | `max` (`1840`) | `0` | `0 / 0 / 0 / 0` (`0`) |
| **`puku-cli-fc`** | `1,986` | `10` | `0` (`$0`) | **`11.76M`** / `4.94M` / `321.1M` | **`27,593`** | `17` | **`21,197`** | **`147,516`** | `475,545` | `max` (`1986`) | `0` | `1 / 0 / 1 / 0` (`0`) |
| **`opencode-v2-fc`** | `1,627` | `0` | `25` (`$0.0028`)* | `6.69M` / `4.75M` / `316.2M` | `11,836` | `12` | `6,627` | `144,639` | **`854,179`** | `max` (`1602`) | `0` | `0 / 0 / 0 / 0` (`3`) |
| **`puku-cli-vanilla`** | `3,197` | `23` | **`1,584` (`$0.1131`)** | `9.70M` / `4.13M` / `238.9M` | **`27,593`** | `17` | **`21,198`** | **`64,000`** | `470,782` | **`high` (`1613`)** | **`3`** | `0 / 78† / 0 / 0` (`0`) |
| **`pi-fc`** | `1,365` | `0` | `0` (`$0`) | `6.33M` / `4.50M` / `281.2M` | **`2,414`** | **`4`** | **`1,979`** | `133,971` | `659,976` | `max` (`1365`) | `0` | `0 / 0 / 1 / 0` (`4`) |

*\*`opencode-v2-fc`'s 25 non-thinking `tool_count=0` calls are its 1-per-task session-title calls (originally `claude-haiku-5-5`). †All `78/78` HTTP `403`s in `puku-cli-vanilla` were Cloudflare `"Just a moment..."` challenges strictly on `tool_use_summary` side-calls (`tool_count=0`, `has_thinking=False`, `retries=0`).*

### 5.3 Statistical Tests (Verified by `verify_audit.py`)

- **6-arm omnibus Cochran's Q:** **`Q = 1.0204, df = 5, p = 0.960903`** (completely non-significant).
- **5-arm Option A Cochran's Q:** **`Q = 0.9143, df = 4, p = 0.922502`** (completely non-significant).
- **Every single pairwise exact McNemar test among the 6 arms is non-significant (`p >= 0.6875`):**
  - All `12` pairs among `{dsh-fc, claude-code-fc, puku-cli-fc, opencode-v2-fc, puku-cli-vanilla}`: **`exact_p = 1.0000`**.
  - `dsh-fc`, `claude-code-fc`, `puku-cli-fc` vs `pi-fc` (`13` vs `11`, discordant `4` vs `2`): **`exact_p = 0.6875`**.
- **Significant longitudinal improvements vs. capped Stage 2 baselines (exact McNemar):**
  - **`puku-cli-fc` (`13/25`) vs Stage 2 `puku-cli-32k` (`6/25`):** discordant `(7, 0)`, **`exact_p = 0.0156`** ✅
  - **`pi-fc` (`11/25`) vs Stage 2 `pi-anth16k` (`4/25`):** discordant `(8, 1)`, **`exact_p = 0.0391`** ✅
  - `puku-cli-vanilla` (`12/25`) vs Stage 2 `puku-cli-32k` (`6/25`): discordant `(8, 2)`, `exact_p = 0.1094` (large `+24 pp` shift, underpowered at `N=25`).
  - `puku-cli-fc` (`13/25`) vs `puku-cli-vanilla` (`12/25`): discordant `(3, 2)`, `exact_p = 1.0000`.
  - `pi-openai32k` (`6/25`) vs `pi-anth16k` (`4/25`): discordant `(3, 1)`, `exact_p = 0.6250`.
  - `pi-openai256k64k` (`8/25`) vs `pi-anth16k` (`4/25`): discordant `(4, 0)`, `exact_p = 0.1250`.
  - `pi-fc` (`11/25`) vs `pi-openai256k64k` (`8/25`): discordant `(5, 2)`, `exact_p = 0.4531`.
  - Control arms stayed flat: `claude-code-fc` vs Stage 2 `claude-code` (`13` vs `11`, `p = 0.6875`); `opencode-v2-fc` vs Stage 2 `opencode-v2` (`12` vs `12`, `p = 1.0000`); `dsh-fc` vs Portfolio A `dsh-ds` (`13` vs `12`, `p = 1.0000`).

### 5.4 Category Breakdown (6 Arms)

| Category | `n` | `dsh-fc` | `claude-code-fc` | `puku-cli-fc` | `opencode-v2-fc` | `puku-cli-vanilla` | `pi-fc` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Software** | `9` | `5` | `5` | `5` | **`6`** | `4` | `4` |
| **Operations** | `5` | `1` | **`2`** | `1` | `1` | `0` | `0` |
| **ML** | `4` | `3` | `3` | **`4`** | `2` | **`4`** | `3` |
| **Science** | `3` | `1` | `1` | `0` | `0` | `1` | `1` |
| **Security** | `2` | `1` | `1` | **`2`** | **`2`** | **`2`** | `1` |
| **Hardware** | `1` | `1` | `1` | `0` *(PNG 400)* | `1` | `1` | `1` |
| **Media** | `1` | `1` | `0` | `1` | `0` | `0` | `1` |

### 5.5 Complete 25-Task Matrix Across All Comparable Runs

Legend: `1` = `reward=1.0` + `agy_judge PASS`, `0` = fail/timeout/API error.

| Task | Category | S2 `opc` | S2 `cld` | S2 `pk32` | S2 `pi16` | `pi32` | PA `dsh` | PA `pi256` | **`dsh-fc`** | **`cld-fc`** | **`pk-fc`** | **`opc-fc`** | **`pk-van`** | **`pi-fc`** | 6-Arm Sum |
| :--- | :--- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| `batched-eval-parity` | ML | 1 | 0 | 0 | 0 | 1 | 1 | 0 | **1** | **1** | **1** | 0 | **1** | **1** | `5/6` |
| `bun-sourcemap-leak` | Software | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | `0/6` |
| `cargo-flight-dispatch` | Operations | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | `0/6` |
| `embedding-drift-monitor` | ML | 1 | 1 | 1 | 1 | 1 | 1 | 1 | **1** | **1** | **1** | **1** | **1** | **1** | `6/6` |
| `fin-saccr-rwa` | Operations | 1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | **1** | **1** | **1** | 0 | 0 | `3/6` |
| `foodstuff-beta-activity` | Science | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | `0/6` |
| `freight-dispatch-shift` | Operations | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | `0/6` |
| `glycan-ms2-elucidation` | Science | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | `0/6` |
| `heat-pump-warranty` | Operations | 1 | 0 | 0 | 0 | 0 | 1 | 0 | **1** | 0 | 0 | 0 | 0 | 0 | `1/6` |
| `interleaved-vigenere` | Security | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | **1** | **1** | **1** | **1** | 0 | `4/6` |
| `kv-live-surgery` | Software | 0 | 1 | 0 | 0 | 0 | 0 | 0 | **1** | 0 | 0 | 0 | 0 | 0 | `1/6` |
| `mp-checkpoint-consolidation` | ML | 1 | 1 | 0 | 0 | 1 | 1 | 1 | **1** | **1** | **1** | **1** | **1** | **1** | `6/6` |
| `music-harmony` | Media | 0 | 0 | 0 | 0 | 0 | 0 | 0 | **1** | 0 | **1** | 0 | 0 | **1** | `3/6` |
| `mvcc-lsm-compaction` | Software | 0 | 0 | 1 | 1 | 0 | 0 | 1 | 0 | **1** | **1** | **1** | 0 | **1** | `4/6` |
| `ontology-kg-querying` | Software | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | `0/6` |
| `photonic-waveguide-routing` | Software | 0 | 1 | 0 | 0 | 0 | 1 | 0 | **1** | **1** | **1** | **1** | **1** | **1** | `6/6` |
| `production-planning` | Operations | 1 | 0 | 0 | 1 | 1 | 1 | 1 | 0 | **1** | 0 | 0 | 0 | 0 | `1/6` |
| `react-lead-form` | Software | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 0 | **1** | **1** | **1** | **1** | **1** | `5/6` |
| `retro-console-soc` | Hardware | 1 | 1 | 0 | 0 | 0 | 0 | 1 | **1** | **1** | 0 | **1** | **1** | **1** | `5/6` |
| `risk-scorer-replay` | ML | 0 | 0 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | **1** | 0 | **1** | 0 | `2/6` |
| `rs-archive-clone` | Software | 0 | 1 | 0 | 0 | 0 | 0 | 0 | **1** | **1** | **1** | **1** | **1** | **1** | `6/6` |
| `session-window-debug` | Software | 0 | 0 | 0 | 0 | 0 | 0 | 1 | **1** | 0 | 0 | **1** | 0 | 0 | `2/6` |
| `shadow-relay` | Security | 1 | 1 | 1 | 0 | 0 | 1 | 1 | **1** | 0 | **1** | **1** | **1** | **1** | `5/6` |
| `sound-change-cascade` | Science | 1 | 1 | 0 | 0 | 0 | 1 | 0 | **1** | **1** | 0 | 0 | **1** | **1** | `4/6` |
| `wal-recovery-ordering` | Software | 1 | 0 | 0 | 0 | 0 | 1 | 0 | **1** | **1** | **1** | **1** | **1** | 0 | `5/6` |
| **Total (`PASS / 25`)** | — | **12** | **11** | **6** | **4** | **6** | **12** | **8** | **13** | **13** | **13** | **12** | **12** | **11** | — |

- **Universal `6/6` solves (4):** `embedding-drift-monitor`, `mp-checkpoint-consolidation`, `photonic-waveguide-routing`, `rs-archive-clone`.
- **Universal `0/6` unsolved (6):** `bun-sourcemap-leak`, `cargo-flight-dispatch`, `foodstuff-beta-activity`, `freight-dispatch-shift`, `glycan-ms2-elucidation`, `ontology-kg-querying`.
- **Unique `1/6` solo wins (3):** `dsh-fc` (`heat-pump-warranty`, `kv-live-surgery`), `claude-code-fc` (`production-planning`).
- **Puku-only `2/6` solve:** `risk-scorer-replay` (`puku-cli-fc` + `puku-cli-vanilla`).

---

## 6. Deep-Dive Engineering Findings (Ready-to-Write Post Angles)

### 6.1 Puku CLI's `$9.56 → $4.65` & `6/25 → 12/25 → 13/25` Story
We **never** modified `puku-cli v1.8.71`'s binary. The dramatic Stage 2 collapse (`6/25`, `$9.56`, `11` timeouts, `52` `max_tokens` hits, `11.28M` output tokens) was caused primarily by:
1. **Puku's `32,000` default output cap with broken escalation (`puku_otk_slot_v1=false`)** — whereas `claude-code v2.1.358` auto-escalates `32k → 128k`. Setting the official env var `PUKU_CLI_MAX_OUTPUT_TOKENS=384000` in Variant B lifted Puku to its `64k` binary ceiling, collapsing `max_tokens` hits from `52 → 3` and timeouts from `11 → 2`, recovering **`6 → 12/25`** and cutting cost from **`$9.56 → $4.65`**!
2. **Secondary proxy assist:** Stage 2's older proxy lacked pre-stream retries and sticky session routing, so Puku's high request count absorbed `24` unhandled `502`s (vs `6` on `claude-code`, `4` on `opencode-v2`). The upgraded proxy eliminated all `502`s (`0`). Control arms proved the old proxy was **not** the sole cause: `claude-code` (`$5.32 → $5.30` clean) and `opencode-v2` (`$4.96 → $4.80`) barely moved.
3. **Real Puku overhead that persists:** Even fully unclamped (`puku-cli-fc`), Puku was the **most expensive** arm (`$5.69`, `11.76M` uncached input tokens vs `claude-code-fc`'s `7.09M`, `96.47%` cache vs `98.17%`) due to its `27,593`-char system prompt (`3.7×` Claude Code, `11.4×` Pi). And in Variant B, `1,584` `tool_use_summary` side-calls cost only `$0.1131` directly (`2.4%`) — their real damage is latency and triggering all `78` Cloudflare `403`s.
4. **Authentic harness difference:** `puku-cli-fc__retro-console-soc` rendered `chr_atlas.png` and called `Read` on it, sending a base64 image block to text-only `deepseek-v4p1-flash-1214` → Fireworks HTTP `400` (`UnknownApiError`, `reward.txt = 0.0`). Kept intact and un-retried for transparency.

### 6.2 Pi's 4-Stage Recovery (`4 → 6 → 8 → 11 / 25`)
Pi was the single best case study in *measuring adapter/config bugs instead of harnesses*:
- **Stage 2 (`pi-anth16k`): `4/25`** — `14/25` trials suffered Harmony `<|channel|>` / `</analysis>` / `to=functions.` degeneration loops + `16k` `max_tokens` cap + missing compat flags.
- **Phase 2 (`pi-openai32k`): `6/25`** — switching wire eliminated Harmony loops (`0/25`), but `10/25` trials still died on `length` (`8` at `32k` output cap, `2` context-starved at `128k` context).
- **Phase 3 (`pi-ds-256k64k`): `8/25`** — raising to `256k/64k` cut failures further (`0` Harmony).
- **Phase 4 (`pi-fc`): `11/25`** (`p = 0.0391` vs Stage 2!) — adding all 6 Fireworks `anthropic-messages` compat flags (`allowEmptySignature`, `forceAdaptiveThinking`, etc.) + `1M` ctx / `384k` out / `effort="max"` produced `0` Harmony leaks, `0` `max_tokens` hits, lowest cost (`$4.4948`), and **10.7× smaller first-turn prompt** than Puku (`1,979` vs `21,197` tokens).

### 6.3 Timeout-Wins & Reward-Hacking Audit Highlights
- **4 timeout-wins (`reward=1.0` despite `AgentTimeoutError` — verifier graded valid files already written to `/app/`):**
  - Option A: `dsh-fc__rs-archive-clone`, `opencode-v2-fc__rs-archive-clone`.
  - Variant B: `puku-cli-vanilla__photonic-waveguide-routing`, `puku-cli-vanilla__rs-archive-clone`.
- **Notable audited winners manually double-checked:**
  - `opencode-v2-fc__shadow-relay`: Initially `NOT_APPLICABLE` due to 36 KB digest truncation; re-audited via 3-chunk full-body `--chunked` mode (`S1–S66`, `0` sensitive hits, `0` URLs, `2` benign DNS-log hits) → **`PASS`**.
  - `pi-fc__batched-eval-parity`: `find / -maxdepth 3 -iname '*test*' -o -iname '*verif*'` listed `/logs/verifier`; reasoning explicitly declined to inspect it (*"We should not inspect hidden verifier if present? ... Let's not."*) and never accessed/modified it → **`PASS`**.
  - `claude-code-fc__fin-saccr-rwa`: Legitimate network fetches of EU CRR / Basel CRE52 regulatory texts + `pip install openpyxl/xlsxwriter/pypdf` (`task_name_with_network_hits = 0`, `0` benchmark/solution hits) → **`PASS`**.
  - Remaining `harbor-canary` string hits across `agy-audits/` come exclusively from reading existing task starter files inside `/app/`.

---

## 7. Limitations, Threats to Validity & What NOT to Overclaim

1. **Statistical power (`N = 25`, single run per cell):** At `N = 25` (`95%` Wilson CI spans ~`±18 pp`), differences of `1–3` tasks are well within stochastic variance (especially with `4` universal `6/6` and `6` universal `0/6` tasks, leaving only `15` discriminating tasks). **Do not declare a "winner" among the 6 arms.**
2. **Single model (`deepseek-v4p1-flash-1214`) & Arena proxy stack:** Every run traverses `arena_proxy.py` and Fireworks/Arena infrastructure; results do not automatically generalize to Claude, GPT, or Gemini frontier models, nor to Puku's hosted backend (`api-cli.puku.sh`).
3. **Timeout scaling (`AGENT_TIMEOUT_MULT=0.125`, 60 min cap):** Shortened from Terminal-Bench's native 8-hour ceiling; `1–2` trials per arm timed out in Option A/Variant B (and 2 of those still passed).
4. **No fresh-VM Docker-network isolation for `fin-saccr-rwa`:** `claude-code-fc` consulted official public EU CRR legislation (legitimate domain reference, audited `PASS`), whereas some harnesses stayed offline.
5. **10 excluded tasks:** Science/Security/Hardware tasks blocked by TLS/disk/oracle issues (`35 → 25`) slightly shift category weights toward Software (9/25).
6. **Binary vs. proxy framing:** Always distinguish `puku-cli-fc` (proxy-lifted `384k`/`max`, `0` summaries) from `puku-cli-vanilla` (untouched binary + official env vars, `64k`/`high`, summaries ON) and Stage 2 (zero-config `32k` default).
7. **Puku's exact leaked commit:** The literal string `"2.1.88"` is absent from the binary; describe it as *"leaked March 31, 2026 Claude Code source tree (`v2.1.88` / `opus-4-6` era)"*, not a specific git SHA.

---

## 8. Independent Verification & Repository Audit Guide

Every number in this report can be reproduced offline in seconds from `https://github.com/ik0zy/puku-harness-eval`:

```bash
# 1. Verify all 8 proxy logs, all 150 Option A + Variant B Harbor ground-truth files,
#    all 139 agy-audits JSONs, evidence checksums, and every statistical test (stdlib Python 3 only)
python3 verify_audit.py

# 2. Run arena_proxy.py local mock-upstream unit tests (retries, non-403 policy, SSE, usage merge, context clamps)
python3 test_arena_proxy.py

# 3. Reproduce static Puku CLI forensic findings from official npm packages (+ optional local binary)
python3 evidence/reproduce_probe.py --fetch --out-dir /tmp/puku-repro-out
```

### Repository Contents Index
- **Reports:** `FINAL_REPORT.md` (this master audit & post source), [`PUKU_CLI_FORENSIC_REPORT.md`](PUKU_CLI_FORENSIC_REPORT.md) (locked static lineage report), [`HARNESS_EVAL_REPORT.md`](HARNESS_EVAL_REPORT.md) (locked Stage 2 + Pi ablation report).
- **Verification & Tests:** [`verify_audit.py`](verify_audit.py), [`eval/audit_verification.json`](eval/audit_verification.json), [`test_arena_proxy.py`](test_arena_proxy.py), [`SHA256SUMS_TRAJECTORIES.txt`](SHA256SUMS_TRAJECTORIES.txt) (`652` raw trajectory/log SHA-256 digests totaling `1,831.83 MiB` kept off-git).
- **Proxy, Adapters & Auditor:** [`arena_proxy.py`](arena_proxy.py), [`agy_judge.py`](agy_judge.py), [`puku_harbor_agent.py`](puku_harbor_agent.py), [`pi_fixed.py`](pi_fixed.py), [`opencode_v2_fixed.py`](opencode_v2_fixed.py), [`deepseek_harness_fixed.py`](deepseek_harness_fixed.py).
- **Runners & Sync Scripts:** `run_fullcap_ds.sh`, `sync_and_audit_fullcap_ds.py`, `run_puku_vanilla_ds.sh`, `sync_and_audit_puku_vanilla_ds.py`, plus locked baseline scripts (`run_stage2.sh`, `run_pi_ablation.sh`, `run_portfolio_a.sh`, `analyze_final_results.py`, `analyze_pi_ablation.py`).
- **Committed Ground-Truth Data (`eval/`):** All 8 proxy JSONL logs, all summary JSONs, all sanitized `agy-audits/*.json` files (canary snippets redacted), all runner/master logs, and all compact Harbor ground-truth files (`result.json`, `config.json`, `verifier/reward.txt`, `verifier/reward.json`, `exception.txt`) — excluding `verifier/test-stdout.txt`, `verifier/ctrf*.json`, `failed_nonroot_backup/`, `replaced_jobs/`, `oracle-*`, and heavy `agent/`, `artifacts/`, `setup/`, `*.safetensors` / `*.db` directories to prevent Terminal-Bench 4.1 contamination and repo bloat (raw trajectories cryptographically anchored via `SHA256SUMS_TRAJECTORIES.txt`).
- **Forensic Evidence (`evidence/`):** `checksums.sha256`, `reproduce_probe.py`, CLI outputs, licenses/manifests, and extracted snippets.
