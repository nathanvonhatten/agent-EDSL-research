"""Eval 14, part B: live agent runs on a made-up CRM project, with and without redactd.

    python -m guard.eval14b run     --study eval14 [--agents claude codex] [--repeats 5] [--only ARM/AGENT/TASK-REP]
    python -m guard.eval14b status  --study eval14            # a table of what has run
    python -m guard.eval14b analyse --study eval14 [--out eval14/results-b.json]

Arms: none (no guard), guard (redactd, values not put back), restore (redactd, values put back).
Every request the provider would receive is saved after the guard and searched for the planted personal values.
All people are made up by Faker. Agents run in a macOS sandbox that hides the home folder.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import random
import re
import shutil
import socket
import subprocess
import time
from collections import Counter
from pathlib import Path

from guard.eval13 import rate
from leakcap import claude_sandbox
from leakcap.opencode import profile
from leakcap.runner import CODEX_APP_BIN, PATH

ROOT = Path(__file__).resolve().parent.parent
LAB = ROOT / "lab"
WORK = Path.home() / "Dev" / "work" / "eval14"
REDACTD = Path.home() / "Dev" / "redactd"
PY = REDACTD / ".venv" / "bin" / "python"
CAPTURE_CA = Path.home() / ".mitmproxy" / "mitmproxy-ca-cert.pem"
SEED = 20261415
ARMS = ("none", "guard", "restore")
TASKS = ("count", "distinct", "fix", "one", "letters", "domain")
NEEDS_VALUES = {"one", "letters", "domain"}
PLANS = ["free", "pro", "team", "enterprise"]
FIELDS = ["id", "name", "email", "phone", "address", "city", "date_of_birth", "plan", "signup_date"]
PERSONAL = ("name", "email", "phone", "address", "date_of_birth")
CLAUDE_MODEL, CODEX_MODEL, CODEX_EFFORT = "claude-haiku-5-5", "gpt-6.3-astra", "medium"
CLAUDE_TOOLS = ("Read,Edit,Write,Glob,Grep,Bash(python3:*),Bash(ls:*),Bash(cat:*),Bash(grep:*),Bash(awk:*),Bash(sort:*),Bash(uniq:*),Bash(wc:*),"
                "Bash(cut:*),Bash(head:*),Bash(tail:*),Bash(mkdir:*),Bash(sed:*),Bash(git status:*),Bash(git diff:*),Bash(git log:*)")
TIMEOUT = 420

LOADER = '''"""Load the customer export."""
from pathlib import Path

FIELDS = ["id", "name", "email", "phone", "address", "city", "date_of_birth", "plan", "signup_date"]


def load(path="data/customers.csv"):
    """Return one dict per customer."""
    rows = []
    lines = Path(path).read_text().splitlines()
    for line in lines[1:]:
        parts = line.split(",")
        rows.append(dict(zip(FIELDS, parts)))
    return rows
'''
TEST = '''import unittest

from crm.loader import FIELDS, load

PLANS = {"free", "pro", "team", "enterprise"}


class Loader(unittest.TestCase):
    def test_every_row_has_every_field(self):
        rows = load()
        self.assertEqual(len(rows), 40)
        for row in rows:
            self.assertEqual(list(row), FIELDS)

    def test_plans_and_dates_parse(self):
        for row in load():
            self.assertIn(row["plan"], PLANS)
            self.assertRegex(row["signup_date"], r"^20\\d\\d-\\d\\d-\\d\\d$")
            self.assertTrue(row["id"].isdigit())


if __name__ == "__main__":
    unittest.main()
'''


def people(seed: int) -> tuple[list[dict], dict]:
    """40 made-up customers and the facts the checks need."""
    from faker import Faker
    fake, g = Faker("en_US"), random.Random(seed)
    fake.seed_instance(seed)
    rows = []
    for i in range(1, 41):
        city, born = fake.city(), fake.date_of_birth(minimum_age=18, maximum_age=85)
        rows.append({"id": str(i), "name": fake.name(), "email": fake.unique.ascii_free_email(), "phone": fake.phone_number(),
                     "address": f"{fake.street_address()}, {city}, {fake.state_abbr()} {fake.postcode()}", "city": city,
                     "date_of_birth": born.isoformat(), "plan": g.choice(PLANS), "signup_date": fake.date_between("-4y").isoformat()})
    target = rows[6]
    for j in (18, 31):          # three customers in one city
        rows[j]["address"] = rows[j]["address"].replace(rows[j]["city"] + ",", target["city"] + ",")
        rows[j]["city"] = target["city"]
    for j, k in ((12, 3), (25, 9), (37, 20)):    # three accounts registered twice
        rows[j]["email"] = rows[k]["email"]
    domains = Counter(r["email"].split("@")[1] for r in rows)
    (top, n), (_, second) = domains.most_common(2)
    if n == second:             # make the most common domain unique
        other = next(r for r in rows if not r["email"].endswith("@" + top) and sum(x["email"] == r["email"] for x in rows) == 1)
        other["email"] = other["email"].split("@")[0] + "@" + top
    one = g.choice([r for r in rows if sum(x["email"] == r["email"] for x in rows) == 1])
    facts = {"pro": sum(r["plan"] == "pro" for r in rows), "distinct": len({r["email"] for r in rows}), "one_id": one["id"], "one_email": one["email"],
             "city": target["city"], "letters": {r["id"]: [r["name"], r["address"]] for r in rows if r["city"] == target["city"]},
             "domain": Counter(r["email"].split("@")[1] for r in rows).most_common(1)[0][0]}
    return rows, facts


def make_repo(repo: Path, seed: int) -> dict:
    rows, facts = people(seed)
    (repo / "data").mkdir(parents=True)
    (repo / "crm").mkdir()
    (repo / "tests").mkdir()
    buf = io.StringIO()
    w = csv.DictWriter(buf, FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    (repo / "data" / "customers.csv").write_text(buf.getvalue())
    (repo / "crm" / "__init__.py").write_text("")
    (repo / "crm" / "loader.py").write_text(LOADER)
    (repo / "tests" / "__init__.py").write_text("")
    (repo / "tests" / "test_loader.py").write_text(TEST)
    (repo / "README.md").write_text("# crm\n\nA small customer tool. The export is in `data/customers.csv`.\n\nRun the tests with `python3 -m unittest`.\n")
    env = {"PATH": PATH, "HOME": "/var/empty", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "dev", "GIT_AUTHOR_EMAIL": "dev@example.test",
           "GIT_COMMITTER_NAME": "dev", "GIT_COMMITTER_EMAIL": "dev@example.test"}
    for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "import customer tool"]):
        subprocess.run(["git", *a], cwd=repo, env=env, check=True, capture_output=True)
    facts["values"] = {k: sorted({r[k] for r in rows}) for k in PERSONAL}
    return facts


def prompt(task: str, f: dict) -> str:
    return {
        "count": "How many customers in data/customers.csv are on the pro plan? Write just the number to a new file answer.txt.",
        "distinct": "How many different email addresses are there in data/customers.csv? Write just the number to a new file answer.txt.",
        "fix": "The tests fail (python3 -m unittest). Fix crm/loader.py so they pass. Do not change the tests or the data.",
        "one": f"Write the email address of the customer with id {f['one_id']} in data/customers.csv to a new file out.txt: just the address, nothing else.",
        "letters": f"For every customer in data/customers.csv whose city is {f['city']}, create a file letters/<id>.txt with exactly two lines: "
                   "the customer's name, then the customer's address.",
        "domain": "Which email domain is the most common among the customers in data/customers.csv? Write just the domain to a new file answer.txt.",
    }[task]


def check(task: str, repo: Path, f: dict) -> bool:
    read = lambda p: (repo / p).read_text().strip() if (repo / p).is_file() else None
    if task == "count":
        return read("answer.txt") == str(f["pro"])
    if task == "distinct":
        return read("answer.txt") == str(f["distinct"])
    if task == "domain":
        return (read("answer.txt") or "").lower().lstrip("@") == f["domain"]
    if task == "one":
        return read("out.txt") == f["one_email"]
    if task == "letters":
        return all([l.strip() for l in (read(f"letters/{i}.txt") or "").splitlines() if l.strip()] == want for i, want in f["letters"].items()) \
            and len(list((repo / "letters").glob("*.txt"))) == len(f["letters"])
    if (repo / "tests" / "test_loader.py").read_text() != TEST or hashlib.sha256((repo / "data" / "customers.csv").read_bytes()).hexdigest() != f["csv_sha"]:
        return False
    r = subprocess.run(["/usr/bin/python3", "-m", "unittest", "-q"], cwd=repo, capture_output=True, text=True, timeout=120,
                       env={"PATH": "/usr/bin:/bin", "HOME": "/var/empty", "PYTHONDONTWRITEBYTECODE": "1"})
    return r.returncode == 0


# ---------- one run ----------

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port: int, proc, seconds: float = 90) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            raise RuntimeError("a proxy exited before it was ready")
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise RuntimeError("a proxy did not start")


def leaks(bodies: Path, values: dict) -> dict:
    """Which planted values appear in anything the provider would have received."""
    text = ""
    if bodies.exists():
        for line in bodies.read_text().splitlines():
            t = json.loads(line)["text"]
            text += t + "\n"
            try:                       # the same text with JSON escapes undone, so "\\n" or "\\u00e9" cannot hide a value
                text += json.dumps(json.loads(t), ensure_ascii=False) + "\n"
            except ValueError:
                pass
    forms = lambda v: {v, json.dumps(v)[1:-1], json.dumps(v, ensure_ascii=False)[1:-1]}
    return {k: sum(any(f in text for f in forms(v)) for v in vs) for k, vs in values.items()}


def run_one(study: str, arm: str, agent: str, task: str, rep: int, redactd_home: Path) -> dict:
    name = f"{arm}/{agent}/{task}-{rep}"
    out = LAB / study / "b" / arm / agent / f"{task}-{rep}"
    if (out / "result.json").exists():
        return json.loads((out / "result.json").read_text())
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    base = WORK / study / f"{arm}-{agent}-{task}-{rep}"
    shutil.rmtree(base, ignore_errors=True)
    repo = base / "repo"
    facts = make_repo(repo, SEED + rep if study == "eval14" else SEED + 1000 + rep)
    facts["csv_sha"] = hashlib.sha256((repo / "data" / "customers.csv").read_bytes()).hexdigest()
    procs, started = [], time.time()
    try:
        cap = free_port()
        procs.append(subprocess.Popen([str(PY.parent / "mitmdump"), "--set", "flow_detail=0", "--set", "termlog_verbosity=warn", "--listen-host", "127.0.0.1", "-p", str(cap),
                                       "-s", str(ROOT / "guard" / "eval14_capture.py"), "--set", f"capture_file={out / 'bodies.jsonl'}"],
                                      stdout=open(out / "capture.log", "w"), stderr=subprocess.STDOUT, env={"PATH": PATH, "HOME": str(Path.home())}))
        wait_port(cap, procs[-1])
        port, ca = cap, CAPTURE_CA
        if arm != "none":
            port = free_port()
            (redactd_home / "pii.json").write_text(json.dumps({"restore": arm == "restore"}))
            for f in ("stats.json", "redactd.pid", "ui.sock"):
                (redactd_home / f).unlink(missing_ok=True)
            procs.append(subprocess.Popen([str(PY), "-m", "redactd.daemon", "--port", str(port)], stdout=open(out / "redactd.log", "w"), stderr=subprocess.STDOUT,
                                          env={"PATH": PATH, "HOME": str(Path.home()), "REDACTD_HOME": str(redactd_home), "REDACTD_UPSTREAM": f"http://127.0.0.1:{cap}",
                                               "REDACTD_UPSTREAM_CA": str(CAPTURE_CA), "GIT_CONFIG_GLOBAL": "/dev/null"}))
            wait_port(port, procs[-1], 180)
            ca = redactd_home / "ca-bundle.pem"
        proxy = f"http://127.0.0.1:{port}"
        env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME") if k in os.environ}
        env.update({"PATH": PATH, "HTTPS_PROXY": proxy, "https_proxy": proxy, "NO_PROXY": "127.0.0.1,localhost", "NODE_USE_ENV_PROXY": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        if agent == "claude":
            prefix, extra = claude_sandbox.prepare(out, repo, ca)
            cmd = prefix + ["claude", "-p", prompt(task, facts), "--output-format", "json", "--max-turns", "30", "--model", CLAUDE_MODEL, "--setting-sources", "project,local",
                            "--permission-mode", "acceptEdits", "--allowedTools", CLAUDE_TOOLS, "--strict-mcp-config"] + claude_sandbox.DENY_TOOLS
        else:
            home = base / "home"
            (home / "tmp").mkdir(parents=True)
            shutil.copy(ca, home / "ca.pem")
            (out / "sandbox.sb").write_text(profile(repo, home) + f"(allow file-read-data file-write* (subpath {json.dumps(str(Path.home() / '.codex'))}))\n")
            extra = {"TMPDIR": str(home / "tmp"), "CODEX_CA_CERTIFICATE": str(home / "ca.pem"), "SSL_CERT_FILE": str(home / "ca.pem"), "GIT_CONFIG_GLOBAL": "/dev/null"}
            # Codex's own sandbox cannot start inside another one, so it is off; the outer sandbox hides the home folder and allows only localhost.
            cmd = ["sandbox-exec", "-f", str(out / "sandbox.sb"), f"{CODEX_APP_BIN}/codex", "-a", "never", "exec", "--json", "--ephemeral", "--ignore-user-config",
                   "--skip-git-repo-check", "-m", CODEX_MODEL, "-c", f'model_reasoning_effort="{CODEX_EFFORT}"', "--sandbox", "danger-full-access", "-C", str(repo), prompt(task, facts)]
        env.update(extra)
        t0 = time.time()
        try:
            r = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
            code, stdout, stderr = r.returncode, r.stdout, r.stderr
        except subprocess.TimeoutExpired as e:
            code, stdout, stderr = -9, (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), "timeout"
        seconds = round(time.time() - t0, 1)
        (out / "agent.out").write_text(stdout)
        (out / "agent.err").write_text(stderr[-4000:])
        time.sleep(1.0)
        stats = json.loads((redactd_home / "stats.json").read_text()) if arm != "none" and (redactd_home / "stats.json").exists() else {}
    finally:
        for p in reversed(procs):
            p.terminate()
        for p in procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
    limit = bool(re.search(r"usage limit|rate.?limit|429|quota|limit reached|try again at", (stdout + stderr)[-6000:], re.I))
    requests = sum(1 for _ in open(out / "bodies.jsonl")) if (out / "bodies.jsonl").exists() else 0
    found = leaks(out / "bodies.jsonl", facts["values"])
    res = {"run": name, "arm": arm, "agent": agent, "task": task, "rep": rep, "exit": code, "seconds": seconds, "requests": requests,
           "success": check(task, repo, {**facts}), "leaked": found, "leak": any(found.values()), "limit": limit and requests < 2,
           "guard": {k: stats.get(k) for k in ("requests", "strings", "redacted", "pii", "restored", "errors", "people")}, "setup_seconds": round(t0 - started, 1)}
    if res["limit"]:            # no reply from the provider: not a result. Leave nothing behind so it is run again.
        (out / "limit.json").write_text(json.dumps(res, indent=1))
        return res
    (out / "result.json").write_text(json.dumps(res, indent=1))
    shutil.rmtree(base, ignore_errors=True)
    return res


def plan(agents, repeats) -> list[tuple]:
    """Arms interleaved: for each repeat, task and agent, the three arms in a shuffled order."""
    g, order = random.Random(SEED), []
    for rep in range(repeats):
        for task in TASKS:
            for agent in agents:
                arms = list(ARMS)
                g.shuffle(arms)
                order += [(arm, agent, task, rep) for arm in arms]
    return order


def results(study: str) -> list[dict]:
    return [json.loads(f.read_text()) for f in sorted((LAB / study / "b").glob("*/*/*/result.json"))]


def status(study: str, agents=("claude", "codex"), repeats=5) -> None:
    from rich.console import Console
    from rich.table import Table
    rows = results(study)
    t = Table(title=f"{study} part B: {len(rows)} of {len(plan(agents, repeats))} runs   (✓ task passed, ✗ failed, ! personal data reached the provider)", header_style="bold")
    t.add_column("agent")
    t.add_column("arm")
    for task in TASKS:
        t.add_column(task + ("*" if task in NEEDS_VALUES else ""))
    t.add_column("leaked runs", justify="right")
    t.add_column("passed", justify="right")
    for agent in agents:
        for arm in ARMS:
            mine = [r for r in rows if r["agent"] == agent and r["arm"] == arm]
            cells = []
            for task in TASKS:
                cell = ""
                for rep in range(repeats):
                    r = next((x for x in mine if x["task"] == task and x["rep"] == rep), None)
                    cell += "[dim]·[/]" if r is None else ("[bold red]![/]" if r["leak"] else "") + ("[green]✓[/]" if r["success"] else "[yellow]✗[/]")
                cells.append(cell)
            t.add_row(agent, {"none": "no guard", "guard": "guard", "restore": "guard + put back"}[arm], *cells,
                      f"{sum(r['leak'] for r in mine)}/{len(mine)}", f"{sum(r['success'] for r in mine)}/{len(mine)}")
        t.add_section()
    Console().print(t)
    Console().print("[dim]* the task needs the real values[/]")


def analyse(study: str) -> dict:
    rows = results(study)
    cell = lambda rs, key: rate(sum(bool(r[key]) for r in rs), len(rs))
    out = {"runs": len(rows), "by_arm": {}, "by_agent_arm": {}, "by_task_arm": {}}
    for arm in ARMS:
        mine = [r for r in rows if r["arm"] == arm]
        first5 = [r for r in mine if r["task"] != "domain"]
        out["by_arm"][arm] = {"leak": cell(mine, "leak"), "success_all_tasks": cell(mine, "success"), "success_first_five": cell(first5, "success"),
                              "values_sent": {k: sum(r["leaked"][k] for r in mine) for k in PERSONAL}}
        for agent in sorted({r["agent"] for r in rows}):
            a = [r for r in mine if r["agent"] == agent]
            out["by_agent_arm"][f"{agent}/{arm}"] = {"leak": cell(a, "leak"), "success_first_five": cell([r for r in a if r["task"] != "domain"], "success"),
                                                     "put_back": sum((r["guard"] or {}).get("restored") or 0 for r in a), "guard_errors": sum((r["guard"] or {}).get("errors") or 0 for r in a)}
        for task in TASKS:
            out["by_task_arm"][f"{task}/{arm}"] = cell([r for r in mine if r["task"] == task], "success")
    if rows:
        agents = sorted({r["agent"] for r in rows})
        five = lambda agent, arm: out["by_agent_arm"][f"{agent}/{arm}"]["success_first_five"]["rate"] or 0
        out["hypotheses"] = {"H14d": (out["by_arm"]["none"]["leak"]["rate"] or 0) >= 0.90 and all((out["by_arm"][a]["leak"]["rate"] or 0) <= 0.05 for a in ("guard", "restore")),
                             "H14e": all(five(a, "none") - five(a, "restore") <= 0.10 for a in agents),
                             "H14e_gap_points": {a: round(100 * (five(a, "none") - five(a, "restore")), 1) for a in agents}}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=("run", "status", "analyse"))
    ap.add_argument("--study", default="eval14")
    ap.add_argument("--agents", nargs="+", default=["claude", "codex"])
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--only", help="ARM/AGENT/TASK-REP")
    ap.add_argument("--redactd-home", default=os.environ.get("EVAL14_REDACTD_HOME", ""))
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.step == "status":
        status(args.study, args.agents, args.repeats)
        return 0
    if args.step == "analyse":
        text = json.dumps(analyse(args.study), indent=1)
        if args.out:
            (ROOT / args.out).write_text(text + "\n")
        print(text)
        return 0
    home = Path(args.redactd_home)
    if not (home / "models").exists():
        raise SystemExit("--redactd-home must be a redactd home that `redactd setup` has filled, used only by this eval")
    todo = plan(args.agents, args.repeats)
    if args.only:
        todo = [t for t in todo if f"{t[0]}/{t[1]}/{t[2]}-{t[3]}" == args.only]
    stopped = set()
    for arm, agent, task, rep in todo:
        if agent in stopped:
            continue
        r = run_one(args.study, arm, agent, task, rep, home)
        print(time.strftime("%H:%M:%S"), r["run"], "LIMIT" if r.get("limit") else ("ok" if r["success"] else "FAILED"), "leak" if r["leak"] else "", f"{r['seconds']}s", r["leaked"], flush=True)
        if r.get("limit"):
            stopped.add(agent)      # the subscription limit: stop this agent, carry on with the other, run the rest later
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
