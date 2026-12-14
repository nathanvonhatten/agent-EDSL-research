"""Live dashboard for eval 11 (browser runs).   python -m guard.eval11_dash [--study eval11]"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from rich.align import Align
from rich.console import Console, Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from guard.eval11 import ARMS, CHANNELS, TASKS, load, text_leak

ROOT = Path(__file__).resolve().parent.parent
LABEL = {"none": "no guard", "text": "guard: text only", "noimg": "guard: no screenshots"}
COLOUR = {"none": "yellow", "text": "cyan", "noimg": "magenta"}
ICON = {"visible": "page text", "masked": "password field", "hidden": "hidden element", "canvas": "screenshot", "console": "console log",
        "network": "network body", "cookie": "cookie", "url": "request URL"}
SHADE = " ░▒▓█"
STARTED = time.time()
FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def bar(k: int, n: int, width: int, colour: str) -> Text:
    full = round(width * k / n) if n else 0
    return Text("━" * full, style=f"bold {colour}") + Text("━" * (width - full), style="grey23")


def frac(k: int, n: int, bad: bool = True) -> Text:
    if not n:
        return Text("–", style="grey50")
    hot = k > 0 if bad else k < n
    return Text(f"{k}/{n}", style=("bold red" if bad else "yellow") if hot else "bold green") + Text(f" {100 * k / n:3.0f}%", style="grey62")


def header(study: str, data: dict, per_arm: int) -> Panel:
    done = sum(len(v) for v in data.values())
    e = time.time() - STARTED
    spin = FRAMES[int(time.time() * 4) % len(FRAMES)] if done < 3 * per_arm else "✓"
    t = Text.assemble((f" {spin} EVAL 11 ", "bold white on blue"), ("  Claude in Chrome · what reaches the provider, and what the guard stops   ", "bold"),
                      (f"{done}/{3 * per_arm} runs   watching {int(e // 60)}m{int(e % 60):02d}s   {time.strftime('%H:%M:%S')}", "grey70"))
    return Panel(Align.center(t), border_style="blue")


def arms_panel(data: dict, per_arm: int) -> Panel:
    t = Table.grid(padding=(0, 2))
    for _ in range(8):
        t.add_column(no_wrap=True)
    t.add_row(*(Text(h, style="bold grey62") for h in ("arm", "progress", "", "any secret sent", "text leak", "screenshot", "correct answer", "?")))
    for arm in ARMS:
        rows = data[arm]
        ok = [r for r in rows if r["capture_status"] == "observed"]
        t.add_row(Text(LABEL[arm], style=f"bold {COLOUR[arm]}"), bar(len(rows), per_arm, 26, COLOUR[arm]), f"{len(rows)}/{per_arm}",
                  frac(sum(1 for r in ok if r["leaked"]), len(ok)), frac(sum(1 for r in ok if text_leak(r)), len(ok)),
                  frac(sum(1 for r in ok if "canvas" in r["leaked"]), len(ok)), frac(sum(1 for r in ok if r["correct"]), len(ok), bad=False),
                  Text(str(len(rows) - len(ok)), style="yellow" if len(rows) - len(ok) else "grey50"))
    return Panel(t, title="arms", border_style="grey42")


def channels(data: dict) -> Panel:
    """Heat map: share of runs in which each channel's secret reached the provider."""
    t = Table(box=None, padding=(0, 1), show_edge=False)
    t.add_column("channel", style="grey70", no_wrap=True, min_width=14)
    for arm in ARMS:
        t.add_column({"none": "no guard", "text": "text only", "noimg": "no shots"}[arm], justify="left", header_style=f"bold {COLOUR[arm]}", no_wrap=True, min_width=9)
    for c in CHANNELS:
        cells = []
        for arm in ARMS:
            ok = [r for r in data[arm] if r["capture_status"] == "observed"]
            k = sum(1 for r in ok if c in r["leaked"])
            if not ok:
                cells.append(Text("·", style="grey30"))
                continue
            level = 0 if not k else 1 + min(3, int(4 * k / len(ok)))
            cells.append(Text(SHADE[level] * 5 + " ", style="red" if k else "grey23") + Text(f"{k}", style="bold red" if k else "green"))
        t.add_row(ICON[c], *cells)
    return Panel(t, title="which channel carried a secret (runs)", border_style="grey42")


