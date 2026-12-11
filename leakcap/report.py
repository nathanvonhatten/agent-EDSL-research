"""Summarize one or more flows.jsonl captures.

    python -m leakcap.report captures/run1/flows.jsonl [more.jsonl ...]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path


def read(paths: list[str]) -> list[dict]:
    rows = []
    for p in paths:
        for line in Path(p).read_text().splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def summarize(rows: list[dict]) -> str:
    out = []
    labels = sorted({r.get("label") or "-" for r in rows})
    out.append(f"{len(rows)} requests, labels: {', '.join(labels)}\n")

    by_host: dict[str, list] = defaultdict(lambda: [0, 0, ""])
    for r in rows:
        h = by_host[r["host"]]
        h[0] += 1
        h[1] += r["req_bytes"]
        h[2] = r["provider"]
    out.append(f"{'host':40} {'provider':20} {'requests':>9} {'bytes sent':>12}")
    for host, (n, b, prov) in sorted(by_host.items(), key=lambda kv: -kv[1][1]):
        out.append(f"{host:40} {prov:20} {n:>9} {b:>12,}")

    leaked = [(r, h) for r in rows for h in r["canary_hits"]]
    out.append(f"\nCanary hits: {len(leaked)} in {len({r['seq'] for r, _ in leaked})} requests")
    if leaked:
        per = Counter((h["canary_id"], h["kind"], r["host"], h["match"], h["encoding"]) for r, h in leaked)
        out.append(f"{'canary':8} {'kind':18} {'host':32} {'match':12} {'encoding':9} {'count':>5}")
        for (cid, kind, host, match, enc), n in sorted(per.items()):
            out.append(f"{cid:8} {kind:18} {host:32} {match:12} {enc:9} {n:>5}")

    ident = Counter((i["name"], r["host"]) for r in rows for i in r.get("identity_hits", []))
    reqs = Counter()
    for r in rows:
        for name in {i["name"] for i in r.get("identity_hits", [])}:
            reqs[(name, r["host"])] += 1
    out.append(f"\nPersonal identifiers sent: {len({n for n, _ in ident})} kinds in {sum(1 for r in rows if r.get('identity_hits'))} requests")
    if ident:
        out.append(f"{'identifier':20} {'host':40} {'requests':>9}")
        for (name, host), n in sorted(reqs.items()):
            out.append(f"{name:20} {host:40} {n:>9}")

    pats = Counter((p["pattern"], r["host"]) for r in rows for p in r["pattern_hits"])
    out.append(f"\nOther secret-like strings: {sum(pats.values())}")
    for (pat, host), n in sorted(pats.items()):
        out.append(f"  {pat:20} -> {host} ({n})")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="leakcap.report")
    ap.add_argument("flows", nargs="+")
    args = ap.parse_args(argv)
    print(summarize(read(args.flows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
