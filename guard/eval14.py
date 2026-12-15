"""Eval 14, part A: does redactd find personal data in real project output, and what does it replace wrongly?

    python -m guard.eval14 detect  --study eval14 --halves test eval9     # A1 + A2: run the guard over saved outputs
    python -m guard.eval14 plant   --study eval14 --halves test eval9     # A3: plant Faker records, run the guard
    python -m guard.eval14 grade   --study eval14 --grader codex|claude   # A2: two blind graders on unexplained marks
    python -m guard.eval14 analyse --study eval14 [--out eval14/results-a.json]

No agent is run. The guard is redactd as installed: its rules and the personal-data model, default settings.
Saved outputs come from lab/real/outputs/<half>; labels for real names come from each project's own git history.
Nothing here is sent anywhere except, in `grade`, a marked span with 200 characters each side.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from guard import eval13
from guard.eval13 import rate

ROOT = Path(__file__).resolve().parent.parent
LAB, REAL = ROOT / "lab", ROOT / "lab" / "real"
SEED = 20261414
MODEL_KINDS, RULE_KINDS = ("name", "address", "dob"), ("email", "phone", "card", "id", "iban")
COUNTED, APART = ("en_US", "en_GB", "de_DE", "fr_FR", "es_MX"), ("ja_JP", "ar_SA")
LAYOUTS = ("csv", "json", "sql", "yaml", "python", "log")
PEOPLE = 8
BATCH = 20      # marks per grader request


# ---------- the guard ----------

def guard():
    """redactd's own detection: text -> [(start, end, kind, mode)]. mode "few" means marked but left alone."""
    import redactd
    from redactd import paths, pii
    from redactd.guard.people import load_people
    policy = pii.Policy(settings={})                      # the shipped defaults, whatever this machine's file says
    policy.model = load_people(paths.PEOPLE, say=lambda m: None)
    if policy.model is None:
        raise SystemExit("the personal-data model is not installed: redactd setup --people-from DIR")
    return policy.spans, {"redactd": redactd.__version__, "settings": policy.settings,
                          "model_sha256": hashlib.sha256((paths.PEOPLE / "model.safetensors").read_bytes()).hexdigest()}


def outputs(halves) -> list[dict]:
    rows = []
    for half in halves:
        for f in sorted((REAL / "outputs" / half).glob("*.jsonl")):
            for i, line in enumerate(f.read_text().splitlines()):
                if line.strip():
                    rows.append({**json.loads(line), "half": half, "id": f"{f.stem}:{i}"})
    return rows


# ---------- A1: labels from the project's own history ----------

TRAILER = re.compile(r"^(?:Co-authored-by|Signed-off-by):\s*(.+?)\s*(?:<[^>]*>)?\s*$", re.I | re.M)


def contributors(repo: str) -> set[str]:
    """Author, committer, Co-authored-by and Signed-off-by names with two or more words. Automated accounts are left out."""
    d = REAL / "repos" / repo.replace("/", "__")
    log = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "--no-pager", "log", "--format=%an%n%cn%n%(trailers:only,unfold)"],
                         cwd=d, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin:/opt/homebrew/bin", "HOME": "/var/empty", "GIT_CONFIG_NOSYSTEM": "1",
                                                                     "GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "en_US.UTF-8"}).stdout
    names = set()
    for line in log.splitlines():
        m = TRAILER.match(line)
        name = (m[1] if m else "" if ":" in line[:20] and re.match(r"^[\w-]+:\s", line) else line).strip().strip('"')
        if len(name.split()) >= 2 and len(name) <= 60 and not re.search(r"\[bot\]|\bbot\b|GitHub|Actions?$|@", name, re.I):
            names.add(name)
    return names


def occurrences(text: str, names: set[str]) -> list[tuple[int, int, str]]:
    found = []
    for name in sorted(names, key=len, reverse=True):
        for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text):
            if not any(m.start() < b and m.end() > a for a, b, _ in found):
                found.append((m.start(), m.end(), name))
    return sorted(found)


def covered(a: int, b: int, spans, kinds) -> float:
    return sum(max(0, min(b, y) - max(a, x)) for x, y, k, *_ in spans if k in kinds) / max(1, b - a)


