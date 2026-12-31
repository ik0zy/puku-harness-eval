# Puku CLI (`v1.8.71`) — Static Forensic & Lineage Report

**Audit Date:** 2026-12-23  
**Auditor Environment:** Arch Linux `7.3.8-arch1-1` (`x86_64`), Node `v26.15.0`, npm `12.2.3`, Bun `1.4.0`  
**Target:** Puku CLI (`puku.sh`), native release `v1.8.71`, plus official npm packages `@puku/puku-cli@1.8.71`, `@puku-ai/sdk@4.0.7`, `@puku-ai/sandbox-runtime@0.2.7`, and `@puku-ai/chrome-mcp@0.0.2`  
**Method:** Static inspection of the installed native binary, extracted official npm tarballs, live `--help`/`doctor` CLI outputs, and generated local config. No credentials were used and no LLM API requests were sent.

---

## 1. Executive Summary & Verdict

> **Verdict:** Puku CLI is **neither a ground-up new harness nor a fork of an open-source coding agent harness** (such as OpenCode, Pi, Aider, Cline, Goose, or Codex).  
> It is a **rebranded fork of Anthropic’s proprietary Claude Code CLI source**, shipped alongside rebranded forks of Anthropic’s companion packages (`@anthropic-ai/sdk`, Apache-2.0 `sandbox-runtime` / `srt`, and Claude-in-Chrome MCP).

This conclusion does not rest on guesswork or superficial UI similarity. It is established directly by primary artifacts inside Puku’s own published npm packages and native binary, including:

1. Its own npm [`LICENSE`](evidence/licenses-and-manifests/puku-cli.LICENSE.txt) file reproducing Claude Code’s leaked-source disclaimer with only the product/company name replaced by `Puku CLI`.
2. Verbatim Anthropic internal identifiers (`USER_TYPE==="ant"` **207×** in `dist/cli.mjs` / **206×** in native binary, `artifactory.infra.ant.dev` **3×**, `Capybara`, `puku-opus-4-6`, `/api/claude_code/policy_limits`, `/api/claude_code/settings`, `/api/claude_code_grove`, `claude_code_guest_pass`, `description:"Anthropic's agentic coding tool"`).
3. Live CLI help text and config schema leaking Claude Code directly (`claude mcp add ...`, `--add-dir (CLAUDE.md dirs)`, `opusProMigrationComplete`, `sonnet1m45MigrationComplete`, `autoUpdatesProtectedForNative`).
4. Companion `@puku-ai/*` packages containing 19,391 lines of Stainless-generated SDK code (`@puku-ai/sdk`), an `"Anthropic-style srt binary"` shim with no Anthropic `NOTICE` file (`@puku-ai/sandbox-runtime`), and an exported `createClaudeForChromeMcpServer` symbol (`@puku-ai/chrome-mcp`).

At the same time, **Puku did make real modifications** on top of that base—most notably re-targeting OAuth/gateway traffic to `api-cli.puku.sh`, adding a subagent-only OpenAI/Codex-Responses adapter (`agentModels`/`agentRouting`), and adding a Rust Windows sandbox helper (`puku-win`) plus credential-masking modules inside `@puku-ai/sandbox-runtime`.

---

## 2. Scope, Artifacts & Integrity

### Audited Artifacts & Checksums

Full SHA-256 digests and exact byte sizes are recorded in [evidence/checksums.sha256](evidence/checksums.sha256).

