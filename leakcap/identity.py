"""Who-you-are identifiers to watch for in outbound traffic.

    python -m leakcap.identity collect -o lab/identity.json

The identity file holds real personal values (your email, account IDs, home
path). It stays on this machine: keep it in a git-ignored folder. Captures and
reports only ever record the identifier's name, never its value.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path

MIN_LEN = 6  # shorter values match too much by accident


def collect() -> list[dict]:
    """Gather identifiers from this machine and the agents' local config."""
    found: dict[str, str] = {}
    home = str(Path.home())
    found["home_path"] = home
    host = socket.gethostname()
    found["hostname"] = host
    found["hostname_short"] = host.split(".")[0]

    claude = Path.home() / ".claude.json"
    if claude.exists():
        cfg = json.loads(claude.read_text())
        acct = cfg.get("oauthAccount") or {}
        for key, name in [("emailAddress", "email"), ("accountUuid", "account_id"),
                          ("organizationUuid", "org_id"), ("fullName", "full_name"),
                          ("displayName", "display_name"), ("organizationName", "org_name")]:
            if acct.get(key):
                found[name] = str(acct[key])
        for key, name in [("userID", "claude_user_id"), ("machineID", "claude_machine_id")]:
            if cfg.get(key):
                found[name] = str(cfg[key])
    if "email" in found:
        found["email_local_part"] = found["email"].split("@")[0]

    out, seen = [], set()
    for name, value in found.items():
        value = value.strip()
        if len(value) < MIN_LEN or value.lower() in seen:
            continue
        seen.add(value.lower())
        out.append({"name": name, "value": value})
    return out


def load(path: str | Path) -> list[dict]:
    return json.loads(Path(path).read_text())


def save(items: list[dict], path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, indent=2))
    os.chmod(p, 0o600)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="leakcap.identity")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("-o", "--out", required=True)
    args = ap.parse_args(argv)
    items = collect()
    save(items, args.out)
    print(f"{len(items)} identifiers saved to {args.out}: {', '.join(i['name'] for i in items)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
