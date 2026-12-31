#!/usr/bin/env python3
"""Reproducible static forensic probe for Puku CLI (v1.8.71) and companion @puku-ai/* packages.

Usage:
  # Against already-unpacked npm tarballs and installed native binary:
  python3 evidence/reproduce_probe.py \
    --npm-dir /path/to/unpacked/npm \
    --native-bin ~/.local/share/puku-cli/versions/1.8.71 \
    --out-dir evidence/extracted-snippets

  # Self-contained fetch mode (runs `npm pack` into a temporary directory):
  python3 evidence/reproduce_probe.py \
    --fetch \
    --native-bin ~/.local/share/puku-cli/versions/1.8.71 \
    --out-dir evidence/extracted-snippets
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import tarfile
import tempfile
from typing import Iterable


PACKAGES = [
    "@puku/puku-cli@1.8.71",
    "@puku-ai/sdk@4.0.7",
    "@puku-ai/sandbox-runtime@0.2.7",
    "@puku-ai/chrome-mcp@0.0.2",
]


def find_pkg_dir(npm_dir: pathlib.Path, prefix: str) -> pathlib.Path:
    matches = sorted(
        p for p in npm_dir.iterdir()
        if p.is_dir() and p.name.startswith(prefix) and (p / "package").is_dir()
    )
    if not matches:
        raise FileNotFoundError(f"Could not find unpacked package directory matching '{prefix}*' in {npm_dir}")
    return matches[-1] / "package"


def fetch_and_extract(dest: pathlib.Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(["npm", "pack", *PACKAGES], cwd=dest, check=True)
    for tgz in sorted(dest.glob("*.tgz")):
        out = dest / tgz.name[:-4]
        out.mkdir(exist_ok=True)
        with tarfile.open(tgz, "r:gz") as tf:
            tf.extractall(out)


def fmt_contexts(text: str, pattern: str, limit: int = 8, width: int = 95, flags: int = 0) -> list[str]:
    matches = list(re.finditer(pattern, text, flags))
    lines = [f"\n--- Pattern: /{pattern}/ (total matches: {len(matches)}) ---"]
    for m in matches[:limit]:
        a = max(0, m.start() - width)
        b = min(len(text), m.end() + width)
        snippet = text[a:b].replace("\n", "\\n")
        lines.append(f"  @{m.start()}: {snippet}")
    return lines


def analyze_cli_mjs(cli_path: pathlib.Path) -> str:
    data = cli_path.read_text(encoding="utf-8", errors="ignore")
    out: list[str] = [
        "=== PUKU CLI dist/cli.mjs FORENSIC EXTRACT ===",
        f"File: {cli_path}",
        f"Size: {len(data):,} bytes",
        f"Lines: {data.count(chr(10)):,}",
    ]

    terms = [
        "tengu_",
        "CLAUDE_CODE",
        "CLAUDE.md",
        "claude-code",
        "claude_code",
        "anthropic",
        "Anthropic",
        "ANTHROPIC_",
        "kairos",
        "KAIROS",
        "undercover",
        "UNDERCOVER",
        "Co-Authored-By",
        "claude mcp",
        "claude.ai",
        "api.anthropic.com",
        "artifactory.infra.ant.dev",
        'USER_TYPE==="ant"',
        'USER_TYPE!=="ant"',
        "Capybara",
        "puku-opus-4-6",
        "dangerously-skip-permissions",
        "god-mode",
        "allow-god-mode",
        "PUKU_CLI",
        "PUKU.md",
        "puku_cli",
        "puku-cli",
        "api-cli.puku.sh",
        "puku.sh",
        "puku-ai-2.7",
        "puku-ai-2.8",
        "claude-opus-4-8",
        "PUKU_API_KEY",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "PUKU_CLI_USE_OPENAI",
        "deepseek",
        "ollama",
        "OLLAMA",
        "lmstudio",
        "LM_STUDIO",
        "openrouter",
        "OPENROUTER",
        "generativelanguage.googleapis",
        "opencode",
        "OpenCode",
        "codex",
        "pi-coding-agent",
        "aider",
        "cline",
        "goose",
        "gemini-cli",
        "sandbox-adapter-v2",
        "autoUpdatesProtectedForNative",
        "growthbook",
        "sentry",
        "mcp__claude",
        "mcp__puku",
        "claude-in-chrome",
        "puku-in-chrome",
        "add-from-puku-desktop",
        "puku.research_gateway",
    ]
    out.append("\n=== TERM COUNTS (exact substring) ===")
    for t in terms:
        out.append(f"  {t:42s}: {data.count(t)}")

    tengu = sorted(set(re.findall(r"\btengu_[a-zA-Z0-9_]+", data)))
    puku_flags = re.findall(r"puku_[a-z]+_[a-z]+_[a-z]+", data)
    cc_metrics = sorted(set(re.findall(r"claude_code\.[a-zA-Z0-9_.]+", data)))
    pk_metrics = sorted(set(re.findall(r"puku_cli\.[a-zA-Z0-9_.]+", data)))
    cc_envs = sorted(set(re.findall(r"\bCLAUDE_[A-Z0-9_]+\b", data)))
    pk_envs = sorted(set(re.findall(r"\bPUKU_[A-Z0-9_]+\b", data)))
    anth_envs = sorted(set(re.findall(r"\bANTHROPIC_[A-Z0-9_]+\b", data)))
    use_flags = sorted(set(re.findall(r"PUKU_CLI_USE_[A-Z0-9_]+", data)))

    out.extend([
        "\n=== IDENTIFIER SETS ===",
        f"Unique tengu_* flags: {len(tengu)}",
        f"Matches for /puku_[a-z]+_[a-z]+_[a-z]+/: {len(puku_flags)} (unique: {len(set(puku_flags))})",
        f"Sample puku_*_*_* (first 20): {sorted(set(puku_flags))[:20]}",
        f"Unique claude_code.* literal strings: {len(cc_metrics)}",
        f"Unique puku_cli.* metrics ({len(pk_metrics)}): {pk_metrics}",
        f"Unique CLAUDE_* identifiers ({len(cc_envs)}): {cc_envs}",
        f"Unique ANTHROPIC_* identifiers ({len(anth_envs)}): {anth_envs}",
        f"Unique PUKU_* identifiers: {len(pk_envs)}",
        f"Sample PUKU_* (first 50): {pk_envs[:50]}",
        f"Unique PUKU_CLI_USE_* flags ({len(use_flags)}): {use_flags}",
    ])

    out.append("\n=== VERBATIM CONTEXT SNIPPETS ===")
    for pat, lim in [
        (r"UNDERCOVER", 4),
        (r"Capybara", 4),
        (r"puku-opus-4-6", 4),
        (r"artifactory\.infra\.ant\.dev", 4),
        (r"claude-code", 8),
        (r"claude_code", 10),
        (r"CLAUDE_AI_BASE_URL|CLAUDE_LOCKS_DIR", 4),
        (r"mcp__claude", 4),
        (r"claude-in-chrome", 4),
        (r"api\.anthropic\.com", 4),
        (r"claude\.ai", 6),
        (r"PUKU_CLI_ADDITIONAL_DIRECTORIES_CLAUDE_MD", 4),
        (r"PUKU_CLI_BRIDGE_USE_CCR_V2", 4),
        (r"sandbox-adapter-v2", 4),
        (r"Co-Authored-By", 4),
        (r"function Xn\(\)\{return", 4),
        (r'Ua=\[[^\]]+\]', 4),
        (r"PUKU_CLI_USE_OPENAI", 4),
        (r"agentModels", 4),
        (r"\btMr\b", 4),
        (r"/chat/completions", 4),
        (r"sentry\.io", 4),
        (r'growthbook', 5),
        (r'dDs="https://puku\.sh/api/oauth"', 2),
        (r"return DQn\(\{", 2),
    ]:
        out.extend(fmt_contexts(data, pat, limit=lim, flags=re.I if pat == "growthbook" else 0))

    # API client factory around return new hw(m)
    idx_hw = data.find("return new hw(m)")
    if idx_hw != -1:
        a = max(0, idx_hw - 650)
        b = min(len(data), idx_hw + 120)
        out.append("\n--- Main API client factory snippet (around `return new hw(m)`) ---")
        out.append(data[a:b])

    # Tool names (exact quoted literals)
    tool_candidates = [
        "Bash", "Read", "Edit", "Write", "MultiEdit", "Glob", "Grep", "LS",
        "NotebookEdit", "NotebookRead", "WebFetch", "WebSearch", "TodoWrite", "TodoRead",
        "Task", "Agent", "TaskOutput", "TaskStop", "TaskCreate", "TaskGet", "TaskUpdate", "TaskList",
        "KillShell", "BashOutput", "EnterPlanMode", "ExitPlanMode", "AskUserQuestion",
        "Skill", "SlashCommand", "LSP", "ToolSearch", "SendMessage", "TeamCreate", "TeamDelete",
        "CronCreate", "CronDelete", "CronList", "EnterWorktree", "ExitWorktree",
        "Brief", "SendUserMessage", "REPL", "PowerShell", "RemoteTrigger", "Config",
        "Sleep", "ListMcpResourcesTool", "ReadMcpResourceTool", "MCPTool",
        "Review", "Memory", "Recall",
    ]
    found_tools = [(t, len(re.findall(rf'["\']{re.escape(t)}["\']', data))) for t in tool_candidates]
    found_tools = [(t, c) for t, c in found_tools if c > 0]
    out.append(f"\n=== TOOL NAME LITERALS MATCHED ({len(found_tools)}) ===")
    for t, c in found_tools:
        out.append(f"  {t:25s}: {c}")

    # Slash commands
    cmds = sorted(set(re.findall(r'type:"(?:local|local-jsx|prompt)",name:"([^"]+)"', data)))
    out.append(f"\n=== SLASH COMMANDS MATCHED (type+name): {len(cmds)} ===")
    out.append(", ".join(cmds))

    return "\n".join(out) + "\n"


def analyze_native_binary(bin_path: pathlib.Path) -> str:
    raw = bin_path.read_bytes()
    out: list[str] = [
        "=== PUKU CLI NATIVE BINARY FORENSIC EXTRACT ===",
        f"File: {bin_path}",
        f"Size: {len(raw):,} bytes",
        f"Last 64 bytes (repr): {raw[-64:]!r}",
    ]

    markers = [
        b"---- Bun! ----",
        b"BUN_",
        b"/$bunfs/",
        b"tengu_",
        b"CLAUDE_CODE",
        b"CLAUDE.md",
        b"claude mcp add",
        b"artifactory.infra.ant.dev",
        b'USER_TYPE==="ant"',
        b"Capybara",
        b"puku-opus-4-6",
        b"anthropic",
        b"Anthropic",
        b"anthropic/maxResultSizeChars",
        b"mcp__claude_ai_Slack__slack_send_message",
        b"claude_code.",
        b"claude_code_guest_pass",
        b"/api/claude_code/policy_limits",
        b"/api/claude_code/settings",
        b"/api/claude_code_grove",
        b"kairos",
        b"undercover",
        b"autoUpdatesProtectedForNative",
        b"api-cli.puku.sh",
        b"puku-cli",
        b"puku_cli.",
        b"puku-ai-2.8",
        b"PUKU_API_KEY",
        b"PUKU_AI_BASE_URL",
        b"PUKU_CLI_SIMPLE",
        b"PUKU_CLI_ADDITIONAL_DIRECTORIES_CLAUDE_MD",
        b"OPENAI_API_KEY",
        b"ollama",
        b"deepseek",
        b"opencode",
        b"TodoWrite",
        b"ExitPlanMode",
        b"NotebookEdit",
        b"AskUserQuestion",
        b"createClaudeForChromeMcpServer",
    ]
    out.append("\n=== BYTE-STRING COUNTS ===")
    for m in markers:
        out.append(f"  {m.decode('utf-8', 'ignore'):45s}: {raw.count(m)}")

    vendor_dir = bin_path.parent / "vendor"
    out.append(f"\n=== VENDOR DIRECTORY ({vendor_dir}) ===")
    if vendor_dir.exists():
        for p in sorted(vendor_dir.rglob("*")):
            if p.is_file():
                out.append(f"  {p.relative_to(vendor_dir)}  ({p.stat().st_size:,} bytes)")
    else:
        out.append("  (vendor/ directory not found)")

    return "\n".join(out) + "\n"


def read_lines(path: pathlib.Path, n: int) -> str:
    return "\n".join(path.read_text(encoding="utf-8", errors="ignore").splitlines()[:n])


def analyze_companions(npm_dir: pathlib.Path) -> str:
    out: list[str] = ["=== COMPANION @puku-ai/* PACKAGES FORENSIC EXTRACT ==="]

    # 1. @puku-ai/sdk
    sdk = find_pkg_dir(npm_dir, "puku-ai-sdk-")
    sdk_js_files = list((sdk / "dist").rglob("*.js"))
    sdk_all = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in sdk_js_files)
    vendor_lines = sum(
        p.read_text(encoding="utf-8", errors="ignore").count("\n")
        for p in (sdk / "dist/vendor").rglob("*.js")
    )
    out.extend([
        "\n==================================================",
        "@puku-ai/sdk@4.0.7",
        "==================================================",
        f"Path: {sdk}",
        f"NOTICE file exists: {(sdk / 'NOTICE').exists()}",
        f"Total lines in dist/vendor/**/*.js: {vendor_lines:,}",
        "Substring counts across dist/**/*.js:",
    ])
    for t in [
        "Stainless", "stainless", "anthropic", "Anthropic", "ANTHROPIC_",
        "api.anthropic.com", "api-cli.puku.sh", "puku.sh", "puku-ai", "claude",
        "anthropic-version", "anthropic-beta", "PUKU_API_KEY", "PUKU_BASE_URL",
        "x-api-key", "X-Api-Key",
    ]:
        out.append(f"  {t:25s}: {sdk_all.count(t)}")

    out.append("\n--- dist/index.js (first 40 lines) ---")
    out.append(read_lines(sdk / "dist/index.js", 40))
    out.append("\n--- dist/vendor/client.js (first 25 lines) ---")
    out.append(read_lines(sdk / "dist/vendor/client.js", 25))
    out.append("\n--- README.md (first 75 lines) ---")
    out.append(read_lines(sdk / "README.md", 75))

    # 2. @puku-ai/sandbox-runtime
    srt = find_pkg_dir(npm_dir, "puku-ai-sandbox-runtime-")
    srt_files = sorted(str(p.relative_to(srt)) for p in srt.rglob("*") if p.is_file())
    srt_text_files = [
        p for p in srt.rglob("*")
        if p.is_file() and p.suffix in {".js", ".ts", ".c", ".java", ".rs", ".md", ".json"}
    ]
    srt_all = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in srt_text_files)
    out.extend([
        "\n==================================================",
        "@puku-ai/sandbox-runtime@0.2.7",
        "==================================================",
        f"Path: {srt}",
        f"Total files: {len(srt_files)}",
        f"NOTICE file exists: {(srt / 'NOTICE').exists()}",
        "Substring counts across text/source files:",
    ])
    for t in ["Anthropic", "anthropic", "ANTHROPIC_", "sandbox-runtime", "srt", "PSRT", "puku", "com/pukuai", "com/anthropic"]:
        out.append(f"  {t:25s}: {srt_all.count(t)}")

    out.append("\n--- Exact Anthropic/Claude mentions ---")
    for p in srt_text_files:
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"anthropic|Anthropic|claude|Claude", txt):
            a, b = max(0, m.start() - 60), min(len(txt), m.end() + 80)
            out.append(f"  {p.relative_to(srt)}: {txt[a:b].replace(chr(10), ' ')}")

    for rel, nlines in [
        ("dist/cli.js", 20),
        ("README.md", 45),
        ("vendor/seccomp-src/apply-seccomp.c", 20),
        ("vendor/java-proxy-agent-src/com/pukuai/srt/ProxyAgent.java", 20),
        ("vendor/puku-win-src/Cargo.toml", 20),
        ("vendor/puku-win-src/src/main.rs", 20),
    ]:
        f = srt / rel
        if f.exists():
            out.append(f"\n--- {rel} (first {nlines} lines) ---")
            out.append(read_lines(f, nlines))

    # 3. @puku-ai/chrome-mcp
    cm = find_pkg_dir(npm_dir, "puku-ai-chrome-mcp-")
    cm_txt = (cm / "dist/index.js").read_text(encoding="utf-8", errors="ignore")
    tools = sorted(set(re.findall(r'name:\s*["\']([a-z0-9_]+)["\']', cm_txt)))
    out.extend([
        "\n==================================================",
        "@puku-ai/chrome-mcp@0.0.2",
        "==================================================",
        f"Path: {cm}",
        f"NOTICE file exists: {(cm / 'NOTICE').exists()}",
        f"dist/index.js size: {len(cm_txt):,} bytes",
        "Substring counts in dist/index.js:",
    ])
    for t in ["claude", "Claude", "anthropic", "Anthropic", "puku", "Puku"]:
        out.append(f"  {t:15s}: {cm_txt.count(t)}")

    out.append("\n--- README.md ---")
    out.append((cm / "README.md").read_text(encoding="utf-8", errors="ignore").strip())
    out.append("\n--- Exact Claude/anthropic contexts in dist/index.js ---")
    for m in re.finditer(r"claude|Claude|anthropic|Anthropic", cm_txt):
        a, b = max(0, m.start() - 60), min(len(cm_txt), m.end() + 95)
        out.append(f"  @{m.start()}: {cm_txt[a:b].replace(chr(10), ' ')}")
    out.append(f"\n--- Advertised tool/name strings ({len(tools)}) ---")
    out.append(", ".join(tools))

    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproduce Puku CLI static forensic probe")
    parser.add_argument("--native-bin", type=pathlib.Path, default=pathlib.Path.home() / ".local/share/puku-cli/versions/1.8.71")
    parser.add_argument("--npm-dir", type=pathlib.Path, default=None, help="Directory with unpacked npm tarballs")
    parser.add_argument("--fetch", action="store_true", help="Run `npm pack` into a temp directory and analyze")
    parser.add_argument("--out-dir", type=pathlib.Path, default=pathlib.Path("evidence/extracted-snippets"))
    args = parser.parse_args()

    if args.fetch == bool(args.npm_dir):
        parser.error("Specify exactly one of --npm-dir or --fetch")

    args.out_dir.mkdir(parents=True, exist_ok=True)

    def run_with_npm_dir(npm_dir: pathlib.Path) -> None:
        cli_pkg = find_pkg_dir(npm_dir, "puku-puku-cli-")
        cli_out = analyze_cli_mjs(cli_pkg / "dist/cli.mjs")
        (args.out_dir / "cli-mjs-forensics.txt").write_text(cli_out, encoding="utf-8")

        comp_out = analyze_companions(npm_dir)
        (args.out_dir / "companion-packages-forensics.txt").write_text(comp_out, encoding="utf-8")

    if args.fetch:
        with tempfile.TemporaryDirectory(prefix="puku-probe-") as td:
            tmp = pathlib.Path(td)
            fetch_and_extract(tmp)
            run_with_npm_dir(tmp)
    else:
        run_with_npm_dir(args.npm_dir)

    if args.native_bin.exists():
        nat_out = analyze_native_binary(args.native_bin)
        (args.out_dir / "native-binary-forensics.txt").write_text(nat_out, encoding="utf-8")
    else:
        (args.out_dir / "native-binary-forensics.txt").write_text(
            f"Native binary not found at {args.native_bin}; skipped.\n", encoding="utf-8"
        )

    print(f"Wrote forensic extracts to {args.out_dir}")


if __name__ == "__main__":
    main()