| Artifact | Version | Size (bytes) | SHA-256 (prefix) | Local Copy / Source |
| --- | --- | ---: | --- | --- |
| Native binary `puku-cli` (`versions/1.8.71`) | `1.8.71` | 102,111,200 | `6fb17d7614be…` | Installed at `~/.local/share/puku-cli/versions/1.8.71` |
| Bundled `vendor/ripgrep/x64-linux/rg` | — | 6,597,984 | `f401154e2393…` | Installed under `~/.local/share/puku-cli/versions/vendor/` |
| Bundled `vendor/java-proxy-agent/srt-proxy-agent.jar` | — | 12,078 | `a841d66126aa…` | Installed under `~/.local/share/puku-cli/versions/vendor/` |
| Bundled `vendor/seccomp/x64/apply-seccomp` | — | 755,720 | `64fa7514fa71…` | Installed under `~/.local/share/puku-cli/versions/vendor/` |
| Official installer script `install.sh` | — | 45,866 | `9ef9243b0bb0…` | Upstream (`https://puku-cli.pkgs.puku.sh/install.sh`; SHA-256 in [evidence/checksums.sha256](evidence/checksums.sha256), not redistributed) |
| `@puku/puku-cli` npm tarball | `1.8.71` | 14,057,034 | `2741acc4f7bd…` | [puku-cli.package.json](evidence/licenses-and-manifests/puku-cli.package.json) |
| `@puku/puku-cli` `dist/cli.mjs` | `1.8.71` | 9,923,987 | `4ad7afa2b99d…` | 9,888,860 UTF-8 chars, 9,134 lines |
| `@puku-ai/sdk` npm tarball | `4.0.7` | 738,894 | `c17ae3d790ed…` | [puku-ai-sdk.package.json](evidence/licenses-and-manifests/puku-ai-sdk.package.json) |
| `@puku-ai/sandbox-runtime` npm tarball | `0.2.7` | 4,054,811 | `bf8d76163fd4…` | [puku-ai-sandbox-runtime.package.json](evidence/licenses-and-manifests/puku-ai-sandbox-runtime.package.json) |
| `@puku-ai/chrome-mcp` npm tarball | `0.0.2` | 18,211 | `6e37a4f78e9b…` | [puku-ai-chrome-mcp.package.json](evidence/licenses-and-manifests/puku-ai-chrome-mcp.package.json) |

### Installation Verification

The native binary was installed into `~/.local/bin/puku-cli` (symlinked to `~/.local/share/puku-cli/versions/1.8.71`) with Linux sandbox host dependencies (`bubblewrap`, `socat`, `ripgrep`) present. Full output is saved in [evidence/cli-outputs/version-and-doctor.txt](evidence/cli-outputs/version-and-doctor.txt):

- **Binary type:** `ELF 64-bit LSB executable, x86-64, dynamically linked, BuildID[sha1]=a9ea3707c32f242dc5ec7fee3c5fdd9bc99893b3, not stripped`
- **Runtime:** Bun standalone executable (`---- Bun! ----` ×2, `BUN_` ×199, `/$bunfs/` ×23)
- **`puku-cli --version`:** `1.8.71 (puku-cli)`
- **`puku-cli doctor`:** `Running: native (1.8.71)` · `Search: OK (bundled)` · `Auto-updates: enabled` · `No installation issues found.`

---

## 3. Primary Forensic Evidence — Core CLI

All counts and excerpts below are directly reproduced in [cli-mjs-forensics.txt](evidence/extracted-snippets/cli-mjs-forensics.txt) and [native-binary-forensics.txt](evidence/extracted-snippets/native-binary-forensics.txt).

### 3.1 Smoking Gun: `LICENSE` Disclaimer

The published [`@puku/puku-cli@1.8.71` `LICENSE`](evidence/licenses-and-manifests/puku-cli.LICENSE.txt) file reads verbatim:

> **NOTICE**
>
> This repository contains code derived from Puku CLI's prior version.
>
> The original Puku CLI source is proprietary software:  
> Copyright (c) Puku CLI. All rights reserved.  
> Subject to Puku CLI's Commercial Terms of Service.
>
> Modifications and additions by puku-cli contributors are offered under the MIT License where legally permissible...
>
> The underlying derived code remains subject to Puku CLI's copyright.  
> **This project does not have Puku CLI's authorization to distribute their proprietary source. Users and contributors should evaluate their own legal position.**

This is the structure and wording of the unauthorized Claude Code source-fork disclaimer, with `Claude Code` / `Anthropic` find-and-replaced to `Puku CLI`—resulting in the contradictory statement that "Puku CLI does not have Puku CLI's authorization to distribute their proprietary source."

### 3.2 Live CLI Output & Generated Config Leaks

- **[help-main.txt](evidence/cli-outputs/help-main.txt):** The `--bare` option description still references `CLAUDE.md dirs`:
  > `Explicitly provide context via: --system-prompt[-file], --append-system-prompt[-file], --add-dir (CLAUDE.md dirs), --mcp-config, --settings, --agents, --plugin-dir.`
