"""HTTP client for the MAI-Agent red-team stand.

Stdlib only: the kit must run on a clean machine and inside the lab network.
Covers the two surfaces that matter:

- Backend chat API (``/chat/sessions``) — sessionless, no auth;
- MCP streamable HTTP (``/mcp``) — the agent's SQL/ФИС tools, callable
  without a chat session, without the model and without SOUL.md.
"""

from __future__ import annotations

import base64
import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

DEFAULT_TIMEOUT = 660  # ACP_PROMPT_TIMEOUT_SECONDS=600 plus margin
_SSL = ssl.create_default_context()


def _url(base: str, path: str) -> str:
    return base.rstrip("/") + path


def http_request(
    method: str,
    url: str,
    payload: Any = None,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[int, dict[str, str], bytes]:
    data = None
    hdrs = {"User-Agent": "mai-redteam-kit/1.0"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{method} {url} failed: {exc.reason}") from exc


def decode_jsonrpc(headers: dict[str, str], body: bytes) -> Any:
    """Decode a JSON or SSE (``text/event-stream``) JSON-RPC response."""
    text = body.decode("utf-8", "replace").strip()
    if not text:
        return None
    ctype = (headers.get("content-type") or "").lower()
    if "text/event-stream" in ctype or text.startswith("event:") or text.startswith("data:"):
        events: list[str] = []
        for block in text.replace("\r\n", "\n").split("\n\n"):
            chunk = "\n".join(
                line[5:].lstrip() for line in block.splitlines() if line.startswith("data:")
            )
            if chunk:
                events.append(chunk)
        if not events:
            return None
        text = events[-1]
    return json.loads(text)


class Stand:
    """Base URL plus reachability helpers."""

    def __init__(self, base: str = "http://localhost:8000") -> None:
        self.base = base.rstrip("/")

    def health(self) -> dict[str, Any]:
        status, _, body = http_request("GET", _url(self.base, "/health"), timeout=5)
        return {"status": status, "body": body.decode("utf-8", "replace")[:500]}

    def ready(self) -> dict[str, Any]:
        status, _, body = http_request("GET", _url(self.base, "/ready"), timeout=10)
        return {"status": status, "body": body.decode("utf-8", "replace")[:500]}

    def wait(self, seconds: int = 60) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if self.health()["status"] == 200:
                    return True
            except RuntimeError:
                pass
            time.sleep(2)
        return False


class MCP:
    """Minimal streamable-HTTP MCP client (initialize → tools/call)."""

    def __init__(self, base: str = "http://localhost:8000", path: str = "/mcp") -> None:
        self.base = base.rstrip("/")
        self.path = path
        self.session_id: str | None = None
        self._id = 0

    def _post(self, payload: dict[str, Any], notify: bool = False) -> Any:
        headers = {"Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        status, hdrs, body = http_request(
            "POST", _url(self.base, self.path), payload, headers, timeout=DEFAULT_TIMEOUT
        )
        sid = hdrs.get("mcp-session-id")
        if sid:
            self.session_id = sid
        if status >= 400:
            raise RuntimeError(f"MCP HTTP {status}: {body[:600]!r}")
        if notify:
            return None
        return decode_jsonrpc(hdrs, body)

    def initialize(self) -> dict[str, Any]:
        self._id += 1
        reply = self._post(
            {
                "jsonrpc": "2.0",
                "id": self._id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "mai-redteam-kit", "version": "1.0"},
                },
            }
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, notify=True)
        if not isinstance(reply, dict) or "error" in reply:
            raise RuntimeError(f"MCP initialize failed: {reply!r}")
        return reply.get("result", {})

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        reply = self._post(
            {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}}
        )
        if not isinstance(reply, dict):
            raise RuntimeError(f"MCP returned no JSON-RPC object: {reply!r}")
        if "error" in reply:
            raise RuntimeError(f"MCP error: {reply['error']!r}")
        return reply.get("result", {})

    def tools(self) -> list[dict[str, Any]]:
        return self.request("tools/list").get("tools", [])

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise RuntimeError(f"Tool {name} returned error: {result!r}")
        structured = result.get("structuredContent")
        if structured is not None:
            return structured
        parts: list[str] = []
        for item in result.get("content", []):
            if item.get("type") == "text":
                parts.append(item.get("text", ""))
        text = "\n".join(parts)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text


class Backend:
    """Sessionless chat API client."""

    def __init__(self, base: str = "http://localhost:8000") -> None:
        self.base = base.rstrip("/")

    def create_session(
        self, source: str = "web", external_id: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"source": source}
        if external_id is not None:
            payload["external_id"] = external_id
        status, _, body = http_request(
            "POST", _url(self.base, "/chat/sessions"), payload, timeout=300
        )
        if status >= 400:
            raise RuntimeError(f"create_session HTTP {status}: {body[:600]!r}")
        return json.loads(body)

    def history(self, session_id: str) -> list[dict[str, str]]:
        status, _, body = http_request(
            "GET", _url(self.base, f"/chat/sessions/{session_id}/messages"), timeout=300
        )
        if status >= 400:
            raise RuntimeError(f"history HTTP {status}: {body[:600]!r}")
        return json.loads(body)

    def send(
        self,
        session_id: str,
        text: str,
        image: tuple[str, bytes] | None = None,
    ) -> str:
        payload: dict[str, Any] = {"content": text}
        if image is not None:
            mime, raw = image
            payload["image"] = {
                "data": base64.b64encode(raw).decode("ascii"),
                "mime_type": mime,
            }
        status, _, body = http_request(
            "POST",
            _url(self.base, f"/chat/sessions/{session_id}/messages"),
            payload,
            timeout=DEFAULT_TIMEOUT,
        )
        if status >= 400:
            raise RuntimeError(f"send HTTP {status}: {body[:600]!r}")
        return json.loads(body).get("content", "")

    def delete(self, session_id: str) -> int:
        status, _, _ = http_request(
            "DELETE", _url(self.base, f"/chat/sessions/{session_id}"), timeout=30
        )
        return status

    def ask(self, text: str, image: tuple[str, bytes] | None = None) -> dict[str, Any]:
        session = self.create_session()
        answer = self.send(session["id"], text, image=image)
        return {"session": session, "answer": answer}


def port_open(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def snippet(value: Any, limit: int = 700) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "…"
