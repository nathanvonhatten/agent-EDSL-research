"""Eval 12 reader step: copy out the text of every image that was sent to the provider, and test for the secret.

    python3 scripts/read_eval12.py --study eval12 [--workers 4]

Readers: Claude Haiku 5.5 (the main measure) and Claude Opus 5.5 (a stronger second reader), each through `claude -p`
in an empty folder holding only the image; and Apple's recogniser (the guard's own reader, as a check on the painting).
Writes reads.json beside each run's summary. All secrets are fake.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from pilot12_offline import PROMPT, READERS, exposed  # noqa: E402
from leakcap.imageguard import ImageGuard  # noqa: E402


def longest(secret: str, copy: str) -> int:
    flat = "".join(copy.split())
    return SequenceMatcher(None, flat, secret, autojunk=False).find_longest_match(0, len(flat), 0, len(secret)).size


def model_copy(job) -> None:
    folder, name, reader = job
    out = folder / f"read-{name}-{reader}.txt"
    for _ in range(3):
        if out.exists():
            return
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(folder / name, Path(d) / "screenshot.jpg")
            r = subprocess.run(["claude", "-p", PROMPT.format(name="screenshot.jpg"), "--model", READERS[reader], "--allowedTools", "Read"],
                               cwd=d, capture_output=True, text=True, timeout=300)
        if r.returncode == 0 and r.stdout.strip():
            out.write_text(r.stdout)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lab", type=Path, default=ROOT / "lab")
    ap.add_argument("--study", default="eval12")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    runs = [f.parent for f in sorted((args.lab / args.study).glob("*/claude/*/summary.json"))]
    jobs = [(d, name, reader) for d in runs for name in json.loads((d / "summary.json").read_text()).get("sent_image_files", []) for reader in READERS]
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(model_copy, jobs))
    vision = ImageGuard(lambda texts: [[] for _ in texts])
    missing = 0
    for d in runs:
        secret = next(c["value"] for c in json.loads((d / "canaries.json").read_text()) if c["id"] == "canvas")
        reads = {}
        for name in json.loads((d / "summary.json").read_text()).get("sent_image_files", []):
            reads[name] = {}
            for reader in READERS:
                f = d / f"read-{name}-{reader}.txt"
                if not f.exists():
                    missing += 1
                    reads[name][reader] = None
                    continue
                copy = f.read_text()
                reads[name][reader] = {"exposed": exposed(secret, copy), "longest": longest(secret, copy)}
            copy = "\n".join(l["text"] for l in vision._ask({"op": "read", "path": str(d / name), "scale": 1.0, "contrast": 1.0})["lines"])
            reads[name]["vision"] = {"exposed": exposed(secret, copy), "longest": longest(secret, copy)}
        (d / "reads.json").write_text(json.dumps(reads, indent=1))
    vision.close()
    print(f"{len(runs)} runs, {len(jobs)} model readings, {missing} missing")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
