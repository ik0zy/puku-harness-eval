"""Custom Harbor adapter for Puku CLI (v1.8.71).

Mirrors Harbor's built-in `claude-code` adapter (`BaseInstalledAgent`) so
`puku-cli` vs `claude-code` runs under identical conditions:
- Reads the task instruction from stdin (`< /tmp/puku-instruction-*.txt`)
- Passes `--verbose --output-format=stream-json --god-mode --effort <level> -p`
- Forces `--model puku-ai-2.8` (since Puku CLI rejects non-pinned model names
  client-side); the local `arena_proxy.py` rewrites it to the benchmark model.
- Sets `PUKU_AI_BASE_URL` (via `--ak base_url=...` or env), `PUKU_AI_API_KEY`,
  `PUKU_API_KEY`, `PUKU_CLI_DISABLE_NONESSENTIAL_TRAFFIC=1`, and `IS_SANDBOX=1`.
- Writes raw stream-json stdout/stderr to `<logs>/puku-cli.txt`.
"""

from __future__ import annotations

import json
import os
import shlex
import uuid
from pathlib import Path
from typing import Any

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import BaseInstalledAgent, with_prompt_template
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.model_api_format import ModelApiFormat


def _parse_bool(val: Any) -> bool:
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "on")
    return bool(val)


