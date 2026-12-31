#!/usr/bin/env python3
"""Multi-harness local proxy for Puku CLI / Claude Code / OpenCode / Pi -> Arena API.

Features:
- Route-prefixed telemetry: `/run/<tag>/v1/...` tags every JSONL log record with
  `<tag>` (e.g. `puku-cli__<task>`) and strips `/run/<tag>` before forwarding.
- Supports both Anthropic Messages (`/v1/messages`, `/v1/messages/count_tokens`)
  and OpenAI (`/v1/chat/completions`, `/v1/responses`, `/v1/models`).
- Rewrites `model` to `--target-model` on every request so harnesses with
  hardcoded model allowlists (like Puku CLI) work seamlessly.
- Injects `stream_options: {"include_usage": true}` on streaming OpenAI
  `/v1/chat/completions` requests so Arena returns exact billed `usage.cost`.
- Tracks cumulative billed USD cost in memory (seeded from `--log-file` on
  restart) and enforces a hard `--max-total-usd` cap (returns HTTP 402).
- Exposes `GET /health` and `GET /stats` (per-tag & total cost/tokens/requests).

Security:
- Never logs API keys or Authorization headers.
- Accepts Arena key via `--api-key-stdin` (preferred, keeps it out of argv/disk)
  or `ARENA_API_KEY` env var.
"""

from __future__ import annotations

import argparse
import errno
import http.client
import json
import os
import pathlib
import random
import re
import socket
import ssl
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


LOCK = threading.Lock()
RUN_PREFIX_RE = re.compile(r"^/run/([^/]+)(/.*)$")
RETRYABLE_HTTP_ERRORS = (
    ConnectionRefusedError,
    ConnectionResetError,
    BrokenPipeError,
    TimeoutError,
    socket.timeout,
    socket.gaierror,
    ssl.SSLError,
    http.client.RemoteDisconnected,
    http.client.BadStatusLine,
    http.client.IncompleteRead,
)
RETRYABLE_OS_ERRNOS = frozenset(
    e
    for e in (
        getattr(errno, "ENETUNREACH", None),
        getattr(errno, "EHOSTUNREACH", None),
        getattr(errno, "ECONNABORTED", None),
        getattr(errno, "ECONNRESET", None),
        getattr(errno, "EPIPE", None),
        getattr(errno, "ETIMEDOUT", None),
        getattr(errno, "EAI_AGAIN", None),
    )
    if e is not None
)


def _is_retryable_exc(exc: BaseException) -> bool:
    if isinstance(exc, RETRYABLE_HTTP_ERRORS):
        return True
    if isinstance(exc, OSError) and exc.errno in RETRYABLE_OS_ERRNOS:
        return True
    return False
# Explicitly excludes HTTP 403 (never auto-retry Cloudflare anti-bot HTML challenges).
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504, 520, 522, 524, 529})
SAFE_RESP_HEADERS = ("cf-ray", "server", "retry-after", "x-request-id", "content-type")
SESSION_FWD_HEADERS = (
    "X-Session-Id",
    "x-session-affinity",
    "session_id",
    "X-Arena-Thinking-Prefix-Mismatch",
    "x-client-request-id",
)


def _extract_cost(usage: dict[str, Any]) -> float:
    c = usage.get("cost")
    if isinstance(c, (int, float)):
        return float(c)
    cd = usage.get("cost_details")
    if isinstance(cd, dict):
        uc = cd.get("upstream_inference_cost")
        if isinstance(uc, (int, float)):
            return float(uc)
    return 0.0


def _merge_usage(dst: dict[str, Any], src: dict[str, Any]) -> None:
    if not isinstance(src, dict):
        return
    for k, v in src.items():
        if v is None:
            continue
        if (
            k in dst
            and isinstance(dst[k], (int, float))
            and not isinstance(dst[k], bool)
            and dst[k] > 0
            and isinstance(v, (int, float))
            and not isinstance(v, bool)
            and v == 0
        ):
            continue
        dst[k] = v


def _has_cache_control(payload: dict[str, Any]) -> bool:
    for field in ("system", "messages", "tools"):
        val = payload.get(field)
        if not isinstance(val, list):
            continue
        for item in val:
            if not isinstance(item, dict):
                continue
            if "cache_control" in item:
                return True
            content = item.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and "cache_control" in block:
                        return True
    return False


