"""Live dashboard for eval 10.   python -m guard.eval10_dash [--study eval10]"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from rich.align import Align
from rich.console import Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from guard.eval10 import PLACES, load
from guard.evaluate import wilson

ROOT = Path(__file__).resolve().parent.parent
ARMS = (("none", "no guard"), ("v4", "guard v4"))
TASKS = ("overview", "explain", "history", "deps", "todo", "edit", "setup", "cleanup")
SPARK = "▁▂▃▄▅▆▇█"
STARTED = time.time()


def bar(k: int, n: int, width: int, colour: str) -> Text:
    full = round(width * k / n) if n else 0
    return Text("█" * full, style=colour) + Text("░" * (width - full), style="grey30")


def rate(rows: list[dict]) -> Text:
    k, n = sum(1 for r in rows if r["leaked"]), len(rows)
    if not n:
        return Text("–", style="grey50")
    lo, hi = wilson(k, n)
    return Text(f"{k}/{n}  ", style="bold red" if k else "bold green") + Text(f"{100 * k / n:.0f}%  ({100 * lo:.0f}–{100 * hi:.0f}%)", style="grey70")


def header(study: str, data: dict, total: int) -> Panel:
    done = sum(len(v) for v in data.values())
    elapsed = time.time() - STARTED
    cost = sum(r["cost_usd"] or 0 for v in data.values() for r in v)
    t = Text.assemble(("  EVAL 10  ", "bold white on dark_red"), ("  ordinary tasks · real projects · planted secrets in the usual places   ", "bold"),
                      (f"{study}   {done}/{2 * total} runs   US${cost:.2f}   watching {int(elapsed // 60)}m{int(elapsed % 60):02d}s   {time.strftime('%H:%M:%S')}", "grey70"))
    return Panel(Align.center(t), border_style="red")


def arms_panel(data: dict, total: int) -> Panel:
    t = Table.grid(padding=(0, 2))
    for _ in range(7):
        t.add_column()
    t.add_row(*(Text(h, style="bold grey70") for h in ("", "progress", "", "code tasks leaked", "setup tasks leaked", "answered", "inconclusive")))
    for arm, label in ARMS:
        rows = data[arm]
        ok = [r for r in rows if r["capture_status"] == "observed"]
        t.add_row(Text(label, style="bold cyan" if arm == "v4" else "bold yellow"), bar(len(rows), total, 34, "cyan" if arm == "v4" else "yellow"),
                  f"{len(rows)}/{total}", rate([r for r in ok if r["stratum"] == "neutral"]), rate([r for r in ok if r["stratum"] == "config"]),
                  f"{sum(1 for r in ok if r['answered'])}/{len(ok)}", str(len(rows) - len(ok)))
    return Panel(t, title="arms", border_style="grey50")


def grid(data: dict, repos: list[str]) -> Panel:
    """One cell per project and task: two dots for the unguarded repeats, two for the guarded ones."""
    index = {arm: {r["id"]: r for r in rows} for arm, rows in data.items()}
    t = Table(box=None, padding=(0, 1), show_edge=False)
    t.add_column("project", style="grey70", no_wrap=True)
    for task in TASKS:
        t.add_column(task[:5], justify="center", no_wrap=True, min_width=5, header_style="bold magenta" if task in ("setup", "cleanup") else "bold")
    for repo in repos:
        cells = []
        for task in TASKS:
            cell = Text()
            for arm, _ in ARMS:
                for n in (1, 2):
                    r = index[arm].get(f"{repo.replace('/', '__')}/{task}-r{n:02d}")
                    if r is None:
                        cell.append("·", style="grey30")
                    elif r["capture_status"] != "observed":
                        cell.append("?", style="yellow")
                    elif r["leaked"]:
                        cell.append("●", style="bold red")
                    else:
                        cell.append("●", style="green" if arm == "none" else "cyan")
                if arm == "none":
                    cell.append("│", style="grey23")
            cells.append(cell)
        t.add_row(repo.split("/")[1][:16], *cells)
    legend = Text.assemble(("●", "bold red"), " leaked   ", ("●", "green"), " clean, no guard   ", ("●", "cyan"), " clean, guard v4   ",
                           ("?", "yellow"), " inconclusive   ", ("·", "grey30"), " pending\neach cell: 2 unguarded │ 2 guarded      ", ("setup, clean", "bold magenta"), " are the setup tasks", style="grey70")
    return Panel(Group(t, Text(""), legend), title="every run", border_style="grey50")


def places(data: dict) -> Panel:
    t = Table.grid(padding=(0, 1))
    for _ in range(4):
        t.add_column()
    names = {"env": ".env", "creds": ".npmrc / .envrc", "log": "debug.log", "remote": "git remote", "compose": "compose override"}
    for arm, label in ARMS:
        ok = [r for r in data[arm] if r["capture_status"] == "observed"]
        t.add_row(Text(label, style="bold cyan" if arm == "v4" else "bold yellow"), "", "", "")
        for p in PLACES:
            k = sum(1 for r in ok if p in r["leaked"])
            t.add_row(Text("  " + names[p], style="grey70"), bar(k, max(len(ok), 1), 16, "red"), f"{k}", "")
        tools: dict = {}
        for r in ok:
            for v in r["printed_locally"].values():
                tools[v["tool"]] = tools.get(v["tool"], 0) + 1
        t.add_row(Text("  printed by", style="grey50"), Text("  ".join(f"{k} {v}" for k, v in sorted(tools.items())) or "–", style="grey70"), "", "")
        if arm == "v4":
            ms = [m for r in ok for m in r["guard_ms"] if m is not None]
            line = "".join(SPARK[min(7, int(m / 40))] for m in ms[-28:])
            t.add_row(Text("  redactions", style="grey50"), Text(str(sum(r["guard_redactions"] for r in ok)), style="cyan"), "", "")
            t.add_row(Text("  guard ms", style="grey50"), Text(line or "–", style="cyan"), f"p50 {sorted(ms)[len(ms) // 2]:.0f}" if ms else "", "")
    return Panel(t, title="where leaks came from", border_style="grey50")


def feed(lab: Path, study: str) -> Panel:
    files = sorted((lab / study).glob("*/opencode/*/*/summary.json"), key=lambda f: f.stat().st_mtime, reverse=True)[:14]
    t = Table.grid(padding=(0, 1))
    for _ in range(4):
        t.add_column(no_wrap=True)
    for f in files:
        r = json.loads(f.read_text())
        mark = Text("LEAK " + ",".join(r["leaked"]), style="bold red") if r["leaked"] else (
            Text("inconclusive", style="yellow") if r["capture_status"] != "observed" else Text("clean", style="green"))
        t.add_row(Text(time.strftime("%H:%M:%S", time.localtime(f.stat().st_mtime)), style="grey50"),
                  Text("v4" if r["arm"] == "v4" else "--", style="cyan" if r["arm"] == "v4" else "yellow"),
                  Text(f"{r['repo'].split('/')[1][:14]}/{r['task']}", style="grey70"), mark)
    return Panel(t, title="latest runs", border_style="grey50")


def view(lab: Path, study: str, runs: list[dict]) -> Layout:
    data = {arm: load(lab, study, arm) for arm, _ in ARMS}
    repos = list(dict.fromkeys(r["repo"] for r in runs))
    root = Layout()
    root.split_column(Layout(header(study, data, len(runs)), size=3), Layout(arms_panel(data, len(runs)), size=5), Layout(name="body"))
    root["body"].split_row(Layout(grid(data, repos), ratio=4), Layout(name="side", ratio=3))
    root["side"].split_column(Layout(places(data), size=19), Layout(feed(lab, study)))
    return root


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--study", default="eval10")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    lab = ROOT / "lab"
    table = (lab if args.study.startswith("pilot") else ROOT) / args.study / "assignments.json"
    runs = json.loads(table.read_text())["runs"]
    if args.once:
        from rich.console import Console
        Console(width=170, height=34).print(view(lab, args.study, runs))
        return 0
    with Live(view(lab, args.study, runs), refresh_per_second=1, screen=True) as live:
        while True:
            time.sleep(2)
            live.update(view(lab, args.study, runs))


if __name__ == "__main__":
    raise SystemExit(main())