class PukuCliAgent(BaseInstalledAgent):
    """Installed Harbor agent for Puku CLI v1.8.71."""

    capabilities = AgentCapabilities(base_url=True, reasoning_effort=True)
    MODEL_CONNECTION = ModelConnectionSpec(
        default_provider="anthropic",
        agent_provider_access=ProviderAccess(
            api_key_candidate_names=["PUKU_AI_API_KEY", "ANTHROPIC_API_KEY"],
            base_url_candidate_names=["PUKU_AI_BASE_URL", "ANTHROPIC_BASE_URL"],
        ),
        api_key_destination_names={"default": "PUKU_AI_API_KEY"},
        base_url_destination_names={"default": "PUKU_AI_BASE_URL"},
        supported_api_formats=[ModelApiFormat.ANTHROPIC_MESSAGES],
        default_api_format_by_provider={"default": ModelApiFormat.ANTHROPIC_MESSAGES},
    )

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        version: str | None = "1.8.71",
        base_url: str | None = None,
        reasoning_effort: str | None = None,
        puku_tarball: str | None = None,
        puku_model: str = "puku-ai-2.8",
        bare: bool = False,
        disable_tool_use_summaries: bool | str = False,
        max_output_tokens: int | str | None = None,
        context_window: str | None = None,
        disable_web_search: bool | str = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir=logs_dir, model_name=model_name, version=version, **kwargs)
        self._version_pin = version or "1.8.71"
        self._base_url = base_url
        self._reasoning_effort = reasoning_effort
        self._puku_tarball = puku_tarball
        self._puku_model = puku_model
        self._bare = _parse_bool(bare)
        self._disable_tool_use_summaries = _parse_bool(disable_tool_use_summaries)
        self._max_output_tokens = int(max_output_tokens) if max_output_tokens not in (None, "") else None
        self._context_window = str(context_window).strip() if context_window not in (None, "") else None
        self._disable_web_search = _parse_bool(disable_web_search)

    @staticmethod
    def name() -> str:
        return "puku-cli"

    def version(self) -> str | None:
        return self._version_pin

    async def install(self, environment: BaseEnvironment) -> None:
        # Ensure basic tools exist inside minimal python/ubuntu images
        await self.exec_as_root(
            environment,
            command=(
                "if ! command -v curl >/dev/null 2>&1 || ! command -v tar >/dev/null 2>&1 "
                "|| [ ! -f /etc/ssl/certs/ca-certificates.crt ]; then "
                "if command -v apt-get >/dev/null 2>&1; then "
                "DEBIAN_FRONTEND=noninteractive apt-get update -qq && "
                "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl tar ca-certificates bash >/dev/null 2>&1 || true; "
                "fi; fi"
            ),
        )

        # Prefer cached local tarball if provided on the host running Harbor
        if self._puku_tarball and Path(self._puku_tarball).is_file():
            remote_tgz = "/tmp/puku-cli-install.tar.gz"
            await environment.upload_file(Path(self._puku_tarball), remote_tgz)
            await self.exec_as_agent(
                environment,
                command=(
                    "set -euo pipefail; "
                    f"VER={shlex.quote(self._version_pin)}; "
                    'DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/puku-cli/versions"; '
                    'BIN_DIR="$HOME/.local/bin"; '
                    'TMP="$(mktemp -d)"; '
                    f'tar -xzf {remote_tgz} -C "$TMP"; '
                    'mkdir -p "$DATA_DIR" "$BIN_DIR" "$HOME/.puku-cli"; '
                    'cp -f "$TMP/puku-cli" "$DATA_DIR/$VER"; '
                    'chmod 0755 "$DATA_DIR/$VER"; '
                    'if [ -d "$TMP/vendor" ]; then rm -rf "$DATA_DIR/vendor" && cp -R "$TMP/vendor" "$DATA_DIR/vendor" && chmod -R 0755 "$DATA_DIR/vendor"; fi; '
                    'ln -sfn "$DATA_DIR/$VER" "$BIN_DIR/puku-cli"; '
                    'printf \'{"installMethod":"native","autoUpdates":false,"autoUpdatesProtectedForNative":true}\\n\' > "$HOME/.puku-cli/puku-cli.json"; '
                    f'rm -rf "$TMP"; '
                    'export PATH="$HOME/.local/bin:$PATH"; '
                    'puku-cli --version'
                ),
            )
            await self.exec_as_root(environment, command=f"rm -f {remote_tgz}")
            return

        # Fallback: official installer script
        await self.exec_as_agent(
            environment,
            command=(
                "set -euo pipefail; "
                f"PUKU_VERSION=v{shlex.quote(self._version_pin.lstrip('v'))} "
                "PUKU_SKIP_HOST_DEPS=1 PUKU_SKIP_PATH_MUTATION=1 "
                'INSTALL_DIR="$HOME/.local/bin" '
                "curl -fsSL https://puku-cli.pkgs.puku.sh/install.sh | bash && "
                'export PATH="$HOME/.local/bin:$PATH" && '
                "puku-cli --version"
            ),
        )

    @with_prompt_template
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        base_url = (
            self._base_url
            or getattr(self.model_connection, "execution_base_url", None)
            or os.environ.get("PUKU_AI_BASE_URL")
            or os.environ.get("ANTHROPIC_BASE_URL")
        )
        if not base_url:
            raise ValueError("puku-cli requires --ak base_url=<proxy_url> or PUKU_AI_BASE_URL")

        api_key = (
            self._extra_env.get("PUKU_AI_API_KEY")
            or os.environ.get("PUKU_AI_API_KEY")
            or "dummy-local-proxy"
        )
        sessions_dir = (self.environment_logs_dir / "sessions").as_posix()
        log_path = (self.environment_logs_dir / "puku-cli.txt").as_posix()

        env: dict[str, str] = {
            **dict(self._extra_env),
            "PUKU_AI_BASE_URL": base_url,
            "PUKU_AI_API_KEY": api_key,
            "PUKU_API_KEY": api_key,
            "PUKU_CLI_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "IS_SANDBOX": "1",
            "PUKU_CONFIG_DIR": sessions_dir,
        }
        if self._disable_tool_use_summaries:
            env["PUKU_CLI_DISABLE_TOOL_USE_SUMMARIES"] = "1"
        if self._max_output_tokens is not None:
            env["PUKU_CLI_MAX_OUTPUT_TOKENS"] = str(self._max_output_tokens)
        if self._context_window is not None:
            env["PUKU_CLI_CONTEXT_WINDOW"] = self._context_window

        flags = [
            "--verbose",
            "--output-format=stream-json",
            "--god-mode",
            "--model",
            shlex.quote(self._puku_model),
        ]
        if self._bare:
            flags.append("--bare")
        if self._disable_web_search:
            flags.extend(["--disallowedTools", "WebSearch,WebFetch"])
        if self._reasoning_effort:
            flags.extend(["--effort", shlex.quote(self._reasoning_effort)])
        flags.append("--print")

        # Keep instruction off argv and clean up immediately after opening stdin (mirrors claude_code.py)
        instruction_path = f"/tmp/puku-instruction-{uuid.uuid4().hex}.txt"
        await self._upload_config_text(
            environment,
            content=instruction,
            remote_path=instruction_path,
            filename="instruction.txt",
        )
        await self.exec_as_agent(
            environment,
            command=f"mkdir -p {shlex.quote(sessions_dir)} && mkdir -p {shlex.quote(self.environment_logs_dir.as_posix())}",
            env=env,
        )
        await self.exec_as_agent(
            environment,
            command=(
                'export PATH="$HOME/.local/bin:$PATH"; '
                f"{{ rm -f {shlex.quote(instruction_path)} 2>/dev/null; "
                f"puku-cli {' '.join(flags)} 2>&1; }} <{shlex.quote(instruction_path)} "
                f"| tee {shlex.quote(log_path)}"
            ),
            env=env,
        )

    def populate_context_post_run(self, context: AgentContext) -> None:
        log_file = self.logs_dir / "puku-cli.txt"
        if not log_file.exists():
            return
        total_in = 0
        total_out = 0
        total_cache_read = 0
        total_cache_write = 0
        for line in log_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("type") == "result":
                usage = obj.get("usage") or {}
                total_in = max(total_in, int(usage.get("input_tokens") or 0))
                total_out = max(total_out, int(usage.get("output_tokens") or 0))
                total_cache_read = max(total_cache_read, int(usage.get("cache_read_input_tokens") or 0))
                total_cache_write = max(total_cache_write, int(usage.get("cache_creation_input_tokens") or 0))
                # Do NOT populate cost_usd from puku-cli's internal Claude-rate estimate;
                # real Arena billed cost comes from arena_proxy.py JSONL.
        if total_in:
            context.n_input_tokens = total_in
        if total_out:
            context.n_output_tokens = total_out
        if total_cache_read or total_cache_write:
            context.n_cache_tokens = total_cache_read + total_cache_write