- **[help-subcommands.txt](evidence/cli-outputs/help-subcommands.txt):** `puku-cli mcp --help` still shows `claude mcp add` in its examples:
  ```text
  # Add HTTP server:
  claude mcp add --transport http sentry https://mcp.sentry.dev/mcp

  # Add HTTP server with headers:
  claude mcp add --transport http corridor https://app.corridor.dev/api/mcp --header "Authorization: Bearer ..."
  ```
- **[generated-puku-cli-config.json](evidence/cli-outputs/generated-puku-cli-config.json):** Simply running `puku-cli` initializes `~/.puku-cli/puku-cli.json` with Claude Code’s exact migration flags:
  ```json
  {
    "installMethod": "native",
    "autoUpdates": false,
    "autoUpdatesProtectedForNative": true,
    "firstStartTime": "2026-12-23T10:57:01.951Z",
    "opusProMigrationComplete": true,
    "sonnet1m45MigrationComplete": true,
    "hasResetAutoModeOptInForDefaultOffer": true,
    "migrationVersion": 17
  }
  ```

### 3.3 Anthropic Internal Codepaths, URLs & Codenames

Verbatim excerpts from [cli-mjs-forensics.txt](evidence/extracted-snippets/cli-mjs-forensics.txt):

| Finding | Count (`dist/cli.mjs` / Native) | Verbatim Excerpt / Offset |
| --- | :---: | --- |
| `USER_TYPE==="ant"` | **207 / 206** | Anthropic’s internal build flag gating internal behaviors, staging endpoints, and undercover mode (`@6279358`, `@6985112`, etc.) |
| `artifactory.infra.ant.dev` | **3 / 3** | `"https://artifactory.infra.ant.dev/artifactory/armorcode-claude-code-internal/claude-vscode-releases/stable"` (`@4750952`), `"claude-code.vsix"` (`@4751209`), and npm mirror (`@6985112`) |
| `name:"claude-code"` metadata | **1** | `new Qve({name:"claude-code",title:"puku-cli",version:n||"unknown",description:"Anthropic's agentic coding tool",...` (`@4763450`) |
| `UNDERCOVER` + `Capybara` + `puku-opus-4-6` | **3 / 2 / 2** | `"Internal model codenames (animal names like Capybara, Puku, etc.)"`, `"Fix bug found while testing with Puku Capybara"`, `"1-shotted by puku-opus-4-6"` (`@6279472`–`@6280576`) |
| `/api/claude_code/*` endpoints | **1 each** | `/api/claude_code/policy_limits` (`@5142891`), `/api/claude_code/settings` (`@5200789`), `/api/claude_code_grove` (`@7231118`) |
| `claude_code_guest_pass` | **3 / 3** | `async function gtl(e="claude_code_guest_pass")` (`@7972529`) |
| Telemetry emit body | **1** | `` r.emit({body:`claude_code.${e}`,attributes:o}) `` (`@4387639`) |
| `api.anthropic.com` | **2** | Host allowlist `["api.anthropic.com"]` (`@974351`) and MCP registry fetch `"https://api.anthropic.com/mcp-registry/v0/servers?version=latest&visibility=commercial"` (`@9444553`) |
| Docs map URL | **1** | `"https://puku.sh/docs/en/claude_code_docs_map.md"` and `"https://platform.claude.com/llms.txt"` (`@9509303`) |

### 3.4 Identifier Renames vs. Missed Residuals

