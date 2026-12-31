"""Thin wrapper around Harbor's built-in `OpenCodeV2` agent.

Avoids `git clone` inside `nvm/install.sh` (which fails TLS verification on
minimal Debian `python:*-slim` images when `git` is installed) by passing
`METHOD=script`, matching how Harbor's `pi.py` installs Node 22. Also exposes
typed `OpenCodeV2FixedOptions` kwargs (`context_window`, `max_output_tokens`,
`require_signature`, `openai_compat_reasoning`) to overlay exact model limits
and compatibility metadata onto `opencode.json` without shell-escaping fragility.
"""

from __future__ import annotations

import shlex
from typing import Any

from pydantic import Field

from harbor.agents.installed.opencode_v2 import OpenCodeV2, OpenCodeV2Options
from harbor.environments.base import BaseEnvironment


class OpenCodeV2FixedOptions(OpenCodeV2Options):
    context_window: int | None = Field(
        default=None,
        ge=1,
        description="Optional model limit.context written into opencode.json.",
    )
    max_output_tokens: int | None = Field(
        default=None,
        ge=1,
        description="Optional model limit.output written into opencode.json.",
    )
    require_signature: bool | None = Field(
        default=None,
        description="Optional model compatibility.requireSignature flag.",
    )
    openai_compat_reasoning: bool = Field(
        default=False,
        description=(
            "Set OpenAI-compatible DeepSeek reasoning compatibility fields and "
            "explicit top-level reasoningEffort='max' variant."
        ),
    )


class OpenCodeV2Fixed(OpenCodeV2):
    options_model = OpenCodeV2FixedOptions
    options: OpenCodeV2FixedOptions

    @staticmethod
    def name() -> str:
        return "opencode-v2"

    def _native_config(self) -> dict[str, Any]:
        config = super()._native_config()
        providers = config.get("providers")
        if not isinstance(providers, dict) or not providers:
            return config

        opts = self.options
        needs_overlay = (
            opts.context_window is not None
            or opts.max_output_tokens is not None
            or opts.require_signature is not None
            or opts.openai_compat_reasoning
        )
        if not needs_overlay:
            return config

        for prov_cfg in providers.values():
            if not isinstance(prov_cfg, dict):
                continue
            models = prov_cfg.get("models")
            if not isinstance(models, dict):
                continue
            for model_id, model_cfg in list(models.items()):
                if not isinstance(model_cfg, dict):
                    model_cfg = {}
                    models[model_id] = model_cfg
                if opts.context_window is not None or opts.max_output_tokens is not None:
                    limit = model_cfg.setdefault("limit", {})
                    if not isinstance(limit, dict):
                        limit = {}
                        model_cfg["limit"] = limit
                    if opts.context_window is not None:
                        limit["context"] = opts.context_window
                    if opts.max_output_tokens is not None:
                        limit["output"] = opts.max_output_tokens
                if opts.require_signature is not None:
                    compat = model_cfg.setdefault("compatibility", {})
                    if not isinstance(compat, dict):
                        compat = {}
                        model_cfg["compatibility"] = compat
                    compat["requireSignature"] = opts.require_signature
                if opts.openai_compat_reasoning:
                    compat = model_cfg.setdefault("compatibility", {})
                    if not isinstance(compat, dict):
                        compat = {}
                        model_cfg["compatibility"] = compat
                    compat.update(
                        {
                            "reasoningField": "reasoning_content",
                            "requireReasoning": True,
                            "maxTokensField": "max_tokens",
                            "streamUsage": True,
                        }
                    )
                    variants = model_cfg.setdefault("variants", {})
                    if not isinstance(variants, dict):
                        variants = {}
                        model_cfg["variants"] = variants
                    variants["max"] = {"reasoningEffort": "max"}
        return config

    async def install(self, environment: BaseEnvironment) -> None:
        await self.ensure_system_dependencies(environment, ("coreutils",))
        if await self.is_requested_version_installed(environment):
            return
        await self.ensure_system_dependencies(environment, ("curl", "bash"))
        package = shlex.quote(f"@opencode/cli@{self._version or '2'}")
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
                'npm install --prefix "$HOME/.harbor/agents/opencode-v2" '
                f'--no-audit --no-fund {package} && '
                '"$HOME/.harbor/agents/opencode-v2/node_modules/.bin/opencode" --version'
            ),
        )