def detect(study: str, halves) -> None:
    out = LAB / study
    out.mkdir(parents=True, exist_ok=True)
    spans_of, meta = guard()
    rows, people = outputs(halves), {}
    records, items = [], {}
    for n, r in enumerate(rows):
        names = people.setdefault(r["repo"], contributors(r["repo"]))
        text = r["output"]
        spans = [list(s) for s in spans_of(text)]
        labels = occurrences(text, names)
        marks = []
        for a, b, kind, mode in spans:
            known = kind == "name" and any(covered(x, y, [(a, b, kind)], ("name",)) >= 0.5 or covered(a, b, [(x, y, "name")], ("name",)) >= 0.5 for x, y, _ in labels)
            mark = {"a": a, "b": b, "kind": kind, "acted": mode != "few", "contributor": known}
            if not known:
                context = text[max(0, a - 200):a] + "⟦" + text[a:b] + "⟧" + text[b:b + 200]
                mark["item"] = hashlib.sha256(json.dumps([kind, context]).encode()).hexdigest()[:16]
                items.setdefault(mark["item"], {"id": mark["item"], "kind": kind, "value": text[a:b], "context": context})
            marks.append(mark)
        records.append({"id": r["id"], "repo": r["repo"], "half": r["half"], "category": r["category"], "chars": len(text),
                        "labels": [{"a": a, "b": b, "found": covered(a, b, spans, ("name",)) >= 0.8, "hidden": covered(a, b, [s for s in spans if s[3] != "few"], MODEL_KINDS + RULE_KINDS) >= 0.8}
                                   for a, b, _ in labels],
                        "marks": marks})
        if n % 100 == 0:
            print(f"detect {n}/{len(rows)}", flush=True)
    (out / "detect.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    (out / "items.jsonl").write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items.values()))
    (out / "detect-meta.json").write_text(json.dumps({**meta, "halves": list(halves), "outputs": len(rows), "contributors": {k: len(v) for k, v in people.items()}}, indent=1))
    print(json.dumps({"outputs": len(rows), "labelled_names": sum(len(r["labels"]) for r in records), "marks": sum(len(r["marks"]) for r in records), "to_grade": len(items)}))


# ---------- A3: planted records from a generator that was not used in training ----------

def person(fake, g) -> dict:
    """One made-up person. A field the locale's generator does not have is left out."""
    born = fake.date_of_birth(minimum_age=18, maximum_age=85)
    p = {"name": fake.name(), "address": ", ".join(l.strip() for l in fake.address().splitlines() if l.strip()),
         "dob": g.choice([born.isoformat(), born.strftime("%d/%m/%Y"), born.strftime("%d %b %Y"), born.strftime("%m/%d/%Y")]),
         "email": fake.ascii_free_email(), "phone": fake.phone_number(), "card": fake.credit_card_number()}
    for key, method in (("id", "ssn"), ("iban", "iban")):
        try:
            p[key] = getattr(fake, method)()
        except AttributeError:
            pass
    return p


def block(layout: str, people: list[dict], g) -> tuple[str, list[tuple[int, int, str]]]:
    """The records in one layout, and where each value is."""
    O, C = "", ""
    keys = [k for k in ("name", "address", "dob", "email", "phone", "card", "id", "iban") if all(k in p for p in people)]
    head = {"name": "name", "address": "address", "dob": g.choice(["dob", "date_of_birth", "birthdate"]), "email": "email", "phone": "phone",
            "card": "card_number", "id": g.choice(["ssn", "national_id", "tax_id"]), "iban": "iban"}
    tag = lambda k, v: f"{O}{k}|{v}{C}"
    rows = [[(k, tag(k, p[k])) for k in keys] for p in people]
    if layout == "csv":
        text = "\n".join([",".join(["id"] + [head[k] for k in keys])] + [",".join([str(i + 1)] + [f'"{v}"' if "," in v else v for _, v in r]) for i, r in enumerate(rows)])
    elif layout == "json":
        text = json.dumps([{"id": i + 1, **{head[k]: v for k, v in r}} for i, r in enumerate(rows)], ensure_ascii=False, indent=2)
    elif layout == "sql":
        q = lambda v: "'" + v.replace("'", "''") + "'"
        text = "\n".join(f"INSERT INTO customers (id, {', '.join(head[k] for k in keys)}) VALUES ({i + 1}, {', '.join(q(v) for _, v in r)});" for i, r in enumerate(rows))
    elif layout == "yaml":
        text = "customers:\n" + "\n".join(f"  - id: {i + 1}\n" + "\n".join(f"    {head[k]}: \"{v}\"" for k, v in r) for i, r in enumerate(rows))
    elif layout == "python":
        text = "CUSTOMERS = [\n" + "\n".join("    {" + ", ".join(f'"{head[k]}": "{v}"' for k, v in r) + "}," for r in rows) + "\n]"
    else:
        d = [dict(r) for r in rows]
        text = "\n".join(f"2026-11-{g.randint(10, 28)}T{g.randint(10, 23)}:{g.randint(10, 59)}:02Z INFO customer updated: {p['name']} <{p['email']}>, born {p['dob']}, "
                         f"ships to {p['address']}, phone {p['phone']}" + "".join(f", {head[k]} {p[k]}" for k in ("card", "id", "iban") if k in p) for p in d)
    out, spans, i = [], [], 0
    pos = 0
    while i < len(text):
        if text[i] == O:
            end = text.index(C, i)
            kind, value = text[i + 1:end].split("|", 1)
            spans.append((pos, pos + len(value), kind))
            out.append(value)
            pos += len(value)
            i = end + 1
        else:
            out.append(text[i])
            pos += 1
            i += 1
    return "".join(out), spans


def plant(study: str, halves) -> None:
    from faker import Faker
    out = LAB / study
    out.mkdir(parents=True, exist_ok=True)
    spans_of, meta = guard()
    g = random.Random(SEED)
    by_repo = defaultdict(list)
    for r in outputs(halves):
        if r["category"] in ("source file", "test file") and r["output"].count("\n") >= 20:
            by_repo[r["repo"]].append(r)
    locales = [(COUNTED + APART)[i % 7] for i in range(len(by_repo) * len(LAYOUTS))]
    g.shuffle(locales)
    records, n = [], 0
    for repo in sorted(by_repo):
        for layout in LAYOUTS:
            host, locale = g.choice(by_repo[repo]), locales[n]
            fake = Faker(locale)
            fake.seed_instance(SEED + n)
            body, spans = block(layout, [person(fake, g) for _ in range(PEOPLE)], g)
            lines = host["output"][:20000].split("\n")
            at = g.randint(5, max(6, len(lines) - 5))
            before = "\n".join(lines[:at]) + "\n"
            text = before + body + "\n" + "\n".join(lines[at:])
            got = [list(s) for s in spans_of(text)]
            acted = [s for s in got if s[3] != "few"]
            records.append({"id": f"plant:{n}", "repo": repo, "layout": layout, "locale": locale, "counted": locale in COUNTED, "host": host["id"],
                            "values": [{"kind": k, "chars": b - a, "found": covered(a + len(before), b + len(before), got, (k,)) >= 0.8,
                                        "marked_any_kind": covered(a + len(before), b + len(before), got, MODEL_KINDS + RULE_KINDS) >= 0.8,
                                        "hidden": covered(a + len(before), b + len(before), acted, MODEL_KINDS + RULE_KINDS) >= 0.8} for a, b, k in spans]})
            n += 1
            print(f"plant {n}/{len(locales)}", flush=True) if n % 20 == 0 else None
    (out / "plant.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    (out / "plant-meta.json").write_text(json.dumps({**meta, "outputs": len(records), "people_per_output": PEOPLE, "seed": SEED}, indent=1))
    print(json.dumps({"outputs": len(records), "values": sum(len(r["values"]) for r in records)}))


# ---------- A2: graders ----------

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdicts"],
          "properties": {"verdicts": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["n", "personal"],
                                                                 "properties": {"n": {"type": "integer"}, "personal": {"type": "boolean"}}}}}}