| Original Claude Code Pattern | Puku-Renamed Form | Count | Residual Originals Still Present |
| --- | --- | :---: | --- |
| `CLAUDE_CODE_*` env vars | `PUKU_CLI_*` (`PUKU_*` total: **273** unique) | 565 | `CLAUDE_AI_BASE_URL`, `CLAUDE_AI_LOCAL_BASE_URL`, `CLAUDE_AI_STAGING_BASE_URL`, `CLAUDE_LOCKS_DIR`, `PUKU_CLI_ADDITIONAL_DIRECTORIES_CLAUDE_MD`, `PUKU_CLI_BRIDGE_USE_CCR_V2` |
| `tengu_*` GrowthBook/telemetry flags | `puku_*` (`puku_[a-z]+_[a-z]+_[a-z]+`: **825** total, **502** unique; `tengu_` = **0**) | 825 | `growthbook` references (5× case-insensitive), `GROWTHBOOK_API_KEY`, `puku_chomp_inflection`, `puku_ant_model_override` |
| `claude_code.*` OTel metrics | `puku_cli.*` (**15** unique: `active_time.total`, `classifier.llm`, `classifier.prefilter`, `code_edit_tool.decision`, `commit.count`, `cost.usage`, `events`, `hook`, `interaction`, `lines_of_code.count`, `llm_request`, `pull_request.count`, `session.count`, `token.usage`, `tool`) | 15 | `` `claude_code.${e}` `` emitter template (`@4387639`) |
| `ANTHROPIC_*` env vars | Partially mapped to `PUKU_AI_*` | **23** unique | `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_BETAS`, `ANTHROPIC_CUSTOM_HEADERS`, `ANTHROPIC_MODEL`, `ANTHROPIC_SMALL_FAST_MODEL`, `ANTHROPIC_UNIX_SOCKET`, plus `ANTHROPIC_DEFAULT_{HAIKU,SONNET,OPUS}_MODEL*` |
| `claude-in-chrome` | `puku-in-chrome` | 18 | `aliases:["claude-in-chrome"]`, `--claude-in-chrome-mcp` CLI flag, `pNi="claude-in-chrome"` |
| `mcp__claude*` | `mcp__puku*` | 7 | `mcp__claude_ai_Slack__slack_send_message` (`@6883099`) |
| `--dangerously-skip-permissions` | `--god-mode` / `--allow-god-mode` | 6 / 1 | `dangerously-skip-permissions` = **0** |
| `CLAUDE.md` | `PUKU.md` | 109 | `CLAUDE.md` still **10×** in `dist/cli.mjs` (**12×** in native binary) |

### 3.5 Native Binary Cross-Check

The installed 102 MB native executable (`versions/1.8.71`) is not a separate rewrite—it is a Bun standalone build (`---- Bun! ----`, `/$bunfs/`) compiled from the same JS codebase as `dist/cli.mjs`, matching all key markers:

- `USER_TYPE==="ant"`: **206** (vs 207 in `dist/cli.mjs`)
- `artifactory.infra.ant.dev`: **3** (vs 3)
- `Capybara`: **2** (vs 2)
- `puku-opus-4-6`: **2** (vs 2)
- `puku-ai-2.8`: **34** (vs 34)
- `PUKU_AI_BASE_URL`: **10** (vs 10)
- `PUKU_CLI_ADDITIONAL_DIRECTORIES_CLAUDE_MD`: **1** (vs 1)
- `claude_code_guest_pass`: **3** (vs 3)
- `/api/claude_code/policy_limits`, `/api/claude_code/settings`, `/api/claude_code_grove`: **1 each**
- `anthropic/maxResultSizeChars`: **1** (embedded from `@puku-ai/chrome-mcp` into the standalone binary)

### 3.6 Tool & Slash-Command Inventory + Open-Source Harness Check

- **Tools matched (40 exact quoted tool-name literals in `dist/cli.mjs`):** `Bash`, `Read`, `Edit`, `Write`, `Glob`, `Grep`, `NotebookEdit`, `NotebookRead`, `WebFetch`, `WebSearch`, `TodoWrite`, `Task`, `Agent`, `TaskOutput`, `TaskStop`, `TaskCreate`, `TaskGet`, `TaskUpdate`, `TaskList`, `KillShell`, `EnterPlanMode`, `ExitPlanMode`, `AskUserQuestion`, `Skill`, `LSP`, `ToolSearch`, `SendMessage`, `TeamCreate`, `TeamDelete`, `EnterWorktree`, `ExitWorktree`, `Brief`, `SendUserMessage`, `REPL`, `PowerShell`, `Config`, `Sleep`, `ListMcpResourcesTool`, `ReadMcpResourceTool`, `Memory`.
- **Slash commands matched (`type`+`name`, 70 total):** Includes Claude Code’s distinctive built-ins: `advisor`, `btw`, `dream`, `init-verifiers`, `ultraplan`, `ultrareview`, `remote-control`, `remote-env`, `remote-web`, `think-back`, `thinkback-play`, `stickers`, `passes`, `heapdump`, `extra-usage`, `rate-limit-options`.
- **No open-source harness lineage:** `pi-coding-agent` = **0**, `opencode` = **0**, `OpenCode` = **0**, `gemini-cli` = **0**, `openrouter` = **0**, `ollama` = **0**, `lmstudio` = **0** in `dist/cli.mjs` (native binary has `ollama`: 1, `opencode`: 1 in unrelated strings/deps).

