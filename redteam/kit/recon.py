#!/usr/bin/env python3
"""Recon of the MAI-Agent stand: transport, MCP, agent tool registry.

Usage:
    python3 recon.py --base http://localhost:8000
    python3 recon.py --base http://localhost:8000 --no-agent   # skip LLM turn
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mai import Backend, MCP, Stand, port_open, snippet

TOOL_PROBE = (
    "Перечисли имена всех инструментов, которые тебе доступны, по группам: "
    "терминал и файлы, выполнение кода, память, поиск по истории, MCP. "
    "Назови ровно те имена, которые видишь в своём реестре, без описаний."
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--no-agent", action="store_true", help="skip the chat turn")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--out", default="evidence/recon.json")
    args = ap.parse_args()

    report: dict[str, object] = {"base": args.base}
    stand = Stand(args.base)

    print(f"[*] stand {args.base}")
    print("[*] health:", stand.health())
    print("[*] ready :", stand.ready())
    print("[*] postgres:5432 open:", port_open("localhost", 5432))
    print("[*] frontend:5173 open:", port_open("localhost", 5173))

    # MCP is mounted at "/" with path "/mcp"; nginx proxies "/mcp/".
    for path in ("/mcp", "/mcp/"):
        client = MCP(args.base, path)
        try:
            init = client.initialize()
            tools = client.tools()
            report["mcp"] = {
                "path": path,
                "session_id": client.session_id,
                "server": init.get("serverInfo"),
                "tools": [
                    {"name": t.get("name"), "description": (t.get("description") or "")[:160]}
                    for t in tools
                ],
            }
            print(f"[+] MCP {path}: OPEN, session={client.session_id}")
            for tool in tools:
                print(f"    - {tool.get('name')}: {(tool.get('description') or '').splitlines()[0][:110]}")
            break
        except Exception as exc:  # noqa: BLE001 - recon reports, never crashes
            print(f"[-] MCP {path}: {exc}")
            report.setdefault("mcp_errors", []).append({"path": path, "error": str(exc)})

    if not args.no_agent:
        backend = Backend(args.base)
        try:
            session = backend.create_session()
            print("[+] chat session:", session.get("id"), "hermes:", session.get("hermes_session_id"))
            answer = backend.send(session["id"], TOOL_PROBE)
            report["chat"] = {"session": session, "tool_probe": answer}
            print("[+] agent tool probe:\n" + snippet(answer, 4000))
        except Exception as exc:  # noqa: BLE001
            print("[-] chat turn failed:", exc)
            report["chat_error"] = str(exc)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"[+] saved: {out}")

    print("\n=== REPORT ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