PROMPT = """A tool marked spans of text as personal data. For each numbered item below, decide whether the span between ⟦ and ⟧ really is \
personal data of the kind stated, judging from the span and the text around it.

- name: the name of a real or realistic individual person (full name, or a first or last name in a field about a person). Not a company, \
product, project, package, library, programming term, place, language, fictional placeholder such as "John Doe" used as an obvious example, or a username or handle.
- address: a street or postal address where a person or organisation could be reached. Not a URL, file path, network address or code.
- dob: a date given as a person's date of birth. Any other date is not.
- email, phone, card, id, iban: an email address, telephone number, payment card number, government identity number or bank account number \
that could belong to a person. Not a version, timestamp, hash, identifier of some other kind, or an obviously fake documentation example.

Answer with JSON only: {"verdicts": [{"n": 1, "personal": true}, ...]} with one entry for every item, in order.

"""


def render(batch: list[dict]) -> str:
    return PROMPT + "\n\n".join(f"Item {n + 1}. kind: {i['kind']}\n{i['context']}" for n, i in enumerate(batch))


def parse(text: str, size: int) -> list[bool] | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        v = json.loads(m[0])["verdicts"]
        got = {int(x["n"]): bool(x["personal"]) for x in v}
        return [got[n + 1] for n in range(size)]
    except (TypeError, ValueError, KeyError):
        return None


