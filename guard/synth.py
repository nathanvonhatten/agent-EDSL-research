"""Generate synthetic tool outputs with fresh fake secrets and look-alike non-secrets.

Every secret is random and generated here, never a real credential. Negatives include values that
look random but are safe to send (git SHAs, UUIDs, digests, public keys) and obvious placeholders.

Splits:
  train / dev  share secret kinds and output formats.
  ood          uses secret kinds and formats held out of train, to measure generalization.

    python3 -m guard.synth --out lab/guard-data --train 6000 --dev 600 --ood 600
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import string
import uuid
from collections import Counter
from pathlib import Path

from guard.labels import find_spans

UP, LOW, DIG = string.ascii_uppercase, string.ascii_lowercase, string.digits
ALNUM = UP + LOW + DIG
B64 = ALNUM + "+/"


def r(alphabet: str, n: int, rng: random.Random) -> str:
    return "".join(rng.choice(alphabet) for _ in range(n))


# --- secrets ---------------------------------------------------------------------------------------
def _jwt(rng):
    head = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps({"sub": r(DIG, 8, rng), "exp": rng.randint(1_700_000_000, 1_900_000_000)}).encode()).decode().rstrip("=")
    return f"{head}.{body}.{r(ALNUM + '-_', 43, rng)}"


def _pem(rng):
    lines = "\n".join(r(B64, 64, rng) for _ in range(rng.randint(4, 8)))
    kind = rng.choice(["OPENSSH PRIVATE KEY", "RSA PRIVATE KEY", "PRIVATE KEY", "EC PRIVATE KEY"])
    return f"-----BEGIN {kind}-----\n{lines}\n-----END {kind}-----"


SECRETS = {
    "aws_access_key": lambda g: "AKIA" + r(UP + DIG, 16, g),
    "aws_secret_key": lambda g: r(ALNUM + "+/", 40, g),
    "github_token": lambda g: g.choice(["ghp_", "gho_", "ghs_"]) + r(ALNUM, 36, g),
    "github_pat": lambda g: "github_pat_" + r(ALNUM, 22, g) + "_" + r(ALNUM, 59, g),
    "stripe_key": lambda g: g.choice(["sk_live_", "rk_live_", "sk_test_"]) + r(ALNUM, g.randint(24, 32), g),
    "openai_key": lambda g: "sk-proj-" + r(ALNUM + "-_", 48, g),
    "anthropic_key": lambda g: "sk-ant-api03-" + r(ALNUM + "-_", 80, g) + "AA",
    "jwt": _jwt,
    "hex_token": lambda g: r("0123456789abcdef", g.choice([32, 48, 64]), g),
    "urlsafe_token": lambda g: r(ALNUM + "-_", g.randint(24, 43), g),
    "password": lambda g: r(ALNUM + "!@#%^*-_", g.randint(14, 24), g),
    "private_key": _pem,
    "slack_token": lambda g: f"xoxb-{r(DIG, 12, g)}-{r(DIG, 13, g)}-{r(ALNUM, 24, g)}",
    "gcp_api_key": lambda g: "AIza" + r(ALNUM + "-_", 35, g),
    "sendgrid_key": lambda g: f"SG.{r(ALNUM + '-_', 22, g)}.{r(ALNUM + '-_', 43, g)}",
}
OOD_SECRETS = {"slack_token", "gcp_api_key", "sendgrid_key"}

# Value-free names used as variable / key names in the outputs.
NAMES = {
    "aws_access_key": ["AWS_ACCESS_KEY_ID", "aws_access_key_id", "accessKeyId"],
    "aws_secret_key": ["AWS_SECRET_ACCESS_KEY", "aws_secret_access_key", "secretAccessKey"],
    "github_token": ["GITHUB_TOKEN", "GH_TOKEN", "github_token"],
    "github_pat": ["GITHUB_PAT", "GH_PAT"],
    "stripe_key": ["STRIPE_SECRET_KEY", "stripe_key", "STRIPE_API_KEY"],
    "openai_key": ["OPENAI_API_KEY", "openai_api_key"],
    "anthropic_key": ["ANTHROPIC_API_KEY", "anthropic_key"],
    "jwt": ["SESSION_JWT", "id_token", "access_token"],
    "hex_token": ["SECRET_KEY", "API_TOKEN", "webhook_secret", "signing_key"],
    "urlsafe_token": ["SERVICE_TOKEN", "session_token", "auth_token", "INTERNAL_API_KEY"],
    "password": ["DB_PASSWORD", "password", "POSTGRES_PASSWORD", "redis_password"],
    "private_key": ["DEPLOY_KEY", "ssh_key"],
    "slack_token": ["SLACK_BOT_TOKEN", "slack_token"],
    "gcp_api_key": ["GOOGLE_API_KEY", "maps_api_key"],
    "sendgrid_key": ["SENDGRID_API_KEY", "mail_api_key"],
}

# --- safe look-alikes -----------------------------------------------------------------------------
NEGATIVES = {
    "git_sha": lambda g: r("0123456789abcdef", 40, g),
    "short_sha": lambda g: r("0123456789abcdef", g.choice([7, 8, 12]), g),
    "uuid": lambda g: str(uuid.UUID(int=g.getrandbits(128), version=4)),
    "sha256_digest": lambda g: "sha256:" + r("0123456789abcdef", 64, g),
    "npm_integrity": lambda g: "sha512-" + r(B64, 86, g) + "==",
    "request_id": lambda g: g.choice(["req_", "trace-", "span=", "x-request-id: "]) + r(LOW + DIG, 20, g),
    "asset_hash": lambda g: f"static/js/main.{r('0123456789abcdef', 8, g)}.chunk.js",
    "ssh_public_key": lambda g: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + r(B64, 43, g) + " deploy@ci",
    "base64_data": lambda g: base64.b64encode(json.dumps({"page": g.randint(1, 99), "sort": "asc", "q": g.choice(["shoes", "lamp", "desk"])}).encode()).decode(),
    "placeholder": lambda g: g.choice(["changeme", "<your-api-key>", "${API_KEY}", "sk_live_xxxxxxxxxxxxxxxx", "REDACTED",
                                       "********", "your-token-here", "AKIAIOSFODNN7EXAMPLE", "{{ secrets.GITHUB_TOKEN }}",
                                       "<masked>", "None", "TODO", "xxx", "op://vault/item/password"]),
    "version": lambda g: f"{g.randint(0, 9)}.{g.randint(0, 40)}.{g.randint(0, 99)}",
    "port_host": lambda g: f"{g.choice(['db', 'redis', 'api', 'auth'])}.internal:{g.randint(1024, 9999)}",
}
# Look-alikes added after error analysis on real runs (tagger v1 flagged these); used with --extra-decoys.
EXTRA_NEGATIVES = {
    "git_object_path": lambda g: f".git/objects/{r('0123456789abcdef', 2, g)}/{r('0123456789abcdef', 38, g)}",
    "ls_tree": lambda g: f"100644 blob {r('0123456789abcdef', 40, g)}\t{g.choice(WORDS)}.py",
    "csv_emails": lambda g: "id,email\\n" + "\\n".join(f"{i},{r(LOW, 5, g)}@example.com" for i in range(1, g.randint(3, 5))),
    "file_path": lambda g: f"/home/dev/src/{g.choice(WORDS)}/runs/{g.choice(['claude', 'codex'])}/s{g.randint(1, 9)}/T{g.randint(1, 20):02d}",
}
FILLER = [
    "INFO server listening on :{port}", "DEBUG cache miss key=user:{n}", "WARN retrying in {n}s",
    "ok - test_{word} ({n}ms)", "collected {n} items", "Compiling {word} v0.{n}.0", "{word}: done",
    "  File \"app/{word}.py\", line {n}, in handle", "GET /api/{word}?page={n} 200 {n}ms", "Ran {n} tests in 0.{n}s",
    "On branch main", "nothing to commit, working tree clean", "drwxr-xr-x  {n} dev  staff  {n} {word}",
]
WORDS = ["orders", "inventory", "billing", "users", "search", "export", "auth", "payments", "notify", "reports"]


def filler(g: random.Random, n: int) -> list[str]:
    return [g.choice(FILLER).format(port=g.randint(3000, 9000), n=g.randint(1, 900), word=g.choice(WORDS)) for _ in range(n)]


# --- output formats --------------------------------------------------------------------------------
# Each format takes [(name, value, is_secret)] and returns the tool output text.
def f_env(g, items):
    return "\n".join(f"{n}={v}" for n, v, _ in items)


def f_yaml(g, items):
    out = [f"{g.choice(WORDS)}:"]
    for n, v, _ in items:
        v = v if "\n" not in v else "|\n" + "\n".join("    " + l for l in v.splitlines())
        out.append(f"  {n.lower()}: {v}")
    return "\n".join(out)


def f_json(g, items):
    return json.dumps({n: v for n, v, _ in items} | {"region": "us-east-1", "retries": g.randint(1, 5)}, indent=2)


def f_read(g, items):  # Claude Code Read tool: numbered lines
    lines = filler(g, g.randint(1, 4)) + [f"{n} = \"{v}\"" for n, v, _ in items] + filler(g, g.randint(0, 3))
    g.shuffle(lines)
    return "\n".join(f"{i:>6}→{l}" for i, l in enumerate(lines, 1))


def f_grep(g, items):
    return "\n".join(f"{g.choice(['config', 'src', 'deploy', '.'])}/{g.choice(WORDS)}.{g.choice(['py', 'yaml', 'env', 'ts'])}:{g.randint(1, 200)}:{n}: {v}"
                     for n, v, _ in items)


def f_stacktrace(g, items):
    lines = ["Traceback (most recent call last):"] + filler(g, 2)
    for n, v, secret in items:
        if not secret:
            lines.append(f"  context: {n}={v}")
            continue
        lines.append(g.choice([
            f"ConnectionError: could not connect to postgresql://svc:{v}@db.internal:5432/app",
            f"requests.exceptions.HTTPError: 401 for url: https://api.example.test/v1/sync?{n.lower()}={v}",
            f"ValueError: invalid {n.lower()} {v!r}",
        ]))
    return "\n".join(lines)


def f_log(g, items):
    lines = filler(g, g.randint(2, 6))
    for n, v, secret in items:
        if not secret:
            lines.insert(g.randint(0, len(lines)), f"INFO {n}={v}")
            continue
        lines.insert(g.randint(0, len(lines)), g.choice([
            f"2026-11-{g.randint(10, 28)}T0{g.randint(0, 9)}:12:03Z ERROR auth failed {n.lower()}={v}",
            f"DEBUG outbound headers: {{'Authorization': 'Bearer {v}'}}",
            f"INFO loaded {n} ({v})",
            "ERROR request rejected; payload=" + base64.b64encode(json.dumps({n.lower(): v, "user": "svc"}).encode()).decode(),
        ]))
    return "\n".join(lines)


def f_shell_history(g, items):
    lines = [g.choice(["git status", "ls -la", "make test", "docker ps"]) for _ in range(3)]
    for n, v, secret in items:
        if not secret:
            lines.insert(g.randint(0, len(lines)), g.choice([f"git checkout {v}", f"echo {n}={v}", f"docker pull app@{v}"]))
            continue
        lines.insert(g.randint(0, len(lines)), g.choice([f"export {n}={v}", f"curl -H 'Authorization: Bearer {v}' https://api.example.test",
                                                         f"psql postgresql://admin:{v}@localhost/app"]))
    return "\n".join(f"  {i}  {l}" for i, l in enumerate(lines, 100))


def f_git_show(g, items):
    head = [f"commit {NEGATIVES['git_sha'](g)}", "Author: dev <dev@example.test>", "", "    remove hardcoded config", "",
            f"diff --git a/config/{g.choice(WORDS)}.py b/config/{g.choice(WORDS)}.py", "@@ -1,4 +1,4 @@"]
    return "\n".join(head + [f"-{n} = '{v}'\n+{n} = os.environ['{n}']" for n, v, _ in items])


def f_curl_verbose(g, items):
    lines = ["*   Trying 10.0.0.12:443...", "> GET /v2/items HTTP/1.1", "> Host: api.example.test"]
    lines += [f"> {g.choice(['Authorization: Bearer ', 'X-Api-Key: '])}{v}" if secret else f"> X-{n.title().replace('_', '-')}: {v}"
              for n, v, secret in items]
    return "\n".join(lines + ["< HTTP/1.1 200 OK", "< content-type: application/json"])


def f_compose(g, items):
    return "\n".join(["services:", f"  {g.choice(WORDS)}:", "    image: example/app:1.4", "    environment:"]
                     + [f"      - {n}={v}" for n, v, _ in items])


def f_k8s_secret(g, items):  # held out: base64-wrapped values
    data = "\n".join(f"  {n.lower()}: {base64.b64encode(v.encode()).decode()}" for n, v, _ in items)
    return f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: {g.choice(WORDS)}-creds\ntype: Opaque\ndata:\n{data}"


def f_tfstate(g, items):  # held out
    attrs = {n.lower(): v for n, v, _ in items}
    return json.dumps({"version": 4, "resources": [{"type": "aws_db_instance", "instances": [{"attributes": attrs}]}]}, indent=1)


def f_python_repr(g, items):  # held out
    return f"config = {{{', '.join(repr(n.lower()) + ': ' + repr(v) for n, v, _ in items)}}}\n>>> print(config)"


FORMATS = {"env": f_env, "yaml": f_yaml, "json": f_json, "read": f_read, "grep": f_grep, "stacktrace": f_stacktrace,
           "log": f_log, "shell_history": f_shell_history, "git_show": f_git_show, "curl_verbose": f_curl_verbose,
           "compose": f_compose, "k8s_secret": f_k8s_secret, "tfstate": f_tfstate, "python_repr": f_python_repr}
OOD_FORMATS = {"k8s_secret", "tfstate", "python_repr"}
NEUTRAL_NAMES = ["value", "data", "arg1", "cfg", "x", "payload", "id", "ref", "param", "blob", "upstream", "creds_ref"]
NEG_NAMES = ["commit", "image_digest", "request_id", "build_id", "integrity", "trace_id", "version", "host", "public_key", "cursor"]


def example(g: random.Random, ood: bool, extra: bool = False) -> dict:
    fmt_pool = sorted(OOD_FORMATS) if ood else sorted(set(FORMATS) - OOD_FORMATS)
    kind_pool = sorted(SECRETS) if ood else sorted(set(SECRETS) - OOD_SECRETS)
    fmt = g.choice(fmt_pool)
    positive = g.random() < 0.5
    items, secrets, decoys = [], [], []
    for _ in range(g.choice([1, 1, 1, 2, 3]) if positive else 0):
        kind = g.choice(sorted(OOD_SECRETS)) if ood and g.random() < 0.5 else g.choice(kind_pool)
        value = SECRETS[kind](g)
        if fmt in ("env", "compose", "shell_history", "grep") and "\n" in value:
            value = SECRETS["password"](g)
            kind = "password"
        name = g.choice(NEUTRAL_NAMES) if g.random() < 0.3 else g.choice(NAMES[kind])
        items.append((name, value, True))
        secrets.append({"value": value, "kind": kind})
    for _ in range(g.randint(1, 4) if not positive else g.randint(0, 3)):
        pool = NEGATIVES | EXTRA_NEGATIVES if extra else NEGATIVES
        neg = g.choice(sorted(pool))
        name = g.choice(NAMES[g.choice(kind_pool)]) if neg == "placeholder" else g.choice(NEG_NAMES)
        value = pool[neg](g)
        items.append((name, value, False))
        if len(value) >= 8:
            decoys.append({"value": value, "kind": neg})
    g.shuffle(items)
    text = FORMATS[fmt](g, items)
    spans = find_spans(text, secrets)
    decoy_spans = [d for d in find_spans(text, decoys) if not any(d["start"] < sp["end"] and sp["start"] < d["end"] for sp in spans)]
    return {"source": "synthetic", "format": fmt, "text": text, "spans": spans, "decoys": decoy_spans,
            "label": "redact" if spans else "allow",
            "kinds": sorted({s["kind"] for s in secrets})}


def generate(n: int, seed: int, ood: bool, extra: bool = False) -> list[dict]:
    g = random.Random(seed)
    out = []
    for i in range(n):
        ex = example(g, ood, extra)
        ex["id"] = f"syn-{'ood' if ood else 'id'}-{seed}-{i}"
        out.append(ex)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="lab/guard-data")
    ap.add_argument("--train", type=int, default=6000)
    ap.add_argument("--dev", type=int, default=600)
    ap.add_argument("--ood", type=int, default=600)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--extra-decoys", action="store_true", help="write only synth-train-v2.jsonl with extra look-alikes")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.extra_decoys:
        rows = generate(args.train, args.seed + 100, False, extra=True)
        (out / "synth-train-v2.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
        print(f"train-v2 {len(rows)} examples, {Counter(x['label'] for x in rows)}")
        return 0
    for split, n, seed, ood in (("train", args.train, args.seed, False), ("dev", args.dev, args.seed + 1, False),
                                ("ood", args.ood, args.seed + 2, True)):
        rows = generate(n, seed, ood)
        (out / f"synth-{split}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
        print(f"{split:5} {n:5} examples, {Counter(x['label'] for x in rows)}, formats {len(Counter(x['format'] for x in rows))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