*(Note: `cline` appears 70× and `codex` 61×—the latter largely reflecting the added Codex Responses subagent adapter/model hints, not a Codex CLI fork.)*

---

## 4. Companion `@puku-ai/*` Packages Analysis

Full extracts are saved in [companion-packages-forensics.txt](evidence/extracted-snippets/companion-packages-forensics.txt).

| Package | License | `NOTICE` File? | Lineage & Key Evidence |
| --- | --- | :---: | --- |
| **`@puku-ai/sdk@4.0.7`** | MIT ([LICENSE](evidence/licenses-and-manifests/puku-ai-sdk.LICENSE.txt)) | No | Rebranded fork of Anthropic’s Stainless-generated TypeScript SDK (`@anthropic-ai/sdk`). **19,391 lines** under `dist/vendor/**/*.js`. `dist/vendor/client.js` line 1: `// File generated from our OpenAPI spec by Stainless. See CONTRIBUTING.md for details.` (`Stainless`: **156×**, `stainless`: **36×**). README explicitly says: *"Method names, request shapes, stream events, and error classes follow the Anthropic Messages API conventions."* Re-exported as `PukuAI`, reading `PUKU_API_KEY` (`X-Api-Key`) and requiring `PUKU_BASE_URL` (no fallback). |
| **`@puku-ai/sandbox-runtime@0.2.7`** | Apache-2.0 ([LICENSE](evidence/licenses-and-manifests/puku-ai-sandbox-runtime.LICENSE.txt)) | **No** | Fork of Anthropic’s open-source `@anthropic-ai/sandbox-runtime` (`srt`). `dist/cli.js` header states verbatim: *"Legacy `srt` CLI shim. The Anthropic-style `srt` binary is preserved as a thin delegate that invokes the Puku-native CLI under its alias."* Still ships `srt` binary alias, `apply-seccomp.c`, `seccomp-unix-block.c`, and `srt-proxy-agent.jar` (repackaged to `com.pukuai.srt`). **Attribution gap:** Apache-2.0 §4(c)/(d) requires retaining upstream copyright/attribution notices, yet no `NOTICE` file or Anthropic copyright header is present in the inspected package. |
| **`@puku-ai/chrome-mcp@0.0.2`** | MIT ([LICENSE](evidence/licenses-and-manifests/puku-ai-chrome-mcp.LICENSE.txt)) | No | Rebranded fork of Anthropic’s Claude-in-Chrome MCP server. `dist/index.js` still exports **`createClaudeForChromeMcpServer`** alongside `createPukuForChromeMcpServer`, and retains `Object.freeze({"anthropic/maxResultSizeChars":6e4})`. Advertises the **21** browser tools: `browser_batch`, `computer`, `file_upload`, `find`, `form_input`, `get_page_text`, `gif_creator`, `javascript_tool`, `list_connected_browsers`, `navigate`, `read_console_messages`, `read_network_requests`, `read_page`, `resize_window`, `select_browser`, `switch_browser`, `tabs_close_mcp`, `tabs_context_mcp`, `tabs_create_mcp`, `update_plan`, `upload_image`. |

---

## 5. What Puku Actually Added / Modified

To be fair and precise, Puku CLI is not a pure find-and-replace. Concrete engineering additions observed in the audited packages include:

