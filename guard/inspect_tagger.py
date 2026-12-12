"""List what a trained tagger redacts in secret-free outputs (false alarms), grouped by text."""
from __future__ import annotations

import sys
from collections import Counter

from transformers import AutoModelForTokenClassification, AutoTokenizer

from guard.evaluate import datasets
from guard.progress import RUNS
from guard.train_tagger import Tagger


def main(ds_name: str = "real: all", limit: int = 30):
    path = RUNS / "tagger" / "model"
    tagger = Tagger(AutoModelForTokenClassification.from_pretrained(path).cuda(), AutoTokenizer.from_pretrained(path), min_len=8)
    rows = datasets(__import__("pathlib").Path("lab/guard-data"))[ds_name]
    flagged = Counter()
    for r in rows:
        if r["spans"]:
            continue
        for a, b in tagger(r["text"]):
            before = r["text"][max(0, a - 30):a].split("\n")[-1]
            flagged[(r.get("tool") or r.get("format"), before[-30:], r["text"][a:b][:40])] += 1
    for (tool, before, hit), n in flagged.most_common(limit):
        print(f"{n:3} {tool:10} …{before!r} [{hit!r}]")


if __name__ == "__main__":
    main(*(sys.argv[1:2] or ["real: all"]))
