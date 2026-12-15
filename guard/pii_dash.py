"""Live dashboard for the personal-data tagger: training progress, GPU, and how many held-out values it finds.

    python -m guard.pii_dash            # every run whose name starts with "pii"
"""
from __future__ import annotations

import argparse
import json
import time

from rich.align import Align
from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from guard.dash import ACCENT, bar, gpu, gpu_panel, run_panel
from guard.progress import RUNS

SETS = {"pii-dev": "new names and streets, formats seen in training", "pii-ood": "new names and streets, formats never trained on",
        "secrets": "keys, hashes and logs with nothing personal"}
KINDS = {"name": "names", "address": "street addresses", "dob": "dates of birth"}


def header() -> Panel:
    title = Text()
    for i, ch in enumerate("REDACTD · PERSONAL DATA TAGGER"):
        title.append(ch, style=f"bold #{0x7c + i * 2:02x}{0x5c + i * 3:02x}ff")
    title.append("   training on synthetic records only", style="dim")
    return Panel(Align.center(title), border_style=ACCENT, padding=(0, 1))


def shade(x) -> str:
    return "dim" if x is None else "bold green" if x >= 0.97 else "green" if x >= 0.9 else "yellow" if x >= 0.75 else "bold red"


def pct(x) -> Text:
    return Text("–" if x is None else f"{100 * x:.1f}%", style=shade(x))


def results_panel(run: dict) -> Panel | None:
    res = run.get("results") or {}
    if not res:
        return None
    t = Table(box=None, header_style="bold", pad_edge=False, padding=(0, 2))
    t.add_column("test set")
    t.add_column("kind")
    t.add_column("found", justify="right")
    t.add_column("", width=24)
    t.add_column("of", justify="right", style="dim")
    t.add_column("marks that are right", justify="right")
    t.add_column("of", justify="right", style="dim")
    for name, about in SETS.items():
        m = res.get(name)
        if not m:
            t.add_row(Text(about, style="dim"), Text("waiting…", style="dim"))
            continue
        for i, (kind, label) in enumerate(KINDS.items()):
            k = m[kind]
            if not k["labelled"]:
                if i == 0:
                    t.add_row(Text(about, style="bold"), Text(f"{sum(m[x]['marks'] for x in KINDS)} false marks in all", style="dim"))
                continue
            t.add_row(Text(about if i == 0 else "", style="bold" if i == 0 else ""), label, pct(k["recall"]),
                      bar(k["found"], k["labelled"], shade(k["recall"]).split()[-1], 24), str(k["labelled"]), pct(k["precision"]), str(k["marks"]))
        clean = m["outputs_with_nothing_to_find"]
        t.add_row("", Text("outputs with nothing to find", style="dim"),
                  Text(f"{clean['with_a_false_mark']} marked", style="bold red" if clean["with_a_false_mark"] > 0.02 * max(clean["count"], 1) else "green"),
                  "", str(clean["count"]), "", "")
        t.add_row()
    return Panel(t, title=f"[bold]{run['run']}[/] · held-out results (made-up records, not real projects)", border_style="green")


def facts(run: dict) -> Text:
    bits = [f"device {run.get('device', '?')}"]
    if run.get("windows"):
        bits.append(f"{run['windows']} training windows")
    if run.get("lr") is not None and run.get("phase") == "training":
        bits.append(f"learning rate {run['lr']:.2e}")
    if run.get("train_seconds"):
        bits.append(f"trained in {run['train_seconds'] / 60:.1f} min")
    return Text("   ".join(bits), style="dim", justify="center")


def load_runs(prefix: str) -> list[dict]:
    runs = []
    for f in sorted(RUNS.glob(f"{prefix}*/progress.json"), key=lambda f: f.stat().st_mtime):
        try:
            runs.append(json.loads(f.read_text()))
        except (OSError, json.JSONDecodeError):
            pass
    return runs


def render(prefix: str):
    runs = load_runs(prefix)
    parts = [header(), gpu_panel(gpu())]
    for r in runs:
        parts += [run_panel(r), facts(r)]
        res = results_panel(r)
        if res:
            parts.append(res)
    if not runs:
        parts.append(Panel(Text("no run yet: waiting for training to start", style="dim")))
    parts.append(Text("ctrl-c closes the dashboard; training keeps running", style="dim", justify="center"))
    return Group(*parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prefix", default="pii")
    ap.add_argument("--once", action="store_true", help="print one frame and exit")
    args = ap.parse_args(argv)
    if args.once:
        from rich.console import Console
        Console().print(render(args.prefix))
        return
    try:
        with Live(render(args.prefix), refresh_per_second=4, screen=True) as live:
            while True:
                time.sleep(0.5)
                live.update(render(args.prefix))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
