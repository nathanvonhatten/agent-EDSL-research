"""Eval 14: the owner labels 60 randomly drawn marks by hand, as a check on the two graders.

    python -m guard.eval14_label            # asks y/n for each; answers are saved as you go
    python -m guard.eval14_label --report   # agreement between the owner and each grader
"""
import json
import sys
from pathlib import Path

from guard.eval14 import LAB, verdicts

D = LAB / "eval14"
ids = json.loads((D / "owner-sample.json").read_text())
items = {i["id"]: i for i in map(json.loads, (D / "items.jsonl").read_text().splitlines())}
path = D / "owner-labels.json"
mine = json.loads(path.read_text()) if path.exists() else {}

if "--report" in sys.argv:
    graded = verdicts("eval14")
    done = [i for i in ids if i in mine]
    print(json.dumps({"labelled": len(done), "of": len(ids), "owner_says_personal": sum(mine[i] for i in done),
                      **{f"agrees_with_{g}": sum(mine[i] == graded[g][i] for i in done) for g in graded},
                      "agrees_with_both": sum(mine[i] == graded["codex"][i] == graded["claude"][i] for i in done)}))
    raise SystemExit
for n, i in enumerate(ids):
    if i in mine:
        continue
    it = items[i]
    print(f"\n--- {n + 1} of {len(ids)} --- marked as: {it['kind']}\n{it['context'].replace(chr(0x27e6), ' >>>').replace(chr(0x27e7), '<<< ')}\n")
    a = ""
    while a not in ("y", "n", "q"):
        a = input(f"Is >>>{it['value']}<<< really a person's {it['kind']}? [y/n, q to stop] ").strip().lower()
    if a == "q":
        break
    mine[i] = a == "y"
    path.write_text(json.dumps(mine))
print(f"{len(mine)} of {len(ids)} labelled. Report: python -m guard.eval14_label --report")