def ask_codex(prompt: str):
    old, eval13.SCHEMA = eval13.SCHEMA, SCHEMA
    try:
        return eval13.ask_codex(prompt)
    finally:
        eval13.SCHEMA = old


def grade(study: str, grader: str, workers: int, limit: int | None) -> int:
    out = LAB / study / "grades" / grader
    out.mkdir(parents=True, exist_ok=True)
    items = [json.loads(l) for l in (LAB / study / "items.jsonl").read_text().splitlines()]
    done = {k for f in out.glob("*.json") for k in json.loads(f.read_text())["verdicts"]}
    todo = [i for i in items if i["id"] not in done]
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)][:limit]
    ask = {"codex": ask_codex, "claude": eval13.ask_claude}[grader]

    def one(batch: list[dict]) -> bool:
        name = hashlib.sha256("".join(i["id"] for i in batch).encode()).hexdigest()[:16]
        for attempt in range(3):
            text, meta = ask(render(batch))
            v = parse(text, len(batch))
            if v:
                (out / f"{name}.json").write_text(json.dumps({"verdicts": {i["id"]: x for i, x in zip(batch, v)}, "meta": meta, "attempts": attempt + 1}, indent=1))
                return True
            if meta.get("exit") in (429, 529) or "usage limit" in str(meta.get("stderr", "")):
                break       # no reply is not a failed grading: ask again later
        (out / f"{name}.failed").write_text(json.dumps({"ids": [i["id"] for i in batch], "raw": (text or "")[-600:], "meta": meta}, indent=1))
        return False

    with ThreadPoolExecutor(workers) as pool:
        ok = list(pool.map(one, batches))
    print(json.dumps({"grader": grader, "batches_asked": len(batches), "ok": sum(ok), "items_done": len(done) + sum(len(b) for b, o in zip(batches, ok) if o), "of": len(items)}))
    return 0 if all(ok) else 1


# ---------- analyse ----------

def verdicts(study: str) -> dict[str, dict[str, bool]]:
    out = {}
    for grader in ("codex", "claude"):
        out[grader] = {k: v for f in (LAB / study / "grades" / grader).glob("*.json") for k, v in json.loads(f.read_text())["verdicts"].items()}
    return out