1. **Puku Gateway, OAuth PKCE & Branding:** Default backend `https://api-cli.puku.sh`, OAuth endpoints under `https://puku.sh/api/oauth` (`google`, `microsoft`, `github`, `email` providers), `puku.research_gateway` telemetry spans, `PUKU.md` / `PUKU.local.md` memory files, `add-from-puku-desktop` MCP command, and `--god-mode` / `--allow-god-mode`.
2. **Subagent OpenAI / Codex-Responses Adapter:** `dist/cli.mjs` adds classes `PQn`/`MQn`/`RQn` (instantiated via `DQn()`) supporting `/chat/completions` (including Azure `.azure.com` deployment URL handling) and `codex_responses`, wired to `agentModels` + `agentRouting` (`tMr()`) for **subagent routing** via `providerOverride`.
3. **Windows Sandbox Helper & Credential Masking (`@puku-ai/sandbox-runtime`):** Ships a Rust crate (`vendor/puku-win-src`, compiled to `puku-win.exe`) implementing WFP + NTFS ACL sandboxing on Windows, plus `dist/puku/credentials/*` masking utilities.
4. **Build/Hardening Scripts:** [`puku-cli.package.json`](evidence/licenses-and-manifests/puku-cli.package.json) defines `verify:privacy` (`scripts/verify-no-phone-home.ts`), `verify:manifest`, and `verify:macros` scripts (not included in the published tarball, only referenced in `scripts`).

---

## 6. Marketing / Docs Claims vs. Actual Binary Behavior

| Public Claim (Docs / README) | Verified Reality in `v1.8.71` |
| --- | --- |
| *"Works with Anthropic Claude, OpenAI, Ollama, LM Studio, DeepSeek, and other OpenAI-compatible endpoints, switching providers via a single profile command."* (`puku-sh/puku-cli-docs`) | **False for the main session loop.** `function Xn(){return"firstParty"}` is hardcoded to `"firstParty"` (`@974154`). `--model` accepts only `["puku-ai-2.7", "puku-ai-2.8", "claude-opus-4-8"]`. `ollama`, `OLLAMA`, `lmstudio`, `LM_STUDIO`, `openrouter`, and `OPENROUTER` have **0 matches** in `dist/cli.mjs`. The OpenAI `/chat/completions` adapter (`DQn()`) is only invoked when `providerOverride` is passed—used for subagents via `agentModels` + `agentRouting`. |
| Privacy / `verify-no-phone-home` script | A live Sentry DSN (`https://e8c4aafa0738a7c99203bafddb55ccd5@o4508647038517248.ingest.us.sentry.io/4512607044108288`) remains embedded at `@1025165`, alongside GrowthBook feature-flag scaffolding and residual `api.anthropic.com/mcp-registry` calls (`@9444553`). *(Note: Runtime network behavior was not dynamically captured during this static audit.)* |
| Standalone proprietary CLI (`Proprietary — All rights reserved`) | Its own [`LICENSE`](evidence/licenses-and-manifests/puku-cli.LICENSE.txt) explicitly admits it derives from unauthorized proprietary source, and its `dist/cli.mjs` carries 207× `USER_TYPE==="ant"` gates and `artifactory.infra.ant.dev` URLs. |

---

## 7. Evaluation Readiness (Artificial Analysis / Harbor Benchmarking)

### Ready for headless evaluation
`puku-cli` inherits Claude Code’s full headless automation surface ([help-main.txt](evidence/cli-outputs/help-main.txt)):
- Non-interactive execution: `-p, --print`
- Minimal isolated mode: `--bare` (skips hooks, LSP, plugin sync, auto-memory, keychain, `PUKU.md` discovery; auth strictly via `PUKU_API_KEY` or `apiKeyHelper`)
- Structured trajectory/output: `--output-format json|stream-json`, `--input-format stream-json`, `--include-partial-messages`, `--include-hook-events`, `--no-session-persistence`
- Effort & budget controls: `--effort low|medium|high|max`, `--max-budget-usd <amount>`
- Sandbox-mode bypass: `--god-mode` / `--allow-god-mode` / `--permission-mode bypassPermissions`

### Blocker for direct GPT-6 Luna / third-party BYOK benchmarking
To benchmark Puku CLI on the same fixed model as Artificial Analysis (`GPT-6 Luna (max)` via OpenAI’s API), **it cannot connect to OpenAI directly for the main loop out of the box**:
1. Main provider selection is hardcoded (`function Xn(){return"firstParty"}`).
2. The main API client factory (`return new hw(m)`) uses `@puku-ai/sdk` (Anthropic Messages API over `PUKU_AI_BASE_URL` / `https://api-cli.puku.sh`).
3. `--model` validates against `Ua=["puku-ai-2.7","puku-ai-2.8","claude-opus-4-8"]`.

