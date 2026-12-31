"""Thin wrapper around Harbor's built-in `DeepSeekHarness` (`@deepseek-ai/dsh`).

Avoids `git clone` inside `nvm/install.sh` (which fails TLS verification on
minimal Debian `python:*-slim` images when `git` is preinstalled) by passing
`METHOD=script`, matching `opencode_v2_fixed.py` and `pi_fixed.py`. Installs
Node.js 24 (required by `@deepseek-ai/dsh@0.3.0-rc.4`).

Also fixes two critical DeepSeek-V4.1-Flash wire bugs in `_build_patch_document`:
1. On `openai-completions`, passing `--model openai/<non-openai-id>` causes
   Harbor to select `provider_key = "openai"`, which silently enables OpenAI-only
   wire defaults (`role: "developer"`, `max_completion_tokens`, `store: false`,
   `requiresReasoningContentOnAssistantMessages: false`). Remap non-OpenAI IDs
   to `harbor-gateway` and inject the non-withheld `COMPLETIONS_COMPAT_GATE`
   flags (`supportsStore: false`, `supportsDeveloperRole: false`,
   `maxTokensField: "max_tokens"`, `requiresReasoningContentOnAssistantMessages: true`,
   `thinkingFormat: "openai"`, `supportsReasoningEffort: true`,
   `supportsUsageInStreaming: true`).
2. On `anthropic-messages` with `provider == "fireworks"`, inject the
   non-withheld `ANTHROPIC_COMPAT_GATE` flags matching `pi-ai`'s `fireworks.json`
   (`allowEmptySignature: true`, `forceAdaptiveThinking: true`,
   `supportsEagerToolInputStreaming: false`, `supportsCacheControlOnTools: false`,
   `supportsLongCacheRetention: false`). Never emits withheld keys
   (`sendSessionAffinityHeaders`, `sessionAffinityFormat`).
"""

from __future__ import annotations

import re
import shlex
from typing import Any

from harbor.agents.installed.deepseek_harness import (
    DeepSeekHarness,
    _DSH_NODE_MAJOR,
    _DSH_PACKAGE,
    _NODE_MUSL_PREFIX,
)
from harbor.environments.base import BaseEnvironment

_DSH_FIREWORKS_ANTHROPIC_COMPAT: dict[str, bool] = {
    "allowEmptySignature": True,
    "forceAdaptiveThinking": True,
    "supportsEagerToolInputStreaming": False,
    "supportsCacheControlOnTools": False,
    "supportsLongCacheRetention": False,
}

_DSH_NON_OPENAI_COMPLETIONS_COMPAT: dict[str, Any] = {
    "supportsStore": False,
    "supportsDeveloperRole": False,
    "supportsReasoningEffort": True,
    "supportsUsageInStreaming": True,
    "maxTokensField": "max_tokens",
    "requiresReasoningContentOnAssistantMessages": True,
    "thinkingFormat": "openai",
}