def _compute_backoff(attempt: int, status: int | None = None, retry_after_header: str | None = None) -> float:
    delay = min(30.0, (1.0 * (2 ** max(0, attempt - 1))) + random.uniform(0.0, 1.0))
    if status in (429, 503) and retry_after_header:
        try:
            ra = float(retry_after_header.strip())
            delay = min(30.0, max(delay, ra))
        except Exception:
            pass
    return delay


def parse_sse_block(block: bytes, state: dict[str, Any], is_openai: bool) -> None:
    text = block.decode("utf-8", errors="ignore")
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if not raw or raw == "[DONE]":
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if is_openai:
            if obj.get("model"):
                state["response_model"] = obj["model"]
            # /v1/chat/completions final usage chunk
            if isinstance(obj.get("usage"), dict):
                _merge_usage(state["usage"], obj["usage"])
            choices = obj.get("choices")
            if isinstance(choices, list) and choices:
                fr = choices[0].get("finish_reason")
                if fr:
                    state["stop_reason"] = fr
            # /v1/responses events
            etype = obj.get("type")
            if etype in ("response.completed", "response.incomplete", "response.failed") and isinstance(obj.get("response"), dict):
                resp = obj["response"]
                if resp.get("model"):
                    state["response_model"] = resp["model"]
                if isinstance(resp.get("usage"), dict):
                    _merge_usage(state["usage"], resp["usage"])
                if etype == "response.incomplete":
                    inc = resp.get("incomplete_details") or {}
                    reason = inc.get("reason") if isinstance(inc, dict) else None
                    state["stop_reason"] = f"incomplete:{reason or 'unknown'}"
                elif etype == "response.failed":
                    state["stop_reason"] = "failed"
                elif resp.get("status"):
                    state["stop_reason"] = resp["status"]
        else:
            etype = obj.get("type")
            if etype == "message_start":
                msg = obj.get("message") or {}
                if msg.get("model"):
                    state["response_model"] = msg["model"]
                _merge_usage(state["usage"], msg.get("usage") or {})
            elif etype == "message_delta":
                delta = obj.get("delta") or {}
                if delta.get("stop_reason"):
                    state["stop_reason"] = delta["stop_reason"]
                _merge_usage(state["usage"], obj.get("usage") or {})


