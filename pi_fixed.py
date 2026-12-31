"""Thin wrapper around Harbor's built-in `Pi` agent.

Fixes container-compatibility issues and injects full DeepSeek-V4.1-Flash /
Fireworks / Arena gateway metadata without changing Pi's prompts, tools, or flags:
1. Avoids `git clone` inside `nvm/install.sh` (which fails TLS verification on
   task images that have `git` preinstalled) by passing `METHOD=script`.
2. Fixes `chmod 600 /tmp/harbor-pi-agent/models.json` failing with EPERM on
   tasks whose Dockerfile sets a non-root `USER` (Harbor uploads config files
   as root via `docker cp`, so the agent user cannot `chmod` them).
3. Injects full DeepSeek-V4.1-Flash `thinkingLevelMap` and exact wire-specific
   `compat` flags matching `@earendil-works/pi-ai@1.11.0`'s `fireworks.json`
   (for `anthropic-messages`) and DeepSeek/Arena `openai-completions` specs,
   plus `X-Arena-Thinking-Prefix-Mismatch: drop_block`.
"""

from __future__ import annotations

import json
import re
import shlex
from typing import Any

from harbor.agents.installed.pi import (
    Pi,
    _CUSTOM_PROVIDER,
    _MODELS_FILENAME,
    _PI_MCP_ADAPTER_PACKAGE,
    _REMOTE_PI_CONFIG_DIR,
    _REMOTE_PI_MCP_ADAPTER_DIR,
)
from harbor.environments.base import BaseEnvironment

_DEEPSEEK_THINKING_LEVEL_MAP: dict[str, str | None] = {
    "off": "none",
    "minimal": None,
    "low": "low",
    "medium": None,
    "high": "high",
    "xhigh": None,
    "max": "max",
}

_FIREWORKS_ANTHROPIC_COMPAT: dict[str, bool] = {
    "allowEmptySignature": True,
    "forceAdaptiveThinking": True,
    "sendSessionAffinityHeaders": True,
    "supportsEagerToolInputStreaming": False,
    "supportsCacheControlOnTools": False,
    "supportsLongCacheRetention": False,
}

_NON_OPENAI_COMPLETIONS_COMPAT: dict[str, Any] = {
    "supportsStore": False,
    "supportsDeveloperRole": False,
    "supportsReasoningEffort": True,
    "supportsUsageInStreaming": True,
    "maxTokensField": "max_tokens",
    "requiresReasoningContentOnAssistantMessages": True,
    "thinkingFormat": "openai",
    "sendSessionAffinityHeaders": True,
}


class PiFixed(Pi):
    @staticmethod
    def name() -> str:
        return "pi"

    async def install(self, environment: BaseEnvironment) -> None:
        install_version = self._version
        await self.ensure_system_dependencies(environment, ("curl", "bash"))
        version_spec = f"@{install_version}" if install_version else "@latest"
        package_name = self._package_name()
        mcp_install = ""
        if self.mcp_servers:
            mcp_install = (
                " && npm install --prefix "
                f"{shlex.quote(_REMOTE_PI_MCP_ADAPTER_DIR.as_posix())} "
                f"--ignore-scripts {_PI_MCP_ADAPTER_PACKAGE}"
            )
        await self.exec_as_agent(
            environment,
            command=(
                "set -euo pipefail; "
                "if ldd --version 2>&1 | grep -qi musl || [ -f /etc/alpine-release ]; then "
                "node --version && npm --version; "
                "else "
                "curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.2/install.sh "
                "| env -u NODE_VERSION METHOD=script bash && "
                'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && '
                "nvm install 22 && nvm alias default 22 && npm -v; "
                "fi && "
                f"npm install -g --ignore-scripts {package_name}{version_spec}"
                f"{mcp_install} && "
                "pi --version"
            ),
        )

    def _build_custom_models_json(
        self,
        access: Any,
        model_id: str,
    ) -> dict[str, Any] | None:
        cfg = super()._build_custom_models_json(access, model_id)
        if cfg is None:
            return None
        provider = cfg.get("providers", {}).get(_CUSTOM_PROVIDER)
        if isinstance(provider, dict):
            hdrs = provider.setdefault("headers", {})
            hdrs.setdefault("X-Arena-Thinking-Prefix-Mismatch", "drop_block")
            api = provider.get("api")
            for m in provider.get("models", []):
                if not isinstance(m, dict):
                    continue
                if m.get("reasoning"):
                    m["thinkingLevelMap"] = dict(_DEEPSEEK_THINKING_LEVEL_MAP)
                compat = m.setdefault("compat", {})
                if api == "anthropic-messages":
                    for k, v in _FIREWORKS_ANTHROPIC_COMPAT.items():
                        compat.setdefault(k, v)
                elif api == "openai-completions" and not re.match(
                    r"^(gpt|codex|o[0-9])", str(m.get("id", ""))
                ):
                    for k, v in _NON_OPENAI_COMPLETIONS_COMPAT.items():
                        compat.setdefault(k, v)
                else:
                    compat.setdefault("sendSessionAffinityHeaders", True)
        return cfg

    async def _write_custom_models_json(
        self,
        environment: BaseEnvironment,
        models_json: dict[str, Any],
    ) -> None:
        await self._ensure_config_dir(environment)
        config_dir = _REMOTE_PI_CONFIG_DIR.as_posix()
        models_path = (_REMOTE_PI_CONFIG_DIR / _MODELS_FILENAME).as_posix()
        await self._upload_config_text(
            environment,
            content=json.dumps(models_json, indent=2) + "\n",
            remote_path=models_path,
            filename=_MODELS_FILENAME,
        )
        await self.exec_as_root(
            environment,
            command=(
                f'owner="$(stat -c %u:%g {shlex.quote(config_dir)})" && '
                f'chown "$owner" {shlex.quote(models_path)} && '
                f"chmod 600 {shlex.quote(models_path)}"
            ),
        )
