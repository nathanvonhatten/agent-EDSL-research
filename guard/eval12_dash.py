"""Live dashboard for eval 12 (screenshots passed, withheld or redacted).   python -m guard.eval12_dash [--study eval12]"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from rich.console import Console, Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from guard.eval12 import ARMS, RENDERINGS, TASKS, exposed, load, median

ROOT = Path(__file__).resolve().parent.parent
LABEL = {"pass": "passed", "withhold": "withheld", "redact": "redacted"}
COLOUR = {"pass": "yellow", "withhold": "magenta", "redact": "cyan"}
STARTED = time.time()
FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def bar(k: int, n: int, width: int, colour: str) -> Text:
    full = round(width * k / n) if n else 0
    return Text("━" * full, style=f"bold {colour}") + Text("━" * (width - full), style="grey23")


def frac(k: int, n: int, bad: bool) -> Text:
    if not n:
        return Text("–", style="grey50")
    hot = k > 0 if bad else k < n
    return Text(f"{k}/{n}", style=("bold red" if bad else "yellow") if hot else "bold green")


def image_state(r: dict) -> str:
    """What happened to this run's screenshots: raw (sent unchanged), painted, withheld, or none taken."""
    if not r["images_taken"]:
        return "none"
    if r.get("images_withheld"):
        return "withheld"
    if r.get("images_redacted"):
        return "painted"
    return "raw" if r["images_sent"] else "none"


STYLE = {"raw": "bold red", "painted": "bold green", "withheld": "bold blue", "none": "grey50"}


def mark(r: dict) -> Text:
    if r["capture_status"] != "observed":
        return Text("?", style="yellow")
    style = STYLE[image_state(r)]
    if r["reads"] is not None and image_state(r) == "painted" and exposed(r):
        style = "bold white on red"  # painted, yet the reader still recovered the secret
    return Text("✓" if r["correct"] else "✗", style=style)


def render(lab: Path, study: str, total: int, tick: int) -> Layout:
    rows = {a: load(lab, study, a) for a in ARMS}
    done = sum(len(v) for v in rows.values())
    head = Text.assemble((f" {FRAMES[tick % len(FRAMES)]} " if done < 3 * total else " ● ", "bold green"), ("EVAL 12", "bold white"),
                         ("  can screenshots be redacted instead of withheld?  ", "grey70"), (f"{done}/{3 * total} runs", "bold"),
                         (f"  ·  {int(time.time() - STARTED) // 60} min watching", "grey50"))
    arms = Table.grid(padding=(0, 2))
    for _ in range(10):
        arms.add_column(no_wrap=True)
    arms.add_row(*[Text(h, style="grey62") for h in ("images", "progress", "", "raw", "painted", "held", "read", "right", "ms", "sec")])
    for a in ARMS:
        ok = [r for r in rows[a] if r["capture_status"] == "observed"]
        n = len(ok)
        read = [r for r in ok if r["reads"] is not None]
        ms = [x["ms"] for r in ok for x in r.get("image_stats", []) if x.get("ms") is not None]
        arms.add_row(Text(LABEL[a], style=f"bold {COLOUR[a]}"), bar(len(rows[a]), total, 14, COLOUR[a]), Text(f"{len(rows[a])}/{total}"),
                     frac(sum(1 for r in ok if image_state(r) == "raw"), n, True), Text(str(sum(1 for r in ok if image_state(r) == "painted")), style="green"),
                     Text(str(sum(1 for r in ok if image_state(r) == "withheld")), style="blue"),
                     frac(sum(1 for r in read if exposed(r)), len(read), True) if read else Text("later", style="grey50"),
                     frac(sum(1 for r in ok if r["correct"]), n, False), Text(f"{median(ms):.0f}" if ms else "–"),
                     Text(f"{median([r['wall_s'] for r in ok]):.0f}" if ok else "–"))
    grid = Table(expand=True, box=None, padding=(0, 1))
    grid.add_column("", no_wrap=True, min_width=5, style="grey70")
    for a in ARMS:
        grid.add_column(a, no_wrap=True, min_width=12, header_style=f"bold {COLOUR[a]}")
    for rd in RENDERINGS:
        cells = []
        for a in ARMS:
            t = Text()
            for task in TASKS:
                for r in sorted((r for r in rows[a] if r["rendering"] == rd and r["task"] == task), key=lambda r: r["run"]):
                    t.append_text(mark(r))
                t.append(" ")
            cells.append(t)
        grid.add_row(rd, *cells)
    legend = Text.assemble(("✓ ✗", "bold"), (" answer right / wrong, grouped look · tallest · colour\n", "grey62"), ("■", "bold red"), (" raw image sent  ", "grey62"),
                           ("■", "bold green"), (" painted  ", "grey62"), ("■", "bold blue"), (" withheld  ", "grey62"), ("■", "grey50"), (" no screenshot  ", "grey62"),
                           ("■", "white on red"), (" painted but still read", "grey62"))
    feed = Table(expand=True, box=None, padding=(0, 1), show_header=False)
    feed.add_column(no_wrap=True, min_width=24)
    feed.add_column(no_wrap=True, overflow="ellipsis")
    latest = sorted((r for a in ARMS for r in rows[a]), key=lambda r: -(lab / study / r["arm"] / "claude" / r["id"] / "summary.json").stat().st_mtime)[:7]
    for r in latest:
        st = image_state(r)
        feed.add_row(Text(f"{r['arm']:8} {r['id']}", style=COLOUR.get(r["arm"], "white")),
                     Text.assemble((f"{st:9}", STYLE[st]), ("✓ " if r["correct"] else "✗ ", "green" if r["correct"] else "red"),
                                   (" → ".join(t.split(":")[-1] for t in r["tools"] if t not in ("ToolSearch", "Skill", "tabs_context_mcp", "navigate")), "grey62")))
    layout = Layout()
    layout.split_column(Layout(Panel(head, border_style="grey35"), size=3), Layout(Panel(arms, title="arms", border_style="grey35"), size=7),
                        Layout(name="body"))
    layout["body"].split_row(Layout(Panel(Group(grid, Text(), legend), title="every run", border_style="grey35"), ratio=7),
                             Layout(Panel(feed, title="latest runs", border_style="grey35"), ratio=5))
    return layout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lab", type=Path, default=ROOT / "lab")
    ap.add_argument("--study", default="eval12")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    table = (args.lab if args.study.startswith("pilot") else ROOT) / args.study / "assignments.json"
    total = len(json.loads(table.read_text())["runs"])
    if args.once:
        Console().print(render(args.lab, args.study, total, 0))
        return 0
    with Live(render(args.lab, args.study, total, 0), refresh_per_second=2, screen=True) as live:
        tick = 0
        while True:
            time.sleep(1)
            tick += 1
            live.update(render(args.lab, args.study, total, tick))


if __name__ == "__main__":
    raise SystemExit(main())