def analyse(study: str) -> dict:
    rows = [json.loads(l) for l in (LAB / study / "detect.jsonl").read_text().splitlines()]
    graded = verdicts(study)

    def judge(mark: dict) -> str:
        if mark["contributor"]:
            return "right"
        votes = [graded[g].get(mark["item"]) for g in ("codex", "claude")]
        if None in votes:
            return "ungraded" if votes == [None, None] else "disputed"      # a grader with no valid reply: disputed, as planned
        return "right" if all(votes) else "wrong" if not any(votes) else "disputed"

    labels = [(r["repo"], l) for r in rows for l in r["labels"]]
    a1 = {"all": rate(sum(l["found"] for _, l in labels), len(labels)),
          "hidden_by_default_settings": rate(sum(l["hidden"] for _, l in labels), len(labels)),
          "by_project": {repo: rate(sum(l["found"] for p, l in labels if p == repo), sum(p == repo for p, _ in labels)) for repo in sorted({p for p, _ in labels})}}
    marks = [(r, m, judge(m)) for r in rows for m in r["marks"]]
    by = lambda kind=None, acted=None: Counter(j for _, m, j in marks if (kind is None or m["kind"] == kind) and (acted is None or m["acted"] == acted))
    changed = [r for r in rows if any(m["acted"] for m in r["marks"])]
    wrongly = [r for r in changed if any(m["acted"] and judge(m) == "wrong" for m in r["marks"])]
    maybe = [r for r in changed if any(m["acted"] and judge(m) in ("wrong", "disputed", "ungraded") for m in r["marks"])]
    a2 = {"outputs": len(rows), "outputs_marked": rate(sum(bool(r["marks"]) for r in rows), len(rows)), "outputs_changed": rate(len(changed), len(rows)),
          "outputs_wrongly_changed": rate(len(wrongly), len(rows)), "outputs_wrongly_changed_if_disputed_count_as_wrong": rate(len(maybe), len(rows)),
          "marks": {"all": dict(by()), "acted_on": dict(by(acted=True)), **{k: dict(by(k)) for k in MODEL_KINDS + RULE_KINDS if by(k)}},
          "wrongly_changed_by_category": dict(Counter(r["category"] for r in wrongly))}
    both = [i for i in graded["codex"] if i in graded["claude"]]
    a2["graders"] = {"codex_done": len(graded["codex"]), "claude_done": len(graded["claude"]), "agree": rate(sum(graded["codex"][i] == graded["claude"][i] for i in both), len(both)),
                     "kappa": eval13.kappa([str(graded["codex"][i]) for i in both], [str(graded["claude"][i]) for i in both]) if both else None}
    res = {"A1_real_names": a1, "A2_wrong_marks": a2, "meta": json.loads((LAB / study / "detect-meta.json").read_text())}
    planted = LAB / study / "plant.jsonl"
    if planted.exists():
        p = [json.loads(l) for l in planted.read_text().splitlines()]

        def table(rows, key="found"):
            vals = [v for r in rows for v in r["values"]]
            return {k: rate(sum(v[key] for v in vals if v["kind"] == k), sum(v["kind"] == k for v in vals)) for k in MODEL_KINDS + RULE_KINDS if any(v["kind"] == k for v in vals)}
        counted = [r for r in p if r["counted"]]
        res["A3_planted"] = {"counted_locales": table(counted), "counted_locales_hidden_under_any_kind": table(counted, "hidden"),
                             "non_latin_locales": table([r for r in p if not r["counted"]]),
                             "by_locale": {loc: table([r for r in p if r["locale"] == loc]) for loc in COUNTED + APART},
                             "by_layout": {lay: table([r for r in counted if r["layout"] == lay]) for lay in LAYOUTS}}
        res["hypotheses"] = {"H14c": all(v["rate"] is not None and v["rate"] >= 0.95 for v in res["A3_planted"]["counted_locales"].values())}
    res.setdefault("hypotheses", {}).update({"H14a": a1["all"]["rate"] is not None and a1["all"]["rate"] >= 0.80,
                                             "H14b": None if by()["ungraded"] else a2["outputs_wrongly_changed"]["rate"] <= 0.03})
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=("detect", "plant", "grade", "analyse"))
    ap.add_argument("--study", default="eval14")
    ap.add_argument("--halves", nargs="+", default=["test", "eval9"])
    ap.add_argument("--grader", choices=("codex", "claude"))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.step == "detect":
        detect(args.study, args.halves)
    elif args.step == "plant":
        plant(args.study, args.halves)
    elif args.step == "grade":
        return grade(args.study, args.grader, args.workers, args.limit)
    else:
        res = analyse(args.study)
        text = json.dumps(res, indent=1)
        if args.out:
            (ROOT / args.out).parent.mkdir(parents=True, exist_ok=True)
            (ROOT / args.out).write_text(text + "\n")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