class DeepSeekHarnessFixed(DeepSeekHarness):
    @staticmethod
    def name() -> str:
        return DeepSeekHarness.name()

    def _build_patch_document(
        self,
        *,
        model_id: str,
        base_url: str,
        wire_protocol: str,
        provider: str | None = None,
    ) -> list[dict[str, Any]]:
        eff_model_id = str(model_id)
        is_non_openai = not re.match(r"^(gpt|codex|o[0-9])", eff_model_id)
        eff_provider = provider
        if wire_protocol == "openai-completions" and provider == "openai" and is_non_openai:
            # Force Harbor to use custom `harbor-gateway` key instead of `openai`
            # so pi-ai does not activate OpenAI-only developer-role / max_completion_tokens behavior.
            eff_provider = None
        elif wire_protocol == "anthropic-messages" and "deepseek" in eff_model_id.lower():
            # LiteLLM does not recognize the `fireworks/` prefix, so Harbor passes
            # `provider=None` and leaves `fireworks/...` attached. Normalize to
            # Fireworks' catalog provider + model ID so dsh inherits adaptive max thinking.
            if eff_model_id.startswith("fireworks/"):
                eff_model_id = eff_model_id[len("fireworks/"):]
            if eff_model_id == "deepseek-v4p1-flash-1214":
                eff_model_id = "accounts/fireworks/models/deepseek-v4p1-flash-1214"
            eff_provider = "fireworks"

        patches = super()._build_patch_document(
            model_id=eff_model_id,
            base_url=base_url,
            wire_protocol=wire_protocol,
            provider=eff_provider,
        )

        # Find `llm-pi-ai` provider model entry and merge offered compat flags
        for patch in patches:
            if patch.get("id") != "llm-pi-ai":
                continue
            providers = (patch.get("config") or {}).get("providers") or {}
            for pkey, pcfg in providers.items():
                if not isinstance(pcfg, dict):
                    continue
                for m in pcfg.get("models") or []:
                    if not isinstance(m, dict):
                        continue
                    compat = dict(m.get("compat") or {})
                    mid = str(m.get("id", ""))
                    if (
                        wire_protocol == "anthropic-messages"
                        and pkey in ("fireworks", "harbor-gateway")
                        and "deepseek" in mid.lower()
                    ):
                        for k, v in _DSH_FIREWORKS_ANTHROPIC_COMPAT.items():
                            compat.setdefault(k, v)
                        m["compat"] = compat
                    elif wire_protocol == "openai-completions" and pkey == "harbor-gateway" and is_non_openai:
                        for k, v in _DSH_NON_OPENAI_COMPLETIONS_COMPAT.items():
                            compat.setdefault(k, v)
                        m["compat"] = compat
        return patches

    async def install(self, environment: BaseEnvironment) -> None:
        if await self.is_requested_version_installed(environment):
            return
        await self.ensure_system_dependencies(environment, ("curl", "bash"))
        await self.exec_as_root(
            environment,
            command=(
                "if command -v apk >/dev/null 2>&1; then "
                "apk add --no-cache libgcc libstdc++ ca-certificates && "
                "if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then "
                "apk_node=$({ apk search --no-cache -x nodejs 2>/dev/null || true; } | "
                "awk -F- '!found && /^nodejs-[0-9]+\\.[0-9]+\\./ { print $2; found=1 }'); "
                'if [ -n "$apk_node" ] && node_ver_ok="$(printf \'%s\\n\' "$apk_node" | '
                "awk -F. '$1 > 24 || ($1 == 24 && $2 >= 9) { print 1 }')\" && "
                '[ "$node_ver_ok" = "1" ]; then '
                "apk add --no-cache nodejs npm; "
                "fi; "
                "fi; "
                "fi"
            ),
        )
        version_spec = (
            f"@{self._version}"
            if self._version is not None and self._version != ""
            else "@latest"
        )
        package_spec = shlex.quote(f"{_DSH_PACKAGE}{version_spec}")
        await self.exec_as_agent(
            environment,
            command=(
                "set -euo pipefail; "
                "if [ -f /etc/alpine-release ] || "
                "{ command -v ldd >/dev/null 2>&1 && "
                "{ ldd --version 2>&1 || true; } | grep -qi musl; }; then "
                '[ ! -d "$HOME/.local/node/bin" ] || '
                'export PATH="$HOME/.local/node/bin:$PATH"; '
                f"{self._musl_node_install_snippet()}; "
                f'mkdir -p "{_NODE_MUSL_PREFIX}"; '
                f'npm install -g --prefix "{_NODE_MUSL_PREFIX}" '
                f"--ignore-scripts --no-audit --no-fund {package_spec}; "
                f'export PATH="{_NODE_MUSL_PREFIX}/bin:$PATH"; '
                "else "
                "curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.2/install.sh "
                "| env -u NODE_VERSION METHOD=script bash && "
                'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && '
                f"nvm install {_DSH_NODE_MAJOR} && nvm alias default {_DSH_NODE_MAJOR} && npm -v && "
                f"npm install -g --no-audit --no-fund {package_spec}; "
                "fi; "
                "dsh --version"
            ),
        )