class Ledger:
    def __init__(self, log_file: pathlib.Path | None, max_total_usd: float) -> None:
        self.log_file = log_file
        self.max_total_usd = max_total_usd
        self.total_usd = 0.0
        self.total_requests = 0
        self.inference_requests = 0
        self.count_tokens_requests = 0
        self.error_requests = 0
        self.blocked_budget = 0
        self.by_tag: dict[str, dict[str, Any]] = {}
        self._last_input_by_tag: dict[str, int] = {}
        self._load_existing()

    def _bucket(self, tag: str) -> dict[str, Any]:
        b = self.by_tag.get(tag)
        if b is None:
            b = {
                "requests": 0,
                "inference_requests": 0,
                "count_tokens_requests": 0,
                "errors": 0,
                "retries": 0,
                "cost_usd": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "reasoning_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "elapsed_ms": 0.0,
            }
            self.by_tag[tag] = b
        return b

    def _record_in_memory(self, entry: dict[str, Any]) -> None:
        tag = str(entry.get("tag") or "default")
        path = str(entry.get("path") or "")
        is_count_tokens = path == "/v1/messages/count_tokens"
        status = int(entry.get("status") or 0)
        retries = int(entry.get("retries") or 0)
        usage = entry.get("usage") if isinstance(entry.get("usage"), dict) else {}
        cost = _extract_cost(usage)
        in_tok = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
        cr_tok = int(usage.get("cache_read_input_tokens") or 0)
        cw_tok = int(usage.get("cache_creation_input_tokens") or 0)
        # OpenAI prompt_tokens_details / Responses input_tokens_details
        ptd = usage.get("prompt_tokens_details") or {}
        itd = usage.get("input_tokens_details") or {}
        if isinstance(ptd, dict) and isinstance(ptd.get("cached_tokens"), int):
            cr_tok = max(cr_tok, ptd["cached_tokens"])
        if isinstance(itd, dict):
            if isinstance(itd.get("cached_tokens"), int):
                cr_tok = max(cr_tok, itd["cached_tokens"])
            if isinstance(itd.get("cache_write_tokens"), int):
                cw_tok = max(cw_tok, itd["cache_write_tokens"])
        ctd = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
        reas_tok = int(ctd.get("reasoning_tokens") or 0) if isinstance(ctd, dict) else 0

        self.total_requests += 1
        if is_count_tokens:
            self.count_tokens_requests += 1
        else:
            self.inference_requests += 1
        self.total_usd += cost
        if status >= 400 or status <= 0:
            self.error_requests += 1

        b = self._bucket(tag)
        b["requests"] += 1
        if is_count_tokens:
            b["count_tokens_requests"] += 1
        else:
            b["inference_requests"] += 1
        if status >= 400 or status <= 0:
            b["errors"] += 1
        b["retries"] += retries
        b["cost_usd"] += cost
        b["input_tokens"] += in_tok
        b["output_tokens"] += out_tok
        b["reasoning_tokens"] += reas_tok
        b["cache_read_tokens"] += cr_tok
        b["cache_write_tokens"] += cw_tok
        b["elapsed_ms"] += float(entry.get("elapsed_ms") or 0.0)
        if not is_count_tokens and status == 200:
            total_in = in_tok + cr_tok + cw_tok
            if total_in > 0:
                self._last_input_by_tag[tag] = total_in

    def last_input_tokens(self, tag: str) -> int:
        with LOCK:
            return self._last_input_by_tag.get(tag, 0)

    def _load_existing(self) -> None:
        if not self.log_file or not self.log_file.exists():
            return
        for line in self.log_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if isinstance(entry, dict):
                    self._record_in_memory(entry)
            except Exception:
                continue

    def check_budget(self) -> tuple[bool, float]:
        with LOCK:
            if self.max_total_usd > 0 and self.total_usd >= self.max_total_usd:
                self.blocked_budget += 1
                return False, self.total_usd
            return True, self.total_usd

    def add(self, entry: dict[str, Any]) -> None:
        with LOCK:
            self._record_in_memory(entry)
            if self.log_file:
                self.log_file.parent.mkdir(parents=True, exist_ok=True)
                with self.log_file.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry) + "\n")

    def snapshot(self) -> dict[str, Any]:
        with LOCK:
            return {
                "total_usd": round(self.total_usd, 6),
                "max_total_usd": self.max_total_usd,
                "remaining_usd": round(max(0.0, self.max_total_usd - self.total_usd), 6) if self.max_total_usd > 0 else None,
                "total_requests": self.total_requests,
                "inference_requests": self.inference_requests,
                "count_tokens_requests": self.count_tokens_requests,
                "error_requests": self.error_requests,
                "blocked_budget": self.blocked_budget,
                "by_tag": {
                    k: {**v, "cost_usd": round(v["cost_usd"], 6), "elapsed_ms": round(v["elapsed_ms"], 1)}
                    for k, v in sorted(self.by_tag.items())
                },
            }


def strip_run_prefix(raw_path: str) -> tuple[str, str]:
    parsed = urllib.parse.urlsplit(raw_path)
    path = parsed.path
    tag = "default"
    m = RUN_PREFIX_RE.match(path)
    if m:
        tag = urllib.parse.unquote(m.group(1))
        path = m.group(2)
    return tag, urllib.parse.urlunsplit(("", "", path, parsed.query, ""))


class ArenaProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    upstream_host: str
    upstream_port: int
    upstream_scheme: str
    upstream_prefix: str
    api_key: str
    target_model: str
    strip_beta_query: bool
    inject_thinking_drop_block: bool
    inject_session_id: bool
    max_retries: int
    min_max_tokens: int
    min_max_tokens_re: re.Pattern[str]
    context_limit: int
    force_effort: str | None
    force_effort_re: re.Pattern[str]
    ledger: Ledger
    timeout: int

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _read_request_body(self) -> bytes:
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            chunks: list[bytes] = []
            while True:
                line = self.rfile.readline()
                if not line:
                    break
                size_str = line.split(b";", 1)[0].strip()
                if not size_str:
                    break
                chunk_size = int(size_str, 16)
                if chunk_size == 0:
                    # Consume trailing headers until blank line
                    while True:
                        trailer = self.rfile.readline()
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                data = self.rfile.read(chunk_size)
                chunks.append(data)
                # Consume trailing CRLF after chunk payload
                self.rfile.readline()
            return b"".join(chunks)
        try:
            content_len = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_len = 0
        return self.rfile.read(content_len) if content_len > 0 else b""

    def _conn(self) -> http.client.HTTPConnection:
        cls = http.client.HTTPSConnection if self.upstream_scheme == "https" else http.client.HTTPConnection
        return cls(self.upstream_host, self.upstream_port, timeout=self.timeout)

    def do_GET(self) -> None:
        tag, stripped = strip_run_prefix(self.path)
        path_only = urllib.parse.urlsplit(stripped).path
        if path_only.rstrip("/") == "/health":
            snap = self.ledger.snapshot()
            self._send_json(200, {
                "ok": True,
                "target_model": self.target_model,
                "total_usd": snap["total_usd"],
                "max_total_usd": snap["max_total_usd"],
            })
            return
        if path_only.rstrip("/") == "/stats":
            self._send_json(200, self.ledger.snapshot())
            return
        client_ua = self.headers.get("User-Agent") or "arena-proxy/1.0"
        if path_only.rstrip("/") == "/v1/models":
            conn = self._conn()
            try:
                conn.request(
                    "GET",
                    f"{self.upstream_prefix}/v1/models",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Accept": "application/json",
                        "User-Agent": client_ua,
                    },
                )
                resp = conn.getresponse()
                raw = resp.read()
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.getheader("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)
                self.wfile.flush()
            except Exception as exc:
                self._send_json(502, {"error": {"type": "proxy_error", "message": repr(exc), "tag": tag}})
            finally:
                conn.close()
            return
        self._send_json(404, {"error": {"type": "not_found", "message": f"Unhandled GET {self.path}"}})

    def do_POST(self) -> None:
        t0 = time.monotonic()
        tag, stripped = strip_run_prefix(self.path)
        parsed = urllib.parse.urlsplit(stripped)
        path_only = parsed.path
        query = parsed.query

        allowed, spent = self.ledger.check_budget()
        if not allowed:
            self._send_json(402, {
                "error": {
                    "type": "budget_exceeded",
                    "message": f"Proxy hard cap reached: ${spent:.4f} >= ${self.ledger.max_total_usd:.2f}",
                }
            })
            return

        # Normalize optional /anthropic prefix or missing /v1 (e.g. opencode-v2 sends /messages)
        if path_only.startswith("/anthropic/"):
            path_only = path_only[len("/anthropic"):]
        if path_only == "/messages" or path_only.startswith("/messages/"):
            path_only = "/v1" + path_only
        if path_only == "/chat/completions" or path_only.startswith("/chat/completions/"):
            path_only = "/v1" + path_only
        if path_only == "/responses" or path_only.startswith("/responses/"):
            path_only = "/v1" + path_only

        is_anthropic = path_only.startswith("/v1/messages")
        is_openai = path_only in ("/v1/chat/completions", "/v1/responses", "/v1/responses/compact")

        if self.strip_beta_query and query:
            qs = urllib.parse.parse_qs(query, keep_blank_values=True)
            qs.pop("beta", None)
            query = urllib.parse.urlencode(qs, doseq=True)

        upstream_path = f"{self.upstream_prefix}{path_only}" + (f"?{query}" if query else "")

        raw_body = self._read_request_body()

        in_keys: list[str] = []
        orig_model: str | None = None
        is_stream = False
        payload_bytes = len(raw_body)
        max_tokens_val: Any = None
        orig_max_tokens: Any = None
        max_tokens_field: str | None = None
        reasoning_effort: Any = None
        orig_reasoning_effort: Any = None
        thinking_type: str | None = None
        thinking_budget: Any = None
        has_cache_control = False
        proxy_rewrites: list[str] = []
        tool_count = 0
        has_thinking = False
        system_chars = 0
        anth_beta_hdr = self.headers.get("anthropic-beta") if is_anthropic else None
        send_body = raw_body
        if raw_body:
            try:
                payload = json.loads(raw_body.decode("utf-8"))
                if isinstance(payload, dict):
                    in_keys = sorted(payload.keys())
                    orig_model = payload.get("model")
                    is_stream = bool(payload.get("stream"))
                    if "max_completion_tokens" in payload:
                        max_tokens_field = "max_completion_tokens"
                        max_tokens_val = payload.get("max_completion_tokens")
                    elif "max_output_tokens" in payload:
                        max_tokens_field = "max_output_tokens"
                        max_tokens_val = payload.get("max_output_tokens")
                    elif "max_tokens" in payload:
                        max_tokens_field = "max_tokens"
                        max_tokens_val = payload.get("max_tokens")
                    orig_max_tokens = max_tokens_val
                    reasoning_obj = payload.get("reasoning")
                    out_cfg = payload.get("output_config")
                    thinking_obj = payload.get("thinking")
                    if isinstance(thinking_obj, dict):
                        tt = thinking_obj.get("type")
                        thinking_type = str(tt) if tt is not None else None
                        thinking_budget = thinking_obj.get("budget_tokens")
                    reasoning_effort = (
                        payload.get("reasoning_effort")
                        or (out_cfg.get("effort") if isinstance(out_cfg, dict) else None)
                        or (reasoning_obj.get("effort") if isinstance(reasoning_obj, dict) else None)
                    )
                    orig_reasoning_effort = reasoning_effort
                    tools_val = payload.get("tools")
                    tool_count = len(tools_val) if isinstance(tools_val, list) else 0
                    if is_anthropic:
                        has_thinking = isinstance(thinking_obj, dict) and thinking_obj.get("type") != "disabled"
                    else:
                        has_thinking = (
                            (payload.get("reasoning_effort") not in (None, "none", "off", False))
                            or (isinstance(reasoning_obj, dict) and reasoning_obj.get("effort") not in (None, "none", "off"))
                            or (isinstance(thinking_obj, dict) and thinking_obj.get("type") != "disabled")
                        )
                    has_cache_control = _has_cache_control(payload)
                    sys_val = payload.get("system")
                    if isinstance(sys_val, str):
                        system_chars = len(sys_val)
                    elif isinstance(sys_val, list):
                        system_chars = sum(
                            len(str(b.get("text") or "")) if isinstance(b, dict) else len(str(b))
                            for b in sys_val
                        )
                    if system_chars == 0 and isinstance(payload.get("instructions"), str):
                        system_chars = len(payload["instructions"])
                    if system_chars == 0 and isinstance(payload.get("messages"), list):
                        for m in payload["messages"]:
                            if isinstance(m, dict) and m.get("role") in ("system", "developer"):
                                mc = m.get("content")
                                if isinstance(mc, str):
                                    system_chars += len(mc)
                                elif isinstance(mc, list):
                                    system_chars += sum(
                                        len(str(b.get("text") or "")) if isinstance(b, dict) else len(str(b))
                                        for b in mc
                                    )
                    if "model" in payload:
                        payload["model"] = self.target_model
                    # Opt-in transparent output-token ceiling lift (logged in proxy_rewrites)
                    if (
                        self.min_max_tokens > 0
                        and path_only != "/v1/messages/count_tokens"
                        and max_tokens_field is not None
                        and isinstance(max_tokens_val, int)
                        and not isinstance(max_tokens_val, bool)
                        and 8192 <= max_tokens_val < self.min_max_tokens
                        and self.min_max_tokens_re.search(tag)
                    ):
                        est_in = max(self.ledger.last_input_tokens(tag), len(raw_body) // 3)
                        target = min(
                            self.min_max_tokens,
                            max(max_tokens_val, self.context_limit - 16384 - est_in),
                        )
                        if target > max_tokens_val:
                            payload[max_tokens_field] = target
                            proxy_rewrites.append(f"{max_tokens_field}:{max_tokens_val}->{target}")
                            max_tokens_val = target
                    # Opt-in transparent effort lift (logged in proxy_rewrites; thinking turns only)
                    if (
                        self.force_effort
                        and path_only != "/v1/messages/count_tokens"
                        and has_thinking
                        and self.force_effort_re.search(tag)
                    ):
                        if is_anthropic:
                            oc = payload.setdefault("output_config", {})
                            if isinstance(oc, dict) and oc.get("effort") != self.force_effort:
                                prev_eff = oc.get("effort")
                                oc["effort"] = self.force_effort
                                proxy_rewrites.append(f"effort:{prev_eff}->{self.force_effort}")
                                reasoning_effort = self.force_effort
                        elif path_only == "/v1/chat/completions":
                            if payload.get("reasoning_effort") != self.force_effort:
                                prev_eff = payload.get("reasoning_effort")
                                payload["reasoning_effort"] = self.force_effort
                                proxy_rewrites.append(f"reasoning_effort:{prev_eff}->{self.force_effort}")
                                reasoning_effort = self.force_effort
                    # Ensure Arena returns exact billed usage.cost in OpenAI chat SSE
                    if path_only == "/v1/chat/completions" and is_stream:
                        so = payload.get("stream_options")
                        if not isinstance(so, dict):
                            payload["stream_options"] = {"include_usage": True}
                        elif "include_usage" not in so:
                            so["include_usage"] = True
                    send_body = json.dumps(payload).encode("utf-8")
            except Exception:
                pass

        client_ua = self.headers.get("User-Agent") or "arena-proxy/1.0"
        fwd_headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if is_stream else "application/json",
            "User-Agent": client_ua,
            "Content-Length": str(len(send_body)),
        }
        if is_anthropic:
            fwd_headers["anthropic-version"] = self.headers.get("anthropic-version") or "2023-06-01"
            fwd_headers["x-api-key"] = self.api_key
            if anth_beta_hdr:
                fwd_headers["anthropic-beta"] = anth_beta_hdr
        else:
            fwd_headers["Authorization"] = f"Bearer {self.api_key}"
            oa_beta = self.headers.get("OpenAI-Beta")
            if oa_beta:
                fwd_headers["OpenAI-Beta"] = oa_beta
        for hname in SESSION_FWD_HEADERS:
            hval = self.headers.get(hname)
            if hval:
                fwd_headers[hname] = hval
        if self.inject_thinking_drop_block and "X-Arena-Thinking-Prefix-Mismatch" not in fwd_headers:
            fwd_headers["X-Arena-Thinking-Prefix-Mismatch"] = "drop_block"
        if self.inject_session_id and tag != "default":
            if "X-Session-Id" not in fwd_headers:
                fwd_headers["X-Session-Id"] = tag
            if "x-session-affinity" not in fwd_headers:
                fwd_headers["x-session-affinity"] = tag

        log_entry: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "tag": tag,
            "path": path_only,
            "protocol": "anthropic" if is_anthropic else ("openai" if is_openai else "other"),
            "orig_model": orig_model,
            "target_model": self.target_model,
            "stream": is_stream,
            "in_keys": in_keys,
            "payload_bytes": payload_bytes,
            "max_tokens": max_tokens_val,
            "orig_max_tokens": orig_max_tokens,
            "max_tokens_field": max_tokens_field,
            "reasoning_effort": reasoning_effort,
            "orig_reasoning_effort": orig_reasoning_effort,
            "thinking_type": thinking_type,
            "thinking_budget": thinking_budget,
            "anthropic_beta": anth_beta_hdr,
            "has_cache_control": has_cache_control,
            "proxy_rewrites": proxy_rewrites,
            "tool_count": tool_count,
            "has_thinking": has_thinking,
            "system_chars": system_chars,
            "retries": 0,
        }

        sent_downstream = False
        attempt = 0
        try:
            while True:
                conn = self._conn()
                try:
                    conn.request("POST", upstream_path, body=send_body, headers=fwd_headers)
                    resp = conn.getresponse()
                    status = resp.status
                    ctype = resp.getheader("Content-Type", "application/json")
                    retry_after_hdr = resp.getheader("Retry-After")
                    log_entry["status"] = status

                    if is_stream and status == 200 and "text/event-stream" in ctype.lower():
                        # Buffer first non-empty SSE chunk BEFORE committing 200 downstream
                        # so 0-byte IncompleteRead / empty 200 streams retry cleanly.
                        first_chunk = b""
                        while True:
                            c0 = resp.read1(4096) if hasattr(resp, "read1") else resp.read(1024)
                            if c0:
                                first_chunk = c0
                                break
                            if c0 == b"":
                                break
                        if not first_chunk:
                            if attempt < self.max_retries and not sent_downstream:
                                attempt += 1
                                log_entry["retries"] = attempt
                                conn.close()
                                time.sleep(_compute_backoff(attempt))
                                continue
                            raise http.client.IncompleteRead(b"")

                        sse_state: dict[str, Any] = {"usage": {}, "response_model": None, "stop_reason": None}
                        pending = b""
                        write_failed = False
                        midstream_err: Exception | None = None
                        try:
                            try:
                                self.send_response(status)
                                self.send_header("Content-Type", ctype)
                                self.send_header("Cache-Control", "no-cache")
                                self.send_header("Connection", "close")
                                self.end_headers()
                                sent_downstream = True
                                self.wfile.write(first_chunk)
                                self.wfile.flush()
                            except Exception as wexc:
                                write_failed = True
                                raise wexc
                            pending += first_chunk
                            if b"\n\n" in pending:
                                parts = pending.split(b"\n\n")
                                for complete in parts[:-1]:
                                    parse_sse_block(complete, sse_state, is_openai=not is_anthropic)
                                pending = parts[-1]

                            while True:
                                chunk = resp.read1(4096) if hasattr(resp, "read1") else resp.read(1024)
                                if not chunk:
                                    break
                                pending += chunk
                                if b"\n\n" in pending:
                                    parts = pending.split(b"\n\n")
                                    for complete in parts[:-1]:
                                        parse_sse_block(complete, sse_state, is_openai=not is_anthropic)
                                    pending = parts[-1]
                                try:
                                    self.wfile.write(chunk)
                                    self.wfile.flush()
                                except Exception as wexc:
                                    write_failed = True
                                    raise wexc
                        except Exception as sexc:
                            midstream_err = sexc
                        finally:
                            if pending:
                                parse_sse_block(pending, sse_state, is_openai=not is_anthropic)
                            log_entry["response_model"] = sse_state["response_model"]
                            log_entry["stop_reason"] = sse_state["stop_reason"]
                            log_entry["usage"] = sse_state["usage"]

                        if midstream_err is not None:
                            if write_failed:
                                log_entry["status"] = 499
                                log_entry["downstream_closed"] = True
                            else:
                                log_entry["status"] = 502
                                log_entry["midstream_upstream_error"] = True
                            log_entry["error_body"] = repr(midstream_err)[:300]
                        break

                    out_body = resp.read()
                    err_text = out_body.decode("utf-8", errors="replace") if status >= 400 else ""
                    # Strictly retry RETRYABLE_STATUS_CODES only (NEVER 403 anti-bot challenges).
                    retryable_status = status in RETRYABLE_STATUS_CODES
                    if retryable_status and attempt < self.max_retries and not sent_downstream:
                        attempt += 1
                        log_entry["retries"] = attempt
                        conn.close()
                        time.sleep(_compute_backoff(attempt, status, retry_after_hdr))
                        continue

                    self.send_response(status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(out_body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(out_body)
                    self.wfile.flush()
                    sent_downstream = True

                    if status >= 400:
                        log_entry["error_body"] = err_text[:1000]
                        rh: dict[str, str] = {}
                        for hname in SAFE_RESP_HEADERS:
                            hval = resp.getheader(hname)
                            if hval:
                                rh[hname] = hval
                        if rh:
                            log_entry["resp_headers"] = rh
                    else:
                        try:
                            d = json.loads(out_body.decode("utf-8"))
                            if isinstance(d, dict):
                                log_entry["response_model"] = d.get("model")
                                log_entry["stop_reason"] = d.get("stop_reason") or (
                                    d.get("choices", [{}])[0].get("finish_reason")
                                    if isinstance(d.get("choices"), list) and d.get("choices")
                                    else d.get("status")
                                )
                                if isinstance(d.get("usage"), dict):
                                    log_entry["usage"] = d["usage"]
                                elif "input_tokens" in d:
                                    log_entry["usage"] = {"input_tokens": d["input_tokens"]}
                        except Exception:
                            pass
                    break
                except Exception as exc:
                    conn.close()
                    if _is_retryable_exc(exc) and attempt < self.max_retries and not sent_downstream:
                        attempt += 1
                        log_entry["retries"] = attempt
                        time.sleep(_compute_backoff(attempt))
                        continue
                    raise exc
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass
        except Exception as exc:
            if sent_downstream:
                log_entry["status"] = 499
                log_entry["downstream_closed"] = True
                log_entry["error_body"] = repr(exc)[:300]
            else:
                log_entry["status"] = 502
                log_entry["error_body"] = repr(exc)[:500]
                try:
                    self._send_json(502, {"error": {"type": "proxy_error", "message": repr(exc)}})
                except Exception:
                    pass
        finally:
            log_entry["elapsed_ms"] = round((time.monotonic() - t0) * 1000, 1)
            self.ledger.add(log_entry)


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-harness Arena API proxy with hard USD budget cap")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18787)
    parser.add_argument("--target-model", required=True, help="Arena model ID, e.g. deepseek-v4p1-flash-1214")
    parser.add_argument("--upstream", default="https://api.arena.ai")
    parser.add_argument("--max-total-usd", type=float, default=0.0, help="Hard cumulative cap (0 disables)")
    parser.add_argument("--keep-beta-query", action="store_true")
    parser.add_argument("--inject-thinking-drop-block", action="store_true", help="Inject X-Arena-Thinking-Prefix-Mismatch: drop_block on both Anthropic and OpenAI calls")
    parser.add_argument("--no-inject-session-id", action="store_true", help="Disable auto X-Session-Id / x-session-affinity headers")
    parser.add_argument("--max-retries", type=int, default=5, help="Max pre-stream retries on transient errors (never retries HTTP 403)")
    parser.add_argument("--min-max-tokens", type=int, default=0, help="Opt-in floor to lift max_tokens/max_completion_tokens (>=8192) up to this value (0 disables)")
    parser.add_argument("--min-max-tokens-tags", default=".*", help="Regex matching run tags eligible for --min-max-tokens")
    parser.add_argument("--context-limit", type=int, default=1048576, help="Context ceiling used to guard --min-max-tokens lifts")
    parser.add_argument("--force-effort", default=None, help="Opt-in reasoning effort override on thinking turns (logged in proxy_rewrites)")
    parser.add_argument("--force-effort-tags", default=".*", help="Regex matching run tags eligible for --force-effort")
    parser.add_argument("--log-file", type=pathlib.Path, default=None)
    parser.add_argument("--api-key-stdin", action="store_true", help="Read Arena API key from first line of stdin")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()

    if args.api_key_stdin:
        api_key = sys.stdin.readline().strip()
    else:
        api_key = os.environ.get("ARENA_API_KEY", "").strip()
    if not api_key:
        print("Error: Arena API key missing (use --api-key-stdin or ARENA_API_KEY).", file=sys.stderr)
        sys.exit(2)

    u = urllib.parse.urlsplit(args.upstream)
    ArenaProxyHandler.upstream_scheme = u.scheme or "https"
    ArenaProxyHandler.upstream_host = u.hostname or "api.arena.ai"
    ArenaProxyHandler.upstream_port = u.port or (443 if u.scheme == "https" else 80)
    ArenaProxyHandler.upstream_prefix = u.path.rstrip("/")
    ArenaProxyHandler.api_key = api_key
    ArenaProxyHandler.target_model = args.target_model
    ArenaProxyHandler.strip_beta_query = not args.keep_beta_query
    ArenaProxyHandler.inject_thinking_drop_block = args.inject_thinking_drop_block
    ArenaProxyHandler.inject_session_id = not args.no_inject_session_id
    ArenaProxyHandler.max_retries = max(0, args.max_retries)
    ArenaProxyHandler.min_max_tokens = max(0, args.min_max_tokens)
    ArenaProxyHandler.min_max_tokens_re = re.compile(args.min_max_tokens_tags)
    ArenaProxyHandler.context_limit = max(32768, args.context_limit)
    ArenaProxyHandler.force_effort = args.force_effort
    ArenaProxyHandler.force_effort_re = re.compile(args.force_effort_tags)
    ArenaProxyHandler.ledger = Ledger(args.log_file, args.max_total_usd)
    ArenaProxyHandler.timeout = args.timeout

    server = ThreadingHTTPServer((args.host, args.port), ArenaProxyHandler)
    actual_port = server.server_address[1]
    print(
        f"arena_proxy listening on http://{args.host}:{actual_port} -> {args.upstream} "
        f"(model={args.target_model}, max_usd={args.max_total_usd}, min_max_tokens={ArenaProxyHandler.min_max_tokens}, "
        f"force_effort={ArenaProxyHandler.force_effort}, max_retries={ArenaProxyHandler.max_retries}, "
        f"seeded_usd={ArenaProxyHandler.ledger.total_usd:.4f})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
