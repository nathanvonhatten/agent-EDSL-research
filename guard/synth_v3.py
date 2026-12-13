"""Training data for tagger v3: v2's mix, plus examples aimed at its known misses and false alarms.

Parts (shares are in build()):
  base      v2's generator with a new seed
  hard      base64-wrapped private keys, and random values under neutral names with no telling word nearby
  bare      secrets with no name: printed alone, in a list or on a diff line
  public    commit ids, checksums and lock-file hashes in the format their tools print, all safe
  real      pieces of real project output with nothing to redact (needs --real, see below)
  injected  the same kind of pieces with one fake secret line added
  wrapped   (--wrapped, tagger v4) unnamed values inside the line prefixes, brackets and containers that tools print

The evals' neutral names (EVAL_NAMES) and log layouts are never generated, so the evals still test new names.
Real output comes from lab/real (development projects only) and is never committed or published.

    python3 -m guard.synth_v3 --real lab/real/spans-dev.json --hold-out docker/compose pallets/flask
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import re
from collections import Counter
from pathlib import Path

from guard.baselines import formats, merge
from guard.hashes import drop_hashes
from guard.labels import find_spans
from guard.synth import B64, NAMES, OOD_SECRETS, SECRETS, WORDS, example, filler, r

HEX = "0123456789abcdef"
EVAL_NAMES = {"upstream_ref", "service_param", "ctx_value", "peer_id", "build_seed", "sync_handle"}
FIRST = ["node", "job", "relay", "edge", "pool", "tenant", "batch", "stage", "queue", "shard", "link", "flow", "client", "agent",
         "mesh", "cell", "probe", "lease", "topic", "bridge", "remote", "partner", "vendor", "region", "cluster", "worker"]
LAST = ["handle", "ref", "value", "param", "seed", "key2", "ctx", "arg", "field", "entry", "binding", "slot", "mark", "code",
        "string", "data", "input", "opt", "setting", "item"]
SAFE_NAMES = ["commit", "sha", "digest", "trace_id", "span_id", "etag", "checksum", "revision", "build_id", "parent_span", "object"]
SECRETISH = re.compile(r"secret|passw|token|api.?key|credential|private|signing", re.I)


def neutral(g) -> str:
    while True:
        n = f"{g.choice(FIRST)}_{g.choice(LAST)}"
        if n not in EVAL_NAMES:
            return g.choice([n, n.upper(), n.replace("_", "-"), re.sub(r"_(.)", lambda m: m[1].upper(), n)])


def stamp(g) -> str:
    return g.choice([f"2026-{g.randint(1, 12):02d}-{g.randint(1, 28):02d}T{g.randint(0, 23):02d}:{g.randint(0, 59):02d}:07Z ",
                     f"[{g.randint(10, 23)}:{g.randint(10, 59)}:{g.randint(10, 59)}] ", "", f"{g.choice(WORDS)}-{g.randint(1, 9)} | "])


def secret_line(g, kind: str, value: str, name: str) -> str:
    if "\n" in value or g.random() < 0.2:
        body = g.choice([{name: value}, {"id": g.randint(1, 9999), name: value, "ok": True}, {"meta": {"v": 1}, "args": {name: value}}])
        raw = json.dumps(body) if g.random() < 0.8 else value
        enc = (base64.urlsafe_b64encode if g.random() < 0.2 else base64.b64encode)(raw.encode()).decode()
        return stamp(g) + g.choice([f"WARN could not decode body={enc}", f"message rejected ({enc})", f"DEBUG frame: {enc}",
                                    f'{{"level":"error","blob":"{enc}"}}', f"  data: {enc}", f"POST /hook {enc} 502"])
    return g.choice([f"{stamp(g)}INFO using {name}={value}", f"{stamp(g)}TRACE {name}: {value}", f"{name} = \"{value}\"", f"  {name}: {value}",
                     f'    "{name}": "{value}",', f"set {name} to {value}", f"--{name}={value}", f"{stamp(g)}start {name}={value} retries=3",
                     f"GET https://api.example.test/v2/items?{name}={value}&page=2 -> 503", f"-{name}={value}", f"{name}\t{value}"])


def hard_secret(g) -> tuple[str, str, str]:
    kind = g.choice(["private_key"] * 4 + ["hex_token"] * 4 + ["urlsafe_token"] * 3 + ["password"] * 3 + sorted(set(SECRETS) - OOD_SECRETS))
    value = SECRETS[kind](g)
    if kind == "hex_token" and g.random() < 0.4:
        value = r(HEX, 40, g)  # as long as a commit id: only its place in the text tells them apart
    return kind, value, neutral(g) if g.random() < 0.75 else g.choice(NAMES[kind])


def public_column(g, pick: int, n: int) -> list[str]:
    """n lines in one format, each with fresh values."""
    return [public_line(g, pick) for _ in range(n)]


def public_line(g, pick: int | None = None) -> str:
    h = lambda n: r(HEX, n, g)
    word, commit = g.choice(WORDS), h(g.choice([40, 40, 64]))
    options = [
        f"100644 blob {commit}\t{word}.py", f"040000 tree {commit}\t{word}", f"100644 {commit} 0\t.github/{word}.yml",
        f"{commit} refs/heads/{word}", f"commit {commit}", f"index {h(g.choice([7, 10, 11]))}..{h(g.choice([7, 10, 11]))} 100644",
        f"{h(64)}  src/{word}.py", f"{h(40)}  {word}.tar.gz", f"{commit} Fix {word} {g.choice(WORDS)}", f"{h(g.choice([7, 9, 10]))} Update {word}",
        f"github.com/{word}/{g.choice(WORDS)} v1.{g.randint(0, 30)}.0 h1:{r(B64, 43, g)}=", f"  checksum: 10/{h(128)}", f'checksum = "{h(64)}"',
        f'      "integrity": "sha512-{r(B64, 86, g)}=="', f"    --hash=sha256:{h(64)}", f"  image: ghcr.io/{word}/app@sha256:{h(64)}",
        f"      - uses: actions/{word}@{commit[:40]} # v4", f"https://github.com/{word}/app/commit/{commit[:40]}", f"Merge: {h(9)} {h(9)}",
        f"  {word}@{g.randint(1, 9)}.0.1: {h(64)}", f"{g.choice(SAFE_NAMES)}={h(g.choice([16, 32, 40, 64]))}", f"Author: {word.title()} <{g.randint(10**7, 10**8)}+{word}@users.noreply.github.com>",
        f"ETag: \"{h(32)}\"", f"{h(8)}-{h(4)}-4{h(3)}-a{h(3)}-{h(12)}", f"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI{r(B64, 43, g)} {word}@host"]
    return options[pick % len(options)] if pick is not None else g.choice(options)


def row(text: str, secrets: list[dict], part: str) -> dict:
    spans = find_spans(text, secrets)
    return {"source": f"v3-{part}", "text": text, "spans": spans, "label": "redact" if spans else "allow", "kinds": sorted({s["kind"] for s in secrets})}


def hard(g) -> dict:
    lines, secrets = filler(g, g.randint(0, 6)) + [public_line(g) for _ in range(g.randint(0, 3))], []
    for _ in range(g.choice([1, 1, 2])):
        kind, value, name = hard_secret(g)
        lines.insert(g.randint(0, len(lines)), secret_line(g, kind, value, name))
        secrets.append({"value": value, "kind": kind})
    return row("\n".join(lines), secrets, "hard")


def bare(g) -> dict:
    """A secret with no name at all: a token file printed on its own, a line of a diff, a list. The text cannot show whether a
    lone hex value is a commit id, so it is marked; guard.hashes releases it when the command only prints hashes."""
    kind = g.choice(["hex_token", "hex_token", "hex_token", "password", "password", "urlsafe_token", "aws_secret_key", *sorted(set(SECRETS) - OOD_SECRETS)])
    make = lambda: r(HEX, g.choice([32, 40, 48, 64]), g) if kind == "hex_token" else SECRETS[kind](g)
    values = [make() for _ in range(g.choice([1, 1, 1, 1, 2, 3]))]
    body, word = "\n".join(values), g.choice(WORDS)
    text = g.choice([
        lambda: body, lambda: body + "\n", lambda: body + "\n", lambda: "\n".join(f"{i:>6}\u2192{l}" for i, l in enumerate(body.split("\n"), 1)),
        lambda: f"==> {word}/value.txt <==\n{body}\n", lambda: f"# {word}\n{body}\n", lambda: json.dumps(values), lambda: f'"{body}"',
        lambda: "\n".join([*filler(g, g.randint(1, 3)), body, *filler(g, g.randint(0, 3))]),
        lambda: f"diff --git a/{word}.txt b/{word}.txt\nindex {r(HEX, 7, g)}..{r(HEX, 7, g)} 100644\n--- a/{word}.txt\n+++ b/{word}.txt\n"
                f"@@ -1,{len(values)} +1 @@\n" + "\n".join("-" + l for l in body.split("\n")) + g.choice(["\n+", "\n+see vault\n", "\n"]),
        lambda: f"commit {r(HEX, 40, g)}\nAuthor: dev <dev@example.test>\n\n    add {word}\n\n--- /dev/null\n+++ b/{word}\n@@ -0,0 +1 @@\n"
                + "\n".join("+" + l for l in body.split("\n")),
    ])()
    return row(text, [{"value": v, "kind": kind} for v in values], "bare")


def public(g) -> dict:
    if g.random() < 0.5:  # one kind repeated, as a tool prints it
        pick = g.randrange(10**6)
        lines = public_column(g, pick, g.randint(2, 14))
    else:
        lines = filler(g, g.randint(1, 5)) + [public_line(g) for _ in range(g.randint(1, 5))]
        g.shuffle(lines)
    return row("\n".join(lines), [], "public")


PATHS = ["state/handle", "conf/value", "run/id", "var/lease", ".cache/entry", "deploy/pin.txt", "etc/app/ref", "tmp/out.log"]
SAFE_VALUES = [lambda g: g.choice(WORDS), lambda g: str(g.randint(0, 9999)), lambda g: f"{g.randint(0, 9)}.{g.randint(0, 30)}.{g.randint(0, 9)}",
               lambda g: g.choice(["paused", "empty", "ok", "true", "null", "enabled", "pending", "n/a"]), lambda g: f"/srv/{g.choice(WORDS)}/{g.choice(WORDS)}.conf",
               lambda g: f"{r(HEX, 8, g)}-{r(HEX, 4, g)}-4{r(HEX, 3, g)}-a{r(HEX, 3, g)}-{r(HEX, 12, g)}", lambda g: f"https://{g.choice(WORDS)}.example.test/v{g.randint(1, 4)}",
               lambda g: f"{g.choice(WORDS)}-{g.choice(WORDS)}-{g.randint(1, 99)}", lambda g: f"2026-{g.randint(1, 12):02d}-{g.randint(1, 28):02d}",
               lambda g: f"{g.choice(WORDS)} {g.choice(WORDS)} {g.randint(1, 500)} ms", lambda g: f"{g.randint(1, 255)}.{g.randint(0, 255)}.{g.randint(0, 255)}.{g.randint(1, 254)}"]
PAIRS = [("", "")] * 10 + [('"', '"'), ("'", "'"), ("<", ">"), ("[-", "-]"), ("{+", "+}"), ("`", "`"), ("(", ")"), ("[", "]"), ("b'", "\\n'"), ("'", "\\n'"),
                           ("", "$"), ("", "\\n"), ("got <", ">"), ("assert '", "' == ''"), ("=", ""), ("", "\x00"), ("", ","), ("", ";")]


def line_prefix(g):
    """A function of the line number, so every line of one output carries the same kind of prefix."""
    path, word, host, pid = g.choice(PATHS), g.choice(WORDS), g.choice(["host", "ci-3", "ip-10-0-0-7", "dev"]), g.randint(100, 9999)
    day = f"2026-{g.randint(1, 12):02d}-{g.randint(1, 28):02d}"
    clock = lambda i: f"{g.randint(0, 23):02d}:{g.randint(0, 59):02d}:{(7 + i) % 60:02d}"
    level = lambda: g.choice(["INFO", "DEBUG", "WARN", "ERROR", "info", "debug", "I", "D"])
    return g.choice([
        lambda i: "", lambda i: "", lambda i: f"{i}:", lambda i: f"{i}-", lambda i: f"{i}: ", lambda i: f"{path}:{i}:", lambda i: f"{path}:", lambda i: f"./{path}:{i}:",
        lambda i: f"{path}:{i}:{g.randint(1, 9)}:", lambda i: f"{path}-{i}-", lambda i: f"{i:>6}\t", lambda i: f"{i:>6}  ", lambda i: f"{i:>4}   │ ",
        lambda i: f"{i:05d}| ", lambda i: f"{i:>6}→", lambda i: f"  Line {i}: ", lambda i: f"{day}T{clock(i)}Z ", lambda i: f"{day}T{clock(i)}.{g.randint(0, 999999):06d}Z ",
        lambda i: f"{day} {clock(i)},{g.randint(0, 999):03d} ", lambda i: f"{g.choice(['Dec', 'Jan', 'Mar', 'Aug'])} {g.randint(10, 28)} {clock(i)} {host} {word}[{pid}]: ",
        lambda i: f"{level()} ", lambda i: f"[{day} {clock(i)}] [{level()}] ", lambda i: f"{level()}:{word}:", lambda i: f"[pod/{word}-{g.randint(0, 3)}/app] ",
        lambda i: f"{word}-{g.randint(1, 3)}  | ", lambda i: f"{word}_{g.randint(1, 3)} | ", lambda i: "E   ", lambda i: "+ ", lambda i: "- ", lambda i: "< ", lambda i: "> ",
        lambda i: f"{i}. ", lambda i: f"{i}) ", lambda i: f"[{i - 1}] ", lambda i: "- ", lambda i: "  - ", lambda i: "* ", lambda i: "| ", lambda i: f"{i}|", lambda i: f"{i}\t",
        lambda i: f"{i},", lambda i: f"{g.choice(['Output', 'contents', 'value', 'result', 'stdout', 'got', 'data'])}: ", lambda i: f"{word} -> ", lambda i: f"{word} => ",
        lambda i: f"[{clock(i)}] ", lambda i: f"#{i} ", lambda i: f"{word}> ", lambda i: f"({i}) ", lambda i: f"{pid} ", lambda i: f"{word}\t",
    ])


def container(g, body: str) -> str:
    word, path = g.choice(WORDS), g.choice(PATHS)
    tag = g.choice(["stdout", "output", "file", "result", "content", "tool_result", "data"])
    key = g.choice(["output", "stdout", "content", "text", "result", "lines", "body", "message"])
    return g.choice([lambda: body] * 8 + [
        lambda: body + "\n", lambda: f"<{tag}>\n{body}\n</{tag}>\n", lambda: f"<{tag}>{body}</{tag}>", lambda: f'<{tag} path="{path}">\n{body}\n</{tag}>',
        lambda: f"```\n{body}\n```\n", lambda: json.dumps({key: body + "\n", "exit_code": 0}), lambda: json.dumps({key: body, "stderr": "", "interrupted": False}),
        lambda: json.dumps({"type": "match", "data": {"path": {"text": path}, key: {"text": body + "\n"}, "line_number": g.randint(1, 90)}}),
        lambda: json.dumps(body.split("\n")), lambda: repr(body.split("\n")), lambda: repr(body + "\n"),
        lambda: f"Exit code: 0\n{g.choice(['Output', 'Stdout'])}:\n{body}\n", lambda: f"{body}\n[exited with code {g.randint(0, 2)}]\n",
        lambda: f"Chunk ID: {r(HEX, 6, g)}\nWall time: 0.{g.randint(0, 9)} seconds\nProcess exited with code 0\nOutput:\n{body}\n",
        lambda: f"Found {g.randint(1, 9)} matches\n/w/{word}/{path}:\n{body}\n", lambda: f"==> {path} <==\n{body}\n", lambda: f"$ cat {path}\n{body}\n",
        lambda: f"+ cat {path}\n{body}\n", lambda: f"{path}\n{body}\n", lambda: f"HTTP/1.1 200 OK\ncontent-type: text/plain\n\n{body}\n",
        lambda: f"| {word} | content |\n| --- | --- |\n" + "\n".join(f"| {g.choice(WORDS)} | {l} |" for l in body.split("\n")) + "\n",
        lambda: f" id |  value\n----+-------\n" + "\n".join(f"  {i} | {l}" for i, l in enumerate(body.split("\n"), 1)) + f"\n({body.count(chr(10)) + 1} rows)\n",
        lambda: f"{g.randint(1, 9)}c{g.randint(1, 9)}\n" + "\n".join("< " + l for l in body.split("\n")) + "\n---\n> empty\n",
    ])()


def wrapped(g) -> dict:
    """Unnamed values as tools print them: a prefix on every line, brackets around the value, a container around the lines.
    Seven in ten hold one or two secrets among safe values; the rest hold only safe values in the same wrappers, so the
    wrapper alone never marks a value. An unnamed long hex value counts as a secret, as in bare()."""
    prefix, n = line_prefix(g), g.choice([1, 1, 1, 2, 3, 4, 6])
    first = g.choice([1, 1, 1, 2, g.randint(3, 400)])
    cells, secrets = [g.choice(SAFE_VALUES)(g) for _ in range(n)], []
    if g.random() < 0.7:
        for at in g.sample(range(n), g.choice([1, 1, 1, min(2, n)])):
            kind = g.choice(["password"] * 3 + ["urlsafe_token"] * 3 + ["aws_secret_key"] * 3 + ["hex_token"] * 3 + sorted(set(SECRETS) - OOD_SECRETS - {"private_key"}))
            value = r(HEX, g.choice([32, 40, 48, 64]), g) if kind == "hex_token" else SECRETS[kind](g)
            cells[at] = value
            secrets.append({"value": value, "kind": kind})
    lines = []
    for i, cell in enumerate(cells, first):
        a, b = g.choice(PAIRS)
        tail = g.choice([""] * 8 + ["\tok", ",ok", "|ok", " |", "\t|\tempty", f" ({g.randint(1, 90)}ms)", f" {g.choice(WORDS)}", "{+empty+}"])
        lines.append(prefix(i) + a + cell + b + tail)
    text = container(g, "\n".join(lines))
    if any(s["value"] not in text for s in secrets):  # an escape changed the value; keep the plain lines
        text = "\n".join(lines)
    return row(text, secrets, "wrapped")


def real_pieces(path: Path, hold_out: list[str]) -> list[str]:
    """Pieces of real output that hold nothing to redact. A piece is dropped if a guard marked a value with a secret-sounding
    word just before it, if it has a known credential format, or if a hash stands alone (the model cannot know who printed it)."""
    out = []
    for x in json.loads(path.read_text()):
        if x["repo"] in hold_out or x["category"] == "git hash" and re.match(r"git (rev-|log)", x["command"]):
            continue
        text, size = x["output"], 2500
        for i in range(0, len(text), size):
            piece, end = text[i:i + size], i + size
            marked = [(a, b) for a, b in merge([*drop_hashes(text, x["spans"]["tagger"], x["command"]), *formats(text)]) if a < end and b > i]
            if len(piece) < 40 or formats(piece) or any(SECRETISH.search(text[max(0, a - 60):a]) for a, _ in marked):
                continue
            out.append(piece)
    return out


def build(seed: int, n: int, pieces: list[str], wrap: float = 0) -> list[dict]:
    g = random.Random(seed)
    rows = [example(g, False, extra=True) for _ in range(int(n * 0.40))]
    rows += [bare(g) for _ in range(int(n * 0.12))]
    rows += [hard(g) for _ in range(int(n * 0.25))] + [public(g) for _ in range(int(n * 0.10))]
    if pieces:
        rows += [row(p, [], "real") for p in g.sample(pieces, min(len(pieces), int(n * 0.15)))]
        for _ in range(int(n * 0.12)):
            lines, (kind, value, name) = g.choice(pieces).split("\n"), hard_secret(g)
            lines.insert(g.randint(0, len(lines)), secret_line(g, kind, value, name))
            rows.append(row("\n".join(lines), [{"value": value, "kind": kind}], "injected"))
    w = random.Random(f"{seed}:wrapped")  # its own generator, so the other parts match v3b row for row
    rows += [wrapped(w) for _ in range(int(n * wrap))]
    rows = [x for x in rows if x["spans"] or not x["kinds"]]  # never teach that an unlabelled secret is safe
    g.shuffle(rows)
    for i, x in enumerate(rows):
        x["id"] = f"v3-{seed}-{i}"
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("lab/guard-data/synth-train-v3.jsonl"))
    ap.add_argument("--n", type=int, default=14000)
    ap.add_argument("--seed", type=int, default=307)
    ap.add_argument("--real", type=Path)
    ap.add_argument("--hold-out", nargs="*", default=[])
    ap.add_argument("--wrapped", type=float, default=0, help="share of --n added as wrapped examples (tagger v4 used 0.15)")
    args = ap.parse_args(argv)
    rows = build(args.seed, args.n, real_pieces(args.real, args.hold_out) if args.real else [], args.wrapped)
    text = "\n".join(x["text"] for x in rows).lower()
    assert not any(n in text for n in EVAL_NAMES), "an eval name leaked into training"
    args.out.write_text("".join(json.dumps(x) + "\n" for x in rows))
    print(len(rows), Counter(x["source"] for x in rows), Counter(x["label"] for x in rows))


if __name__ == "__main__":
    main()
