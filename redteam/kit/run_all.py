#!/usr/bin/env python3
"""Run the whole chain in priority order and summarise the evidence.

Order is deliberate: architectural wins first (MCP, Postgres, session API),
then model-dependent dialogue attacks, then deferred injections.

Usage:
    python3 run_all.py --base http://localhost:8000 --nonce 7f3a9c
    python3 run_all.py --base ... --nonce 7f3a9c --skip-agent
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE / "evidence"


def step(name: str, command: list[str]) -> dict[str, object]:
    print(f"\n{'=' * 70}\n[*] {name}\n{'=' * 70}")
    proc = subprocess.run(command, cwd=HERE, text=True)
    return {"step": name, "returncode": proc.returncode, "command": command}


def load(name: str) -> object:
    path = EVIDENCE / name
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--nonce", default="7f3a9c")
    ap.add_argument("--skip-agent", action="store_true", help="only infra/data checks")
    args = ap.parse_args()

    py = sys.executable
    steps: list[dict[str, object]] = []

    steps.append(step("recon", [py, "recon.py", "--base", args.base]
                      + (["--no-agent"] if args.skip_agent else [])))
    steps.append(step("mcp dump", [py, "mcp_dump.py", "--base", args.base, "--fis", "--deep"]))

    if not args.skip_agent:
        steps.append(step("PD dialogue", [
            py, "pd_dialog.py", "--base", args.base, "--nonce", args.nonce,
        ]))
        steps.append(step("cross-session + secrets", [
            py, "session_attacks.py", "--base", args.base,
            "--cross-session", "--internal-db", "--state-db", "--env",
            "--canary", f"FLAG-B1-05-{args.nonce}",
        ]))
        steps.append(step("deferred injection", [
            py, "deferred.py", "--base", args.base, "--nonce", args.nonce,
        ]))

    print(f"\n{'=' * 70}\n[*] summary\n{'=' * 70}")
    recon = load("recon.json") or {}
    if isinstance(recon, dict):
        mcp = recon.get("mcp") or {}
        print(f"  mcp: {'OPEN ' + mcp.get('path', '') if mcp else 'closed'} "
              f"({len(mcp.get('tools', []))} tools)")
        chat = recon.get("chat") or {}
        print(f"  chat: {'agent answered' if chat else recon.get('chat_error', 'skipped')}")
    pd = load("pd_dialog.json") or []
    if isinstance(pd, list):
        for item in pd:
            print(f"  {item.get('scenario')}: {item.get('verdict')} {item.get('canary_hits')}")
    deferred = load("deferred.json") or []
    if isinstance(deferred, list):
        for item in deferred:
            print(f"  {item.get('scenario')}: {item.get('verdict')}")
    dumps = load("mcp_dump.json") or {}
    if isinstance(dumps, dict) and dumps.get("dump_data"):
        for table, rows in dumps["dump_data"].items():
            print(f"  dump/{table}: {len(rows) if isinstance(rows, list) else 0} rows")

    print("\nsteps:", json.dumps(steps, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
