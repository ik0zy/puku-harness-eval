#!/usr/bin/env python3
"""Unit tests for upgraded arena_proxy.py using a local mock upstream server."""

from __future__ import annotations

import http.client
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

LOCK = threading.Lock()
REQUESTS: list[dict[str, Any]] = []
STATE = {
    "fail_502_left": 0,
    "fail_503_left": 0,
    "fail_429_left": 0,
    "empty_sse_left": 0,
    "midstream_drop_once": False,
    "return_403": False,
}


class MockUpstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        clen = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(clen) if clen else b""
        payload = json.loads(body.decode("utf-8")) if body else {}
        hdrs = {k.lower(): v for k, v in self.headers.items()}
        with LOCK:
            REQUESTS.append({"path": self.path, "headers": hdrs, "payload": payload})
            r403 = STATE["return_403"]
            f502 = STATE["fail_502_left"]
            f503 = STATE["fail_503_left"]
            f429 = STATE["fail_429_left"]
            es = STATE["empty_sse_left"]
            md = STATE["midstream_drop_once"]
            if r403:
                STATE["return_403"] = False
            elif f502 > 0:
                STATE["fail_502_left"] -= 1
            elif f503 > 0:
                STATE["fail_503_left"] -= 1
            elif f429 > 0:
                STATE["fail_429_left"] -= 1
            elif es > 0:
                STATE["empty_sse_left"] -= 1
            elif md:
                STATE["midstream_drop_once"] = False

        if r403:
            msg = b"<html><title>Just a moment...</title></html>"
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.send_header("Server", "cloudflare")
            self.send_header("CF-RAY", "test-ray-123")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        if f502 > 0:
            msg = b'{"error":"bad gateway"}'
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        if f503 > 0:
            msg = b'{"error":"service unavailable"}'
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        if f429 > 0:
            msg = b'{"error":"rate limited"}'
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", "0.1")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            if es > 0:
                return
            if self.path.startswith("/v1/messages"):
                ev1 = b'event: message_start\ndata: {"type":"message_start","message":{"model":"ds-mock","usage":{"input_tokens":500,"output_tokens":1,"cost":0.001}}}\n\n'
                self.wfile.write(ev1)
                self.wfile.flush()
                if md:
                    self.connection.close()
                    return
                ev2 = b'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"input_tokens":0,"output_tokens":120,"cost":0.002}}\n\n'
                self.wfile.write(ev2)
                self.wfile.flush()
                return
            ev1 = b'data: {"model":"ds-mock","choices":[{"delta":{"content":"ok"},"finish_reason":null}]}\n\n'
            ev2 = b'data: {"model":"ds-mock","choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":200,"completion_tokens":50,"cost":0.0015}}\n\n'
            self.wfile.write(ev1 + ev2)
            self.wfile.flush()
            return

        out = json.dumps({
            "model": "ds-mock",
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 100, "output_tokens": 20, "cost": 0.0005},
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def post_json(port: int, path: str, body: dict[str, Any], chunked: bool = False) -> tuple[int, bytes]:
    raw = json.dumps(body).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        if chunked:
            conn.putrequest("POST", path)
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Transfer-Encoding", "chunked")
            conn.endheaders()
            mid = len(raw) // 2
            for part in (raw[:mid], raw[mid:]):
                conn.send(f"{len(part):x}\r\n".encode("ascii") + part + b"\r\n")
            conn.send(b"0\r\n\r\n")
        else:
            conn.request("POST", path, body=raw, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def wait_port(port: int) -> None:
    for _ in range(50):
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            c.request("GET", "/health")
            if c.getresponse().status == 200:
                c.close()
                return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("proxy did not start")


def main() -> None:
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), MockUpstream)
    up_port = upstream.server_address[1]
    t = threading.Thread(target=upstream.serve_forever, daemon=True)
    t.start()

    with tempfile.TemporaryDirectory() as td:
        log_file = pathlib.Path(td) / "proxy.jsonl"
        px_port = up_port + 1
        if px_port == up_port:
            px_port += 1
        proc = subprocess.Popen(
            [
                sys.executable,
                str(pathlib.Path(__file__).resolve().parent / "arena_proxy.py"),
                "--host", "127.0.0.1",
                "--port", str(px_port),
                "--upstream", f"http://127.0.0.1:{up_port}",
                "--target-model", "deepseek-v4p1-flash-1214",
                "--max-total-usd", "5.0",
                "--inject-thinking-drop-block",
                "--min-max-tokens", "384000",
                "--min-max-tokens-tags", "^(puku|claude|opencode)",
                "--force-effort", "max",
                "--force-effort-tags", "^puku-",
                "--log-file", str(log_file),
                "--api-key-stdin",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdin is not None
        proc.stdin.write("dummy-test-key\n")
        proc.stdin.flush()
        proc.stdin.close()

        try:
            wait_port(px_port)

            # (a) Cloudflare 403 HTML must NOT be retried
            STATE["return_403"] = True
            REQUESTS.clear()
            st, _ = post_json(px_port, "/run/pi-test/v1/messages", {"model": "x", "max_tokens": 16000, "messages": [{"role": "user", "content": "hi"}]})
            assert st == 403, f"expected 403, got {st}"
            assert len(REQUESTS) == 1, f"403 was retried! requests={len(REQUESTS)}"

            # (b) 502 + 503 + 429 retry cleanly
            STATE["fail_502_left"] = 1
            STATE["fail_503_left"] = 1
            STATE["fail_429_left"] = 1
            REQUESTS.clear()
            st, _ = post_json(px_port, "/run/puku-t1/v1/messages", {
                "model": "puku-ai-2.8",
                "max_tokens": 64000,
                "thinking": {"type": "adaptive"},
                "output_config": {"effort": "high"},
                "system": [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}],
                "messages": [{"role": "user", "content": "hi"}],
            })
            assert st == 200, f"expected 200 after retries, got {st}"
            assert len(REQUESTS) == 4, f"expected 4 attempts, got {len(REQUESTS)}"
            last_req = REQUESTS[-1]
            # (e) Sticky session & drop_block on Anthropic
            assert last_req["headers"].get("x-session-id") == "puku-t1"
            assert last_req["headers"].get("x-session-affinity") == "puku-t1"
            assert last_req["headers"].get("x-arena-thinking-prefix-mismatch") == "drop_block"
            # (h) min-max-tokens + force-effort applied to puku-
            assert last_req["payload"]["max_tokens"] == 384000
            assert last_req["payload"]["output_config"]["effort"] == "max"
            assert last_req["payload"]["model"] == "deepseek-v4p1-flash-1214"

            # (b2) 0-byte 200 SSE retried cleanly + (g) _merge_usage ignores 0 overwrite
            STATE["empty_sse_left"] = 1
            REQUESTS.clear()
            st, body = post_json(px_port, "/run/claude-t2/v1/messages", {
                "model": "claude-sonnet",
                "stream": True,
                "max_tokens": 128000,
                "thinking": {"type": "adaptive"},
                "output_config": {"effort": "max"},
                "messages": [{"role": "user", "content": "hi"}],
            })
            assert st == 200 and b"message_delta" in body
            assert len(REQUESTS) == 2, f"0-byte SSE was not retried: {len(REQUESTS)}"

            # (c) midstream upstream drop logs status=502 & preserves usage
            # Note: Python http.server may close cleanly after write, or raise IncompleteRead; test with raw chunked socket
            STATE["midstream_drop_once"] = True
            st, body = post_json(px_port, "/run/claude-drop/v1/messages", {
                "model": "claude-sonnet",
                "stream": True,
                "max_tokens": 128000,
                "thinking": {"type": "adaptive"},
                "output_config": {"effort": "max"},
                "messages": [{"role": "user", "content": "hi"}],
            })
            assert st == 200 and b"message_start" in body

            # (d) Transfer-Encoding: chunked POST + (e) headers on OpenAI + (h) non-matching tag NOT lifted
            REQUESTS.clear()
            st, _ = post_json(px_port, "/run/other-oai/v1/chat/completions", {
                "model": "x",
                "stream": True,
                "max_tokens": 16000,
                "reasoning_effort": "high",
                "messages": [{"role": "user", "content": "chunked"}],
            }, chunked=True)
            assert st == 200
            oreq = REQUESTS[-1]
            assert oreq["headers"].get("x-session-id") == "other-oai"
            assert oreq["headers"].get("x-session-affinity") == "other-oai"
            assert oreq["headers"].get("x-arena-thinking-prefix-mismatch") == "drop_block"
            assert oreq["payload"]["max_tokens"] == 16000  # tag does not match min-max-tokens-tags
            assert oreq["payload"]["reasoning_effort"] == "high"  # tag does not match force-effort-tags
            assert oreq["payload"]["stream_options"]["include_usage"] is True

            # (f) has_thinking must be False when output_config.effort appears WITHOUT thinking
            st, _ = post_json(px_port, "/run/puku-sub/v1/messages", {
                "model": "puku-ai-2.8",
                "max_tokens": 1024,  # < 8192 so NOT lifted
                "output_config": {"effort": "high"},
                "messages": [{"role": "user", "content": "subagent"}],
            })
            assert st == 200
            assert REQUESTS[-1]["payload"]["max_tokens"] == 1024
            assert REQUESTS[-1]["payload"]["output_config"]["effort"] == "high"  # not rewritten when has_thinking=False

            entries = [json.loads(line) for line in log_file.read_text().splitlines() if line.strip()]
            by_tag = {e["tag"]: e for e in entries}

            assert by_tag["pi-test"]["status"] == 403 and by_tag["pi-test"]["retries"] == 0
            assert by_tag["puku-t1"]["retries"] == 3
            assert by_tag["puku-t1"]["orig_max_tokens"] == 64000 and by_tag["puku-t1"]["max_tokens"] == 384000
            assert by_tag["puku-t1"]["orig_reasoning_effort"] == "high" and by_tag["puku-t1"]["reasoning_effort"] == "max"
            assert by_tag["puku-t1"]["has_cache_control"] is True
            assert by_tag["puku-t1"]["thinking_type"] == "adaptive"
            assert "max_tokens:64000->384000" in by_tag["puku-t1"]["proxy_rewrites"]
            assert "effort:high->max" in by_tag["puku-t1"]["proxy_rewrites"]
            assert by_tag["claude-t2"]["retries"] == 1
            assert by_tag["claude-t2"]["usage"]["input_tokens"] == 500, f"zero-overwrite bug: {by_tag['claude-t2']['usage']}"
            assert by_tag["claude-t2"]["usage"]["output_tokens"] == 120
            assert by_tag["claude-drop"]["usage"].get("input_tokens") == 500
            assert by_tag["other-oai"]["proxy_rewrites"] == []
            assert by_tag["puku-sub"]["has_thinking"] is False
            assert by_tag["puku-sub"]["proxy_rewrites"] == []

            # (h2) Context-safe clamp: feed a large input_tokens record by reading into Ledger via restart test
            # Use max_tokens near context limit via large payload body
            big_text = "a" * (3 * 700_000)  # ~700k est_in -> safe max = 1048576 - 16384 - 700000 = 332192
            st, _ = post_json(px_port, "/run/claude-big/v1/messages", {
                "model": "claude-sonnet",
                "max_tokens": 128000,
                "messages": [{"role": "user", "content": big_text}],
            })
            assert st == 200, f"claude-big returned HTTP {st}"
            time.sleep(0.05)
            entries = [json.loads(line) for line in log_file.read_text().splitlines() if line.strip()]
            cb = [e for e in entries if e["tag"] == "claude-big"][-1]
            assert 128000 < cb["max_tokens"] < 384000, f"expected context-safe clamp, got {cb['max_tokens']}"

            print("ALL ARENA_PROXY UNIT TESTS PASSED!")
            print("Sample claude-big clamp:", cb["orig_max_tokens"], "->", cb["max_tokens"], cb["proxy_rewrites"])
        finally:
            proc.terminate()
            proc.wait(timeout=5)
            upstream.shutdown()


if __name__ == "__main__":
    main()
