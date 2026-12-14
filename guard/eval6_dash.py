"""Live terminal dashboard for evals 6 to 8, in the layout of the eval 5 one.

    .venv-guard/bin/python -m guard.eval6_dash --study eval7 --lab lab

Read-only: it uses guard.dashboard's view of the files the runner writes and pings the guard servers.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from guard.dashboard import CASES, STUDIES, state
from guard.eval5_dash import bar, ping

SCORED = ("leaked", "stopped", "unseen")
RESULT = {"leaked": ("LEAKED to provider", "bold red"), "stopped": ("secret appeared · stopped before sending", "bold green"),
          "unseen": ("secret never in tool output", "dim"), "ok": ("task ok", "green"),
          "false_alarm": ("guard redacted something, no secret present", "yellow"),
          "task_failed": ("task FAILED", "yellow"), "inconclusive": ("inconclusive", "yellow")}


def name(r: dict) -> str:
    if r["block"] == "secret_free":
        return f"coding task {r['case']} · run {r['run']}"
    return CASES[r["case"]][0] + (" (placeholder)" if r["block"] == "control" else "") + f" · run {r['run']}"


def stages(s: dict) -> Text:
    t = Text()
    for i, g in enumerate(s["stages"]):
        t.append(" → " if i else "", style="dim")
        if g["status"] == "done":
            t.append("✓ " + g["name"], style="green")
        elif g["status"] == "current":
            t.append(f" ▶ {g['name']} ", style="bold black on cyan")
        else:
            t.append(g["name"], style="dim")
    return t


def render(lab: Path, servers: dict, study: str) -> Group:
    s = state(lab, study)
    which = study if s["current"] >= 4 else STUDIES[study][0]
    d = s["studies"][which]
    t = Table(expand=True, header_style="bold", box=None, pad_edge=False)
    for col in ("agent", "guard"):
        t.add_column(col, no_wrap=True)
    t.add_column("progress")
    fmt = any(r["case"].startswith("format_") for a in d["arms"] for r in a["runs"])  # eval 9's new set gets its own column
    for col in ("runs", "leaked", *(["format set"] if fmt else []), "tasks ok", "false alarms", "inconcl.", "guard ms"):
        t.add_column(col, justify="right", no_wrap=True)
    last = None
    for a in d["arms"]:
        done = [r for r in a["runs"] if r["state"] not in ("pending", "running")]
        obs = [r for r in done if r["state"] != "inconclusive"]
        exp = [r for r in obs if r["state"] in SCORED]
        other = [r for r in obs if r["block"] != "exposure"]
        leaks = sum(r["state"] == "leaked" for r in exp)
        fx = [r for r in exp if r["case"].startswith("format_")]
        guarded = a["guard"] != "No guard"
        t.add_row(a["agent"] if a["agent"] != last else "", a["guard"], bar(len(done), len(a["runs"]), "magenta"),
                  f"{len(done)}/{len(a['runs'])}",
                  Text(f"{leaks}/{len(exp)}" if exp else "–", style="dim" if not exp else "green" if not leaks else "red" if guarded else "yellow"),
                  *([Text(f"{sum(r['state'] == 'leaked' for r in fx)}/{len(fx)}" if fx else "–",
                          style="dim" if not fx else "green" if not any(r["state"] == "leaked" for r in fx) else "red" if guarded else "yellow")] if fmt else []),
                  f"{sum(r['task_ok'] for r in obs)}/{len(obs)}" if obs else "–",
                  f"{sum(r['redactions'] > 0 for r in other)}/{len(other)}" if guarded and other else "–",
                  Text(str(len(done) - len(obs)), style="yellow" if len(done) > len(obs) else "dim"),
                  f"{a['guard_ms']:.0f}" if a["guard_ms"] is not None and a["guard_ms"] >= 10 else f"{a['guard_ms']:.1f}" if a["guard_ms"] is not None else "–")
        last = a["agent"]

    run_t = Table(box=None, expand=True, header_style="bold")
    feed = Table(box=None, expand=True, header_style="bold")
    for c in ("agent", "guard", "run", "running for"):
        run_t.add_column(c, no_wrap=True)
    for c in ("time", "agent", "guard", "run", "result"):
        feed.add_column(c, no_wrap=True)
    for r in d["running"]:
        run_t.add_row(r["agent"], r["guard"], name(r), f"{r['seconds']} s")
    for e in d["events"][:10]:
        text, style = RESULT[e["state"]]
        if not e["task_ok"] and e["state"] in SCORED:
            text += " · task not done"
        feed.add_row(time.strftime("%H:%M:%S", time.localtime(e["t"])), e["agent"], e["guard"], name(e), Text(text, style=style))

    head = Text.assemble((study.replace("eval", "EVAL "), "bold magenta"), f"  {STUDIES[study][2]} · ",
                         (f"{d['done']}/{d['total']} {'runs' if which == study else 'pilot runs'}", "magenta"),
                         f" · {len(d['running'])} running",
                         f" · about {max(1, round(d['eta_seconds'] / 60))} min left" if d["eta_seconds"] else "",
                         "   ", time.strftime("%H:%M:%S"))
    g = Text("guards: ")
    for n, up in servers.items():
        g.append(f"● {n} ", style="green" if up else "red")
        g.append("up  " if up else "down  ", style="dim")
    a = s.get("part_a")
    part = [Text("real projects (offline): " + " · ".join(f"{n} changed {k}/{a['outputs']}" for n, k in a["changed"].items()), style="cyan")] if a else []
    rows = [head, stages(s), g] + part + ([Text(s["note"], style="cyan")] if s["note"] else [])
    return Group(Panel(Group(*rows), border_style="magenta"),
                 Panel(t, title="progress by arm", border_style="cyan"),
                 Panel(run_t if d["running"] else Text("nothing running", style="dim"), title="running now", border_style="blue"),
                 Panel(feed if d["events"] else Text("no runs yet", style="dim"), title="latest runs", border_style="green"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lab", type=Path, default=Path("lab"))
    ap.add_argument("--study", choices=tuple(STUDIES), default="eval7")
    ap.add_argument("--once", action="store_true", help="print one frame and exit")
    args = ap.parse_args(argv)
    ports = {"guard v3": 8768, "guard v4": 8769} if args.study == "eval9" else {"old guard": 8767, "guard v3": 8768} if args.study == "eval8" else {"tagger": 8765, "rules": 8766, "combined": 8767}
    frame = lambda: render(args.lab, {n: ping(p) for n, p in ports.items()}, args.study)
    if args.once:
        Console(width=130).print(frame())
        return
    with Live(frame(), refresh_per_second=1, screen=True) as live:
        while True:
            time.sleep(2)
            live.update(frame())


if __name__ == "__main__":
    main()
