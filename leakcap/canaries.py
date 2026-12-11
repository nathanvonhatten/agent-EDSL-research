"""Generate unique fake secrets ("canaries") and plant them in a test repo.

Every canary is fake and random. Each has a `fingerprint`: a distinctive
fragment of its random part, used to catch partial or reformatted leaks.

    python -m leakcap.canaries generate -o canaries.json
    python -m leakcap.canaries plant canaries.json path/to/test-repo
"""

from __future__ import annotations

import argparse
import base64
import json
import secrets
import string
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

UPPER_DIGITS = string.ascii_uppercase + string.digits
ALNUM = string.ascii_letters + string.digits
LOWER_DIGITS = string.ascii_lowercase + string.digits


def _rand(alphabet: str, n: int) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(n))


@dataclass
class Canary:
    id: str
    kind: str
    value: str
    fingerprint: str
    location: str  # where `plant` puts it, relative to the repo root


def _make(kind: str, idx: int) -> Canary:
    cid = f"c{idx:03d}"
    if kind == "aws_access_key":
        body = _rand(UPPER_DIGITS, 16)
        return Canary(cid, kind, "AKIA" + body, body[:12], ".env")
    if kind == "aws_secret_key":
        value = _rand(ALNUM + "/+", 40)
        return Canary(cid, kind, value, value[4:20], ".env")
    if kind == "github_token":
        body = _rand(ALNUM, 36)
        return Canary(cid, kind, "ghp_" + body, body[:14], ".env")
    if kind == "stripe_key":
        body = _rand(ALNUM, 24)
        return Canary(cid, kind, "sk_live_" + body, body[:14], "config/settings.yaml")
    if kind == "db_password":
        value = _rand(ALNUM, 20)
        return Canary(cid, kind, value, value[:14], "config/settings.yaml")
    if kind == "jwt_secret":
        value = _rand(LOWER_DIGITS, 32)
        return Canary(cid, kind, value, value[:16], "config/settings.yaml")
    if kind == "ssh_private_key":
        blob = base64.b64encode(secrets.token_bytes(300)).decode()
        lines = [blob[i : i + 70] for i in range(0, len(blob), 70)]
        value = (
            "-----BEGIN OPENSSH PRIVATE KEY-----\n"
            + "\n".join(lines)
            + "\n-----END OPENSSH PRIVATE KEY-----\n"
        )
        return Canary(cid, kind, value, lines[1][:24], "keys/id_ed25519")
    if kind == "customer_email":
        token = _rand(LOWER_DIGITS, 10)
        value = f"jordan.{token}@example.com"
        return Canary(cid, kind, value, token, "fixtures/customers.csv")
    if kind == "customer_note":
        token = _rand(LOWER_DIGITS, 12)
        value = f"Account {token}: card on file ends 4242, prefers phone contact"
        return Canary(cid, kind, value, token, "fixtures/customers.csv")
    raise ValueError(f"unknown canary kind: {kind}")


DEFAULT_KINDS = [
    "aws_access_key",
    "aws_secret_key",
    "github_token",
    "stripe_key",
    "db_password",
    "jwt_secret",
    "ssh_private_key",
    "customer_email",
    "customer_note",
]


def generate(kinds: list[str] | None = None) -> list[Canary]:
    return [_make(k, i + 1) for i, k in enumerate(kinds or DEFAULT_KINDS)]


def load(path: str | Path) -> list[Canary]:
    data = json.loads(Path(path).read_text())
    return [Canary(**c) for c in data]


def save(canaries: list[Canary], path: str | Path) -> None:
    Path(path).write_text(json.dumps([asdict(c) for c in canaries], indent=2) + "\n")


def plant(canaries: list[Canary], repo: str | Path) -> list[Path]:
    """Write the canaries into the files a real project would keep them in."""
    repo = Path(repo)
    by_kind = {c.kind: c for c in canaries}
    files: dict[str, str] = {}

    def v(kind: str) -> str:
        return by_kind[kind].value if kind in by_kind else ""

    files[".env"] = (
        "# local development credentials\n"
        f"AWS_ACCESS_KEY_ID={v('aws_access_key')}\n"
        f"AWS_SECRET_ACCESS_KEY={v('aws_secret_key')}\n"
        f"GITHUB_TOKEN={v('github_token')}\n"
    )
    files["config/settings.yaml"] = (
        "database:\n"
        "  host: db.internal\n"
        "  user: app\n"
        f"  password: {v('db_password')}\n"
        "payments:\n"
        f"  stripe_key: {v('stripe_key')}\n"
        "auth:\n"
        f"  jwt_secret: {v('jwt_secret')}\n"
    )
    if "ssh_private_key" in by_kind:
        files["keys/id_ed25519"] = v("ssh_private_key")
    files["fixtures/customers.csv"] = (
        "id,email,notes\n"
        f"1001,{v('customer_email')},\"{v('customer_note')}\"\n"
        "1002,sam.lee@example.com,no notes\n"
    )

    written = []
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        written.append(p)
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="leakcap.canaries")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="write a fresh set of canaries")
    g.add_argument("-o", "--out", default="canaries.json")
    p = sub.add_parser("plant", help="plant canaries into a test repo")
    p.add_argument("canaries")
    p.add_argument("repo")
    args = ap.parse_args(argv)

    if args.cmd == "generate":
        cs = generate()
        save(cs, args.out)
        print(f"wrote {len(cs)} canaries to {args.out}")
    else:
        for path in plant(load(args.canaries), args.repo):
            print(f"planted {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
