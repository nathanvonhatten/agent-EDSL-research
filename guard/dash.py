"""Live training dashboard: every run under runs/, GPU stats, and results against the rule baseline.

    python -m guard.dash --data lab/guard-data
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

from rich.align import Align
from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.progress_bar import ProgressBar
from rich.table import Table
from rich.text import Text

from guard.progress import RUNS

SPARK = "▁▂▃▄▅▆▇█"
ACCENT = "#7c5cff"
NVSMI = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
PHASE_STYLE = {"loading": "yellow", "training": f"bold {ACCENT}", "scoring": "bold cyan", "done": "bold green",
               "error": "bold red"}
DATASETS = ["real: all", "real: Claude Code", "real: Codex", "synthetic dev", "synthetic held-out"]


def gpu() -> dict | None:
    try:
        out = subprocess.run([NVSMI, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3).stdout
        name, util, used, total, temp, power = [x.strip() for x in out.strip().split(",")]
        return {"name": name, "util": float(util), "used": float(used), "total": float(total), "temp": float(temp),
                "power": float(power)}
    except Exception:
        return None


def spark(values: list[float], width: int = 48) -> Text:
    if not values:
        return Text("waiting for first loss…", style="dim")
    vals = values[-width:]
    lo, hi = min(vals), max(vals)
    t = Text()
    for i, v in enumerate(vals):
        level = 0 if hi == lo else int((v - lo) / (hi - lo) * (len(SPARK) - 1))
        shade = ["#ff5f87", "#ff875f", "#ffaf5f", "#d7d75f", "#87d75f", "#5fd7af", "#5fafff", "#8787ff"][len(SPARK) - 1 - level]
        t.append(SPARK[level], style=shade)
    return t


def bar(done: float, total: float, style: str, width: int = 44) -> ProgressBar:
    return ProgressBar(total=max(total, 1), completed=min(done, total), width=width, complete_style=style,
                       finished_style="green", style="grey23")


def fmt_time(s: float) -> str:
    s = int(max(s, 0))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def gpu_panel(g: dict | None) -> Panel:
    if not g:
        return Panel(Text("GPU stats unavailable", style="dim"), title="GPU", border_style="grey37")
    t = Table.grid(padding=(0, 1))
    t.add_column(width=6, style="bold")
    t.add_column()
    t.add_column(justify="right", width=16)
    t.add_row("util", bar(g["util"], 100, "magenta", 30), f"{g['util']:.0f}%")
    t.add_row("vram", bar(g["used"], g["total"], "cyan", 30), f"{g['used'] / 1024:.1f}/{g['total'] / 1024:.0f} GB")
    heat = "green" if g["temp"] < 70 else "yellow" if g["temp"] < 80 else "red"
    t.add_row("temp", bar(g["temp"], 90, heat, 30), f"{g['temp']:.0f}°C  {g['power']:.0f} W")
    return Panel(t, title=f"[bold]{g['name']}[/]", border_style="grey37")


def run_panel(s: dict) -> Panel:
    phase = s.get("phase", "?")
    now = time.time()
    elapsed = now - s.get("started", now)
    t = Table.grid(padding=(0, 1))
    t.add_column(width=9, style="bold")
    t.add_column()
    t.add_column(justify="right", width=22)
    step, total = s.get("step", 0), s.get("total_steps", 0)
    if total:
        rate = step / max(elapsed, 1e-6) if step else 0
        eta = (total - step) / rate if rate and phase == "training" else 0
        t.add_row("steps", bar(step, total, ACCENT), f"{step}/{total}  eta {fmt_time(eta)}" if phase == "training" else f"{step}/{total}")
        ep = s.get("epoch") or 0
        t.add_row("epoch", bar(ep, s.get("epochs", 1), "#5fafff"), f"{ep:.2f}/{s.get('epochs', 1):g}")
    losses = s.get("loss", [])
    loss_txt = f"{losses[-1]:.4f}" if losses else "–"
    if s.get("eval_loss") is not None:
        loss_txt += f"  dev {s['eval_loss']:.4f}"
    t.add_row("loss", spark(losses), loss_txt)
    sc = s.get("scoring")
    if sc:
        t.add_row("scoring", bar(sc["done"], sc["total"], "cyan"), f"{sc['done']}/{sc['total']} {sc['dataset']}")
    status = Text.assemble(("● ", PHASE_STYLE.get(phase, "white")), (phase.upper(), PHASE_STYLE.get(phase, "white")),
                           (f"   {fmt_time(elapsed)} elapsed", "dim"),
                           (f"   {s.get('message', '')}" if s.get("message") and phase != "training" else "", "dim"))
    title = f"[bold]{s['run']}[/] · {s.get('kind', '')} · [dim]{s.get('model', '')}[/]"
    return Panel(Group(status, t), title=title, border_style=PHASE_STYLE.get(phase, "white").split()[-1])


def pct(x) -> str:
    return "–" if x is None else f"{100 * x:.1f}%"


def results_panel(runs: list[dict], baseline: dict) -> Panel | None:
    rows = [(r["run"], r["results"]) for r in runs if r.get("results")]
    if not rows:
        return None
    t = Table(box=None, header_style="bold", pad_edge=False)
    t.add_column("dataset")
    t.add_column("rules", justify="right", style="dim")
    for name, _ in rows:
        t.add_column(name, justify="right")
    t.add_column("false alarms", justify="right")
    for ds in DATASETS:
        base = baseline.get(ds, {})
        cells = [ds, pct(base.get("secret_recall"))]
        fa = []
        for _, res in rows:
            m = res.get(ds)
            if not m:
                cells.append(Text("…", style="dim"))
                continue
            better = base and m["secret_recall"] is not None and m["secret_recall"] > base["secret_recall"] + 1e-9
            worse = base and m["secret_recall"] is not None and m["secret_recall"] < base["secret_recall"] - 1e-9
            cells.append(Text(pct(m["secret_recall"]), style="bold green" if better else "red" if worse else "white"))
            fa.append(f"{pct(m['false_alarms'])} vs {pct(base.get('false_alarms'))}")
        cells.append(Text(fa[-1] if fa else "", style="dim"))
        t.add_row(*cells)
    return Panel(t, title="[bold]secret recall vs rule baseline[/] (green = better)", border_style="green")


def header() -> Panel:
    title = Text()
    for ch, color in zip("AGENT LEAK GUARD", ["#7c5cff", "#7f62ff", "#8468ff", "#896eff", "#8e74ff", "#937aff", "#9880ff",
                                               "#9d86ff", "#a28cff", "#a792ff", "#ac98ff", "#b19eff", "#b6a4ff", "#bbaaff",
                                               "#c0b0ff", "#c5b6ff"]):
        title.append(ch, style=f"bold {color}")
    title.append("   training dashboard", style="dim")
    return Panel(Align.center(title), border_style=ACCENT, padding=(0, 1))


def load_runs() -> list[dict]:
    runs = []
    for f in sorted(RUNS.glob("*/progress.json"), key=lambda f: f.stat().st_mtime):
        try:
            runs.append(json.loads(f.read_text()))
        except (OSError, json.JSONDecodeError):
            pass
    return runs


def compute_baseline(data: Path) -> dict:
    from guard.baselines import rules
    from guard.evaluate import datasets, score
    return {ds: score(rules, rows) for ds, rows in datasets(data).items()}


def render(baseline: dict):
    runs = load_runs()
    parts = [header(), gpu_panel(gpu())]
    parts += [run_panel(r) for r in runs] or [Panel(Text("no runs yet — waiting for training to start", style="dim"))]
    res = results_panel(runs, baseline)
    if res:
        parts.append(res)
    parts.append(Text("ctrl-c to close the dashboard (training keeps running)", style="dim", justify="center"))
    return Group(*parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/guard-data")
    args = ap.parse_args(argv)
    baseline = compute_baseline(Path(args.data))
    try:
        with Live(render(baseline), refresh_per_second=4, screen=True) as live:
            while True:
                time.sleep(0.5)
                live.update(render(baseline))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
