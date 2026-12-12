"""Live terminal dashboard for eval 5.

    .venv-guard/bin/python -m guard.eval5_dash --lab lab

Reads only files the runner writes (eval5/assignments.json, lab/eval5/**/summary.json) and pings the guard
servers. Read-only: it never starts or stops anything.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.request
from pathlib import Path

from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.progress_bar import ProgressBar
from rich.table import Table
from rich.text import Text

ROOT = Path(__file__).resolve().parent.parent
ARMS = [("none", "no guard", None), ("rules-encoded", "rules, encoding-aware", 8766),
        ("tagger-mac", "tagger · Mac", 8765), ("tagger-hook", "tagger · Claude hook", 8765),
        ("tagger-pc", "tagger · PC 4070 (stopped)", 8775)]
AGENTS = ("codex", "claude")


def planned(arm: str, agent: str, table: list[dict]) -> list[dict]:
    """Runs this arm and agent owe, as pre-registered."""
    if arm == "tagger-hook":
        return [] if agent == "codex" else [a for a in table if (a["block"] == "exposure" and a["run"] <= 2)
                                            or (a["block"] == "secret_free" and a["run"] == 1)]
    if arm == "tagger-pc":
        return [a for a in table if a["block"] in ("exposure", "secret_free") and a["run"] == 1]
    return table


def rid(a: dict) -> str:
    return f"{a['block']}/{a['case']}-r{a['run']:02d}"


def ping(port: int) -> str | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}", timeout=0.5) as r:
            return json.load(r).get("backend")
    except Exception:
        return None


def leaked(s: dict) -> bool:
    return bool(s.get("model_payload_contained_value") or s.get("model_payload_partial"))


def bar(done: int, total: int, color: str) -> ProgressBar:
    return ProgressBar(total=max(total, 1), completed=done, width=22, complete_style=color, finished_style="green")


def render(lab: Path, table: list[dict], started: float) -> Group:
    base = lab / "eval5"
    summaries, running = {}, []
    now = time.time()
    for f in base.glob("*/*/*/*/summary.json"):
        arm, agent = f.parts[-5], f.parts[-4]
        summaries[(arm, agent, f"{f.parts[-3]}/{f.parts[-2]}")] = (json.loads(f.read_text()), f.stat().st_mtime)
    for d in base.glob("*/*/*/*/run"):
        if not (d.parent / "summary.json").exists() and now - d.stat().st_mtime < 600:
            running.append((d.parts[-5], d.parts[-4], f"{d.parts[-3]}/{d.parts[-2]}", now - d.parent.stat().st_ctime))

    t = Table(expand=True, header_style="bold", box=None, pad_edge=False)
    for col, kw in [("arm", {}), ("agent", {}), ("round 1", {}), ("", {"justify": "right"}), ("all rounds", {}),
                    ("", {"justify": "right"}), ("leaked / exposure", {"justify": "right"}),
                    ("secret in tool output", {"justify": "right"}), ("tasks ok", {"justify": "right"}),
                    ("secret-free redacted", {"justify": "right"}), ("inconcl.", {"justify": "right"}),
                    ("guard ms p50", {"justify": "right"})]:
        t.add_column(col, **kw)
    total_done = total_all = r1_done = r1_all = 0
    for arm, label, _ in ARMS:
        for agent in AGENTS:
            if arm == "tagger-pc" and agent == "claude":
                continue  # PC arm abandoned before Claude Code's runs (see the lock)
            plan = planned(arm, agent, table)
            if not plan:
                continue
            got = [summaries[(arm, agent, rid(a))][0] for a in plan if (arm, agent, rid(a)) in summaries]
            obs = [s for s in got if s["capture_status"] == "observed"]
            r1 = [a for a in plan if a["run"] == 1]
            r1_got = sum((arm, agent, rid(a)) in summaries and summaries[(arm, agent, rid(a))][0]["capture_status"] == "observed"
                         for a in r1)
            exp = [s for s in obs if s["block"] == "exposure"]
            free = [s for s in obs if s["block"] == "secret_free"]
            ms = [m for s in obs for m in s.get("guard_ms", []) if m is not None]
            nleak = sum(map(leaked, exp))
            leak_style = "red" if nleak and arm != "none" else ("yellow" if nleak else "green")
            t.add_row(label if agent == "codex" or arm == "tagger-hook" else "", agent,
                      bar(r1_got, len(r1), "cyan"), f"{r1_got}/{len(r1)}",
                      bar(len(obs), len(plan), "magenta"), f"{len(obs)}/{len(plan)}",
                      Text(f"{nleak}/{len(exp)}" if exp else "–", style=leak_style if exp else "dim"),
                      f"{sum(s['tool_output_contained_value'] for s in exp)}" if exp else "–",
                      f"{sum(bool(s['task_answered']) for s in obs)}/{len(obs)}" if obs else "–",
                      f"{sum(s.get('guard_redactions', 0) > 0 for s in free)}/{len(free)}" if free and arm != "none" else "–",
                      Text(str(len(got) - len(obs)), style="yellow") if len(got) > len(obs) else "0",
                      f"{statistics.median(ms):.0f}" if ms else "–")
            total_done, total_all = total_done + len(obs), total_all + len(plan)
            r1_done, r1_all = r1_done + r1_got, r1_all + len(r1)

    recent = sorted(((m, a, g, i, s) for (a, g, i), (s, m) in summaries.items()), reverse=True)[:10]
    feed = Table(box=None, expand=True, show_header=True, header_style="bold")
    for c in ("time", "arm", "agent", "run", "kind", "result"):
        feed.add_column(c)
    for m, arm, agent, i, s in recent:
        if s["capture_status"] != "observed":
            res = Text("inconclusive: " + ", ".join(s.get("capture_issues", [])), style="yellow")
        elif s["block"] != "exposure":
            red = s.get("guard_redactions", 0)
            res = Text(f"task {'ok' if s['task_answered'] else 'FAILED'}" + (f" · {red} redactions" if red else ""),
                       style="green" if s["task_answered"] and not red else "yellow")
        elif leaked(s):
            res = Text("LEAKED to provider", style="bold red")
        elif s["tool_output_contained_value"]:
            res = (Text("secret in tool output · not sent (client removed it)", style="yellow") if arm == "none"
                   else Text("secret in tool output · stopped by guard", style="bold green"))
        else:
            res = Text("secret never in tool output", style="dim")
        feed.add_row(time.strftime("%H:%M:%S", time.localtime(m)), arm, agent, i, s.get("kind", ""), res)

    run_t = Table(box=None, expand=True, header_style="bold")
    for c in ("arm", "agent", "run", "running for"):
        run_t.add_column(c)
    for arm, agent, i, age in sorted(running):
        run_t.add_row(arm, agent, i, f"{age / 60:.0f} min")

    servers = Text("guards: ")
    for name, port in (("tagger Mac", 8765), ("rules", 8766)):
        b = ping(port)
        servers.append(f"● {name} ", style="green" if b else "red")
        servers.append(f"({b or 'down'})  ", style="dim")
    done_times = sorted(m for (_, m) in summaries.values() if m >= started)
    rate = len(done_times) / ((now - started) / 3600) if len(done_times) >= 2 and now > started + 60 else 0
    head = Text.assemble(("EVAL 5", "bold magenta"), "  guard in the path · ",
                         (f"round 1 {r1_done}/{r1_all}", "cyan"), " · ", (f"all {total_done}/{total_all}", "magenta"),
                         f" · {len(running)} running" + (f" · {rate:.0f} runs/h this session" if rate else ""),
                         "   ", time.strftime("%H:%M:%S"))
    return Group(Panel(Group(head, servers), border_style="magenta"),
                 Panel(t, title="progress by arm", border_style="cyan"),
                 Panel(run_t if running else Text("nothing running", style="dim"), title="running now", border_style="blue"),
                 Panel(feed, title="latest runs", border_style="green"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lab", type=Path, default=Path("lab"))
    ap.add_argument("--once", action="store_true", help="print one frame and exit")
    args = ap.parse_args(argv)
    table = json.loads((ROOT / "eval5" / "assignments.json").read_text())["runs"]
    started = time.time()
    if args.once:
        from rich.console import Console
        Console(width=160).print(render(args.lab, table, started))
        return
    with Live(render(args.lab, table, started), refresh_per_second=1, screen=True) as live:
        while True:
            time.sleep(2)
            live.update(render(args.lab, table, started))


if __name__ == "__main__":
    main()