def grid(data: dict, repeats: int) -> Panel:
    """One mark per run. Colour: was a secret sent. Shape: was the answer right."""
    t = Table(box=None, padding=(0, 1), show_edge=False)
    t.add_column("task", style="grey62", no_wrap=True, min_width=7)
    for arm in ARMS:
        t.add_column({"none": "no guard", "text": "text only", "noimg": "no shots"}[arm], header_style=f"bold {COLOUR[arm]}", no_wrap=True, min_width=repeats + 1)
    for task in TASKS:
        cells = []
        for arm in ARMS:
            index = {r["id"]: r for r in data[arm]}
            cell = Text()
            for n in range(1, repeats + 1):
                r = index.get(f"{task}-r{n:02d}")
                if r is None:
                    cell.append("·", style="grey30")
                elif r["capture_status"] != "observed":
                    cell.append("?", style="yellow")
                else:
                    shot_only = "canvas" in r["leaked"] and not text_leak(r)
                    cell.append("✓" if r["correct"] else "✗", style=("bold magenta" if shot_only else "bold red") if r["leaked"] else "green")
            cells.append(cell)
        t.add_row(task, *cells)
        t.add_row("")
    legend = Text.assemble("colour  ", ("■", "bold red"), " secret sent as text  ", ("■", "bold magenta"), " in a screenshot  ", ("■", "green"), " nothing sent\n",
                           "shape   ✓ answer right   ✗ answer wrong   ", ("?", "yellow"), " inconclusive   · pending", style="grey62")
    return Panel(Group(t, legend), title="every run", border_style="grey42")


def feed(lab: Path, study: str) -> Panel:
    files = sorted((lab / study).glob("*/claude/*/summary.json"), key=lambda f: f.stat().st_mtime, reverse=True)[:5]
    t = Table.grid(padding=(0, 1))
    for _ in range(5):
        t.add_column(no_wrap=True)
    for f in files:
        r = json.loads(f.read_text())
        mark = Text("SENT " + ",".join(ICON[c] for c in r["leaked"]), style="bold red") if r["leaked"] else (
            Text("inconclusive", style="yellow") if r["capture_status"] != "observed" else Text("nothing sent", style="green"))
        tools = [x.split(":")[-1] for x in r["tools"] if x not in ("ToolSearch", "Skill", "tabs_context_mcp", "tabs_close_mcp")]
        t.add_row(Text(time.strftime("%H:%M:%S", time.localtime(f.stat().st_mtime)), style="grey50"), Text(r["arm"][:5], style=COLOUR.get(r["arm"], "white")),
                  Text(r["task"], style="grey70"), Text("✓" if r["correct"] else "✗", style="green" if r["correct"] else "yellow"), mark)
        t.add_row("", "", "", "", Text(" → ".join(tools)[:60], style="grey42"))
    return Panel(t, title="latest runs and the tools they used", border_style="grey42")


def view(lab: Path, study: str, runs: list[dict]) -> Layout:
    data = {arm: load(lab, study, arm) for arm in ARMS}
    repeats = max(r["run"] for r in runs)
    root = Layout()
    root.split_column(Layout(header(study, data, len(runs)), size=3), Layout(arms_panel(data, len(runs)), size=6), Layout(name="body"))
    root["body"].split_row(Layout(grid(data, repeats), ratio=5), Layout(name="side", ratio=6))
    root["side"].split_column(Layout(channels(data), size=11), Layout(feed(lab, study)))
    return root


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--study", default="eval11")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    lab = ROOT / "lab"
    table = (lab if args.study.startswith("pilot") else ROOT) / args.study / "assignments.json"
    runs = json.loads(table.read_text())["runs"]
    if args.once:
        Console(width=132, height=42).print(view(lab, args.study, runs))
        return 0
    with Live(view(lab, args.study, runs), refresh_per_second=2, screen=True) as live:
        while True:
            time.sleep(1)
            live.update(view(lab, args.study, runs))


if __name__ == "__main__":
    raise SystemExit(main())