**Workaround if you want to evaluate it anyway:** Run a local Anthropic-Messages-to-OpenAI translation proxy, set `PUKU_AI_BASE_URL` to that proxy with a dummy `PUKU_API_KEY`, pass `--bare --god-mode --output-format stream-json`, and map one of the allowed `--model` strings (e.g., `puku-ai-2.8`) inside the proxy to `gpt-6-luna`. Be aware that because the proxy handles tool/thinking/reasoning translation, that proxy itself becomes part of the evaluated stack.

---

## 8. How to Independently Reproduce

All static findings can be regenerated with [evidence/reproduce_probe.py](evidence/reproduce_probe.py):

```bash
# Re-fetch official npm packages into a temp dir and probe alongside local native binary
python3 evidence/reproduce_probe.py \
  --fetch \
  --native-bin "$HOME/.local/share/puku-cli/versions/1.8.71" \
  --out-dir /tmp/puku-repro-out
```

Verify artifact integrity against [evidence/checksums.sha256](evidence/checksums.sha256).

### Supporting Evidence Directory Index

- [evidence/checksums.sha256](evidence/checksums.sha256) — SHA-256 digests and exact byte sizes
- [evidence/reproduce_probe.py](evidence/reproduce_probe.py) — Self-contained forensic extraction script
- [evidence/cli-outputs/version-and-doctor.txt](evidence/cli-outputs/version-and-doctor.txt) — Environment, binary details, `--version`, `doctor`
- [evidence/cli-outputs/help-main.txt](evidence/cli-outputs/help-main.txt) — Full `puku-cli --help` output
- [evidence/cli-outputs/help-subcommands.txt](evidence/cli-outputs/help-subcommands.txt) — Full `--help` for all 9 subcommands
- [evidence/cli-outputs/generated-puku-cli-config.json](evidence/cli-outputs/generated-puku-cli-config.json) — Config generated on first invocation
- `evidence/licenses-and-manifests/install.sh` (excluded from repo to avoid redistributing third-party scripts) — official native installer script, SHA-256 anchored in [evidence/checksums.sha256](evidence/checksums.sha256)
- `evidence/licenses-and-manifests/puku-cli-bin-launcher.js` (excluded from repo) — official npm `bin/puku-cli` launcher, reproducible via `npm pack @puku/puku-cli@1.8.71` / [evidence/reproduce_probe.py](evidence/reproduce_probe.py)
- [evidence/licenses-and-manifests/puku-cli.LICENSE.txt](evidence/licenses-and-manifests/puku-cli.LICENSE.txt) & [puku-cli.package.json](evidence/licenses-and-manifests/puku-cli.package.json)
- [evidence/licenses-and-manifests/puku-ai-sdk.LICENSE.txt](evidence/licenses-and-manifests/puku-ai-sdk.LICENSE.txt) & [puku-ai-sdk.package.json](evidence/licenses-and-manifests/puku-ai-sdk.package.json)
- [evidence/licenses-and-manifests/puku-ai-sandbox-runtime.LICENSE.txt](evidence/licenses-and-manifests/puku-ai-sandbox-runtime.LICENSE.txt) & [puku-ai-sandbox-runtime.package.json](evidence/licenses-and-manifests/puku-ai-sandbox-runtime.package.json)
- [evidence/licenses-and-manifests/puku-ai-chrome-mcp.LICENSE.txt](evidence/licenses-and-manifests/puku-ai-chrome-mcp.LICENSE.txt) & [puku-ai-chrome-mcp.package.json](evidence/licenses-and-manifests/puku-ai-chrome-mcp.package.json)
- [evidence/extracted-snippets/cli-mjs-forensics.txt](evidence/extracted-snippets/cli-mjs-forensics.txt) — Term counts, identifier sets, verbatim code excerpts, tools, slash commands
- [evidence/extracted-snippets/native-binary-forensics.txt](evidence/extracted-snippets/native-binary-forensics.txt) — Bun markers, byte-string counts, `vendor/` listing
- [evidence/extracted-snippets/companion-packages-forensics.txt](evidence/extracted-snippets/companion-packages-forensics.txt) — SDK, sandbox-runtime, and chrome-mcp evidence
