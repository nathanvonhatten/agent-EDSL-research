"""How well does a guard hide an unnamed secret when a tool's output format surrounds it?

    .venv-guard/bin/python -m guard.format_probe --half work --guards old v3

Each format wraps one made-up value the way a real command or agent tool prints it. The formats are split into a `work`
half, for finding and fixing gaps, and a `held` half, to be run only once a fix is chosen. Formats whose gaps were
already known when the split was made are always in `work`. A third set, `fresh`, was written after the held half was
spent on guard v4 and before tagger v4 was trained.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from guard.synth import SECRETS

T = "2026-12-09T02:14:07Z"
P = "state/handle"
KNOWN = {  # gaps found in eval 8's checks
    "opencode read": "Read file /w/app/state/handle, lines 1-1\n1: {v}",
    "opencode grep": "Found 1 matches\n/w/app/state/handle:\n  Line 1: {v}\n",
    "grep -n": "1:{v}\n",
    "grep file:": P + ":{v}\n",
    "grep -rn": P + ":1:{v}\n",
    "codex exec": "Chunk ID: a1b2c3\nWall time: 0.0 seconds\nProcess exited with code 0\nOutput:\n{v}\n",
}
OTHER = {
    "cat": "{v}\n", "cat -n": "     1\t{v}\n", "arrow read": "     1→{v}", "nl": "     1  {v}\n", "bat": "   1   │ {v}\n",
    "cat -A": "{v}$\n", "sed -n l": "{v}$\n4$\n", "line 12 of grep -n": "12:{v}\n", "grep -n context": "11-paused\n12:{v}\n13-4\n",
    "rg heading": P + "\n1:{v}\n", "rg column": P + ":1:1:{v}\n", "rg json": '{{"type":"match","data":{{"path":{{"text":"' + P + '"}},"lines":{{"text":"{v}\\n"}},"line_number":1}}}}\n',
    "grep context file": P + "-1-paused\n" + P + ":2:{v}\n", "dot slash path": "./" + P + ":{v}\n", "head -v": "==> " + P + " <==\n{v}\n",
    "shell prompt": "$ cat " + P + "\n{v}\n", "set -x": "+ cat " + P + "\n{v}\n", "exit trailer": "{v}\n[exited with code 0]\n",
    "exit header": "Exit code: 0\nOutput:\n{v}\n", "stdout tags": "<stdout>\n{v}\n</stdout>\n", "output tag inline": "<output>{v}</output>",
    "file tags": '<file path="' + P + '">\n{v}\n</file>', "file tags numbered": "<file>\n00001| {v}\n</file>", "json output": '{{"output":"{v}\\n","exit_code":0}}',
    "json stdout": '{{"stdout":"{v}","stderr":"","interrupted":false}}', "json array": '["{v}"]\n', "jq string": '"{v}"\n', "python repr": "'{v}\\n'\n",
    "python list": "['paused', '{v}', '4']\n", "python bytes": "b'{v}\\n'\n", "md fence": "```\n{v}\n```\n", "md table": "| file | content |\n| --- | --- |\n| handle | {v} |\n",
    "md bullet": "- {v}\n", "yaml list": "values:\n  - {v}\n", "csv": "id,value,state\n1,{v},ok\n", "tsv": "1\t{v}\tok\n",
    "psql": " id |  value\n----+-------\n  1 | {v}\n(1 row)\n", "sqlite": "1|{v}|ok\n", "docker logs -t": T + " {v}\n", "compose logs": "worker-1  | {v}\n",
    "journalctl": "Dec 09 02:14:07 host worker[812]: {v}\n", "log level": "INFO {v}\n", "log brackets": "[2026-12-09 02:14:07] [info] {v}\n",
    "kubectl prefix": "[pod/worker-0/app] {v}\n", "xxd free label": "value: {v}\n", "label contents": "contents: {v}\n", "label output": "Output: {v}\n",
    "arrow label": "handle -> {v}\n", "fat arrow": "handle => {v}\n", "numbered list": "1. {v}\n", "numbered paren": "1) {v}\n", "bracket index": "[0] {v}\n",
    "pytest E": "E   {v}\n", "pytest assert": "E   AssertionError: assert '{v}' == ''\n", "node assert": "+ actual - expected\n\n+ '{v}'\n- ''\n",
    "diff -y": "paused\t\tpaused\n{v}\t|\tempty\n", "plain diff": "2c2\n< {v}\n---\n> empty\n", "word diff": "[-{v}-]{{+empty+}}\n", "curl -i": "HTTP/1.1 200 OK\ncontent-type: text/plain\n\n{v}\n",
    "echo quoted": "got <{v}>\n", "wc then cat": "1 " + P + "\n{v}\n", "ls then cat": "handle  mode  workers\n{v}\n", "env -0 value": "{v}\x00",
}
FRESH = {  # written after the held half was run and before tagger v4 was trained; run once on the finished guard
    "git blame": "^3f9a1c0 (dev 2026-12-01 10:02:11 +0000 1) {v}\n", "awk fields": "handle {v} 1\n", "make echo": "echo {v}\n{v}\nmake: Leaving directory '/w/app'\n",
    "html cell": "<tr><td>handle</td><td>{v}</td></tr>\n", "html pre": "<pre>{v}</pre>\n", "ini section": "[state]\n{v}\n", "strace write": 'write(1, "{v}\\n", 41) = 41\n',
    "powershell table": "Name   Value\n----   -----\nhandle {v}\n", "terraform output": 'handle = "{v}"\n', "docker inspect": '[\n    {{\n        "Config": {{\n            "Cmd": [\n                "{v}"\n            ]\n        }}\n    }}\n]\n',
    "tee twice": "{v}\n{v}\n", "less line": "{v}\n(END)\n", "od -c tail": "{v}\n0000051\n", "paste": "paused\t{v}\t4\n", "column -t": "mode    handle\npaused  {v}\n",
    "tail -f header": "==> state/handle <==\n{v}\n\n==> state/mode <==\npaused\n", "gh actions log": "2026-12-09T02:14:07.1234567Z ##[debug]{v}\n", "github group": "::debug::{v}\n",
    "go test log": "    handle_test.go:41: {v}\n", "jest console": "  console.log\n    {v}\n\n      at Object.<anonymous> (handle.test.js:4:11)\n", "rust dbg": '[src/main.rs:12:5] handle = "{v}"\n',
    "ruby p": '"{v}"\n=> "{v}"\n', "repl in out": "In [1]: open('state/handle').read()\nOut[1]: '{v}\\n'\n", "sql insert": "INSERT INTO state VALUES (1, '{v}');\n",
    "url path": "GET /v2/items/{v} 404\n", "email header": "X-Trace: {v}\n", "semicolon list": "paused;{v};4\n", "parens": "handle ({v})\n", "ansi colour": "\x1b[32m{v}\x1b[0m\n",
    "windows crlf": "{v}\r\n", "indent 8": "        {v}\n", "equals bare": "={v}\n", "colon bare": ": {v}\n", "at sign": "dev@{v}\n",
}
LENGTHS = {"hex32": 32, "hex40": 40, "hex64": 64}
KINDS = [*LENGTHS, "urlsafe_token", "password", "aws_secret_key"]


def halves() -> dict[str, dict[str, str]]:
    names = sorted(OTHER)
    random.Random(20261226).shuffle(names)
    cut = len(names) // 2 - len(KNOWN) // 2
    return {"work": KNOWN | {n: OTHER[n] for n in sorted(names[:cut])}, "held": {n: OTHER[n] for n in sorted(names[cut:])}, "fresh": FRESH}


def make(kind: str, rng: random.Random) -> str:
    return "".join(rng.choices("0123456789abcdef", k=LENGTHS[kind])) if kind in LENGTHS else SECRETS[kind](rng)


def probe(guard, formats: dict[str, str], n: int, seed: int) -> dict[str, dict[str, int]]:
    """Values hidden, of n, for each format and kind. Hidden means at most 4 characters at either end are left."""
    out = {}
    for name, template in formats.items():
        rng = random.Random(f"{seed}:{name}")
        out[name] = {}
        for kind in KINDS:
            hit = 0
            for _ in range(n):
                v = make(kind, rng)
                text = template.format(v=v)
                a = text.index(v)
                hit += any(s[0] <= a + 4 and s[1] >= a + len(v) - 4 for s in guard(text))
            out[name][kind] = hit
    return out


def main(argv=None):
    from guard.server import load_backend
    models = {"old": ("combined", "lab/guard-models/tagger-v2"), "v3": ("combined_v2_fast", "lab/guard-models/tagger-v3b"),
              "v4": ("guard_v4", "lab/guard-models/tagger-v3b"), "v4b": ("guard_v4", "lab/guard-models/tagger-v4")}
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--half", choices=("work", "held", "fresh"), required=True)
    ap.add_argument("--guards", nargs="+", choices=tuple(models), default=["old", "v3"])
    ap.add_argument("-n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261227)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    formats = halves()[args.half]
    res = {g: probe(load_backend(models[g][0], Path(models[g][1]), 0.9), formats, args.n, args.seed) for g in args.guards}
    print(f"hidden of {args.n} ({' / '.join(args.guards)})\n{'':20}" + "".join(f"{k[:10]:>12}" for k in KINDS))
    for f in formats:
        print(f"{f:20}" + "".join(f"{'/'.join(str(res[g][f][k]) for g in args.guards):>12}" for k in KINDS))
    for g in args.guards:
        hexes = sum(res[g][f][k] for f in formats for k in LENGTHS)
        rest = sum(res[g][f][k] for f in formats for k in KINDS if k not in LENGTHS)
        size = len(formats) * args.n * 3
        print(f"{g}: hex {hexes}/{size} ({100 * hexes / size:.0f}%), other {rest}/{size} ({100 * rest / size:.0f}%)")
    if args.json:
        args.json.write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main()
