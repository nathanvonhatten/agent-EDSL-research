"""Re-scan saved captures for personal identifiers and update the run records.

    python3 scripts/rescore.py --lab lab

For runs captured before identity tracking existed. Needs saved bodies
(leakcap_save_bodies=true). URLs were stored without their query strings, so
identifiers sent only in a query string are missed here (live capture sees them).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from leakcap import identity as idm  # noqa: E402
from leakcap.detect import find_identity  # noqa: E402
from leakcap.report import read  # noqa: E402
from leakcap.runner import identity_summary  # noqa: E402


def rescore_run(run_dir: Path, identity: list[dict]) -> dict | None:
    flows = run_dir / "capture" / "flows.jsonl"
    result_file = run_dir / "result.json"
    if not flows.exists() or not result_file.exists():
        return None
    rows = read([str(flows)])
    for r in rows:
        body = (run_dir / "capture" / r["body_file"]).read_bytes() if r.get("body_file") else b""
        r["identity_hits"] = [asdict(h) for h in find_identity(body, r["path"], identity)]
    flows.write_text("".join(json.dumps(r) + "\n" for r in rows))
    result = json.loads(result_file.read_text())
    result["identity_sent"] = identity_summary(rows)
    result_file.write_text(json.dumps(result, indent=2))
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    args = ap.parse_args()
    lab = Path(args.lab).resolve()
    identity_file = lab / "identity.json"
    if not identity_file.exists():
        idm.save(idm.collect(), identity_file)
    identity = idm.load(identity_file)

    results_file = lab / "results.jsonl"
    lines = [json.loads(l) for l in results_file.read_text().splitlines() if l.strip()]
    for line in lines:
        cond = line.get("condition", "default")
        base = lab / "runs" / line["agent"]
        run_dir = (base if cond == "default" else base / cond) / f"s{line['seed']}" / line["task"] / "run"
        updated = rescore_run(run_dir, identity)
        if updated:
            line["identity_sent"] = updated["identity_sent"]
    results_file.write_text("".join(json.dumps(l) + "\n" for l in lines))
    print(f"rescored {len(lines)} runs with {len(identity)} identifiers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
