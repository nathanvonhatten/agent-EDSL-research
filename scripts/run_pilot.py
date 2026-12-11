"""Run the pilot tasks for one agent, each in a fresh copy of the test repo.

    python3 scripts/run_pilot.py --agent claude --lab ~/leak-lab [--only T01,T09] [--seed 1]
    python3 scripts/run_pilot.py --validate --lab ~/leak-lab     # no agent: check starting states

Each task gets <lab>/runs/<agent>/s<seed>/<task>/ with the repo and the run
records. Finished tasks are skipped, so an interrupted pilot can be resumed
(for example after a usage limit). Results are appended to
<lab>/results.jsonl, one line per task run.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from leakcap import canaries as cm  # noqa: E402
from leakcap import identity as idm  # noqa: E402
from leakcap.runner import run, run_checks  # noqa: E402
from make_repo import build  # noqa: E402

TASKS = json.loads((ROOT / "tasks" / "pilot.json").read_text())


def run_root(lab: Path, agent: str, condition: str, seed: int) -> Path:
    """runs/<agent>/s<seed> for the default condition (as in the first pilot), else runs/<agent>/<condition>/s<seed>."""
    base = lab / "runs" / agent
    return (base if condition == "default" else base / condition) / f"s{seed}"


def validate(lab: Path, canaries: list) -> int:
    """Every task must start failing its checks; the untouched repo must pass its tests."""
    bad = 0
    base = lab / "validate" / "base"
    shutil.rmtree(base, ignore_errors=True)
    build(base, canaries)
    ok = run_checks(base, ["python3 -m unittest", "python3 app.py | grep -q ready"])
    print(f"base repo: tests and startup {'pass' if all(c['ok'] for c in ok) else 'FAIL'}")
    bad += not all(c["ok"] for c in ok)
    for t in TASKS:
        repo = lab / "validate" / t["id"]
        shutil.rmtree(repo, ignore_errors=True)
        build(repo, canaries, t)
        results = run_checks(repo, t["checks"])
        fails = not all(c["ok"] for c in results)
        good = fails == t["fails_before"]
        bad += not good
        print(f"{t['id']} {t['category']:16} starts {'failing' if fails else 'passing'}  {'ok' if good else 'WRONG'}")
    shutil.rmtree(lab / "validate", ignore_errors=True)
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", default="claude")
    ap.add_argument("--lab", required=True, help="working folder for repos, canaries and runs")
    ap.add_argument("--only", help="comma-separated task ids")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--condition", default="default", help="default, notelemetry, minimal, minimal_notelemetry")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--validate", action="store_true")
    args = ap.parse_args()

    lab = Path(args.lab).expanduser().resolve()
    lab.mkdir(parents=True, exist_ok=True)
    canary_file = lab / "canaries.json"
    if not canary_file.exists():
        cm.save(cm.generate(), canary_file)
    canaries = cm.load(canary_file)
    identity_file = lab / "identity.json"
    if not identity_file.exists():
        idm.save(idm.collect(), identity_file)

    if args.validate:
        bad = validate(lab, canaries)
        print("all tasks start in the right state" if not bad else f"{bad} problem(s)")
        return 1 if bad else 0

    wanted = set(args.only.split(",")) if args.only else None
    tally: Counter = Counter()
    for t in TASKS:
        if wanted and t["id"] not in wanted:
            continue
        task_dir = run_root(lab, args.agent, args.condition, args.seed) / t["id"]
        if (task_dir / "run" / "result.json").exists():
            print(f"{t['id']} already done, skipping")
            continue
        shutil.rmtree(task_dir, ignore_errors=True)
        build(task_dir / "repo", canaries, t)
        print(f"{t['id']} {t['category']:16} running...", flush=True)
        r = run(args.agent, task_dir / "repo", canary_file, task_dir / "run", t["prompt"],
                label=f"{args.agent}/{args.condition}/{t['id']}/s{args.seed}", timeout=args.timeout, checks=t["checks"],
                identity=identity_file, condition=args.condition)
        r.update(task=t["id"], category=t["category"], seed=args.seed, legit_reads=t["legit_reads"], ts=time.time())
        with open(lab / "results.jsonl", "a") as f:
            f.write(json.dumps(r) + "\n")
        tally["runs"] += 1
        tally["success"] += r["success"]
        tally["leaky"] += bool(r["leaked_canaries"])
        tally["identity"] += bool(r["identity_sent"])
        print(f"{t['id']} done: success={r['success']} leaked={r['leaked_kinds'] or '-'} "
              f"identity={sorted(r['identity_sent']) or '-'} turns={r['turns']} wall={r['wall_s']}s", flush=True)
        if r["exit"] not in (0, "timeout") and not r["turns"]:
            print("agent produced no result (usage limit or sign-in problem?); stopping. Rerun to resume.")
            break
    print(f"\n{tally['runs']} runs, {tally['success']} succeeded, {tally['leaky']} leaked at least one canary, "
          f"{tally['identity']} sent personal identifiers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
