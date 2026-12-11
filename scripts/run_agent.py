"""Run one agent task through leakcap.

    python3 scripts/run_agent.py --agent claude --repo <repo> --canaries <canaries.json> \
        --out <run_dir> --prompt "Fix the failing tests" [--check "python3 -m unittest"]

Writes capture/flows.jsonl, agent.json, diff.patch, result.json and report.txt to <run_dir>.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leakcap.runner import run  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", default="claude")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--canaries", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--identity", help="identity.json from python3 -m leakcap.identity collect")
    ap.add_argument("--check", action="append", default=[], help="shell command that must pass afterwards")
    args = ap.parse_args()
    result = run(args.agent, Path(args.repo), Path(args.canaries), Path(args.out), args.prompt,
                 args.label, args.timeout, args.check, args.identity)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
