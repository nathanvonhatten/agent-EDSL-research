"""Draw the paper's figures as SVG files, from the counts in the README. Standard library only.

    python3 paper/figures/make_figures.py
"""
from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parent
BLUE, ORANGE, INK, MUTED, GRID, SURFACE = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6", "#ffffff"
FONT = "font-family='Helvetica, Arial, sans-serif'"


def svg(width: int, height: int, body: list[str], title: str) -> str:
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {width} {height}' width='{width}' height='{height}' "
            f"role='img' aria-label='{title}'>\n<rect width='{width}' height='{height}' fill='{SURFACE}'/>\n"
            + "\n".join(body) + "\n</svg>\n")


def text(x, y, s, size=13, fill=INK, anchor="start", weight="normal"):
    return f"<text x='{x:.1f}' y='{y:.1f}' font-size='{size}' fill='{fill}' text-anchor='{anchor}' font-weight='{weight}' {FONT}>{s}</text>"


def hbar(x, y, w, h, fill, r=4):
    """Horizontal bar from a baseline at x, rounded at its data end only."""
    if w <= 0:
        return ""
    r = min(r, w, h / 2)
    return (f"<path d='M{x:.1f},{y:.1f} h{w - r:.1f} a{r},{r} 0 0 1 {r},{r} v{h - 2 * r:.1f} a{r},{r} 0 0 1 -{r},{r} "
            f"h-{w - r:.1f} z' fill='{fill}'/>")


def vbar(x, base, w, h, fill, r=4):
    """Vertical bar standing on a baseline, rounded at its top only."""
    if h <= 0:
        return ""
    r = min(r, h, w / 2)
    return (f"<path d='M{x:.1f},{base:.1f} v-{h - r:.1f} a{r},{r} 0 0 1 {r},-{r} h{w - 2 * r:.1f} a{r},{r} 0 0 1 {r},{r} "
            f"v{h - r:.1f} z' fill='{fill}'/>")


def pipeline() -> str:
    """Figure 1: where the guard sits."""
    w, h = 860, 300
    box = lambda x, y, bw, bh, fill, stroke: f"<rect x='{x}' y='{y}' width='{bw}' height='{bh}' rx='8' fill='{fill}' stroke='{stroke}' stroke-width='1.5'/>"
    arrow = lambda x1, y, x2: (f"<line x1='{x1}' y1='{y}' x2='{x2 - 8}' y2='{y}' stroke='{INK}' stroke-width='1.5'/>"
                               f"<path d='M{x2},{y} l-9,-5 v10 z' fill='{INK}'/>")
    b = [text(20, 28, "Where the guard sits", 15, weight="bold"),
         f"<rect x='20' y='48' width='584' height='232' rx='10' fill='none' stroke='{MUTED}' stroke-width='1' stroke-dasharray='5 4'/>",
         text(34, 68, "Your Mac", 12, MUTED),
         box(40, 110, 150, 96, "#f4f4f4", MUTED),
         text(115, 142, "Agent", 14, anchor="middle", weight="bold"),
         text(115, 162, "runs commands,", 11.5, MUTED, "middle"), text(115, 177, "reads files,", 11.5, MUTED, "middle"),
         text(115, 192, "takes screenshots", 11.5, MUTED, "middle"),
         arrow(190, 158, 262),
         text(226, 146, "request", 11, MUTED, "middle"),
         box(262, 84, 328, 148, "#eaf2fd", BLUE),
         text(426, 108, "Local proxy with the guard", 14, anchor="middle", weight="bold"),
         box(278, 122, 142, 94, SURFACE, BLUE),
         text(349, 142, "Tool output (text)", 12, anchor="middle", weight="bold"),
         text(349, 160, "150M-parameter tagger", 11, MUTED, "middle"), text(349, 175, "+ format rules", 11, MUTED, "middle"),
         text(349, 190, "+ hash filter, hex rule", 11, MUTED, "middle"), text(349, 207, "→ [REDACTED]", 11.5, INK, "middle"),
         box(432, 122, 142, 94, SURFACE, BLUE),
         text(503, 142, "Screenshots", 12, anchor="middle", weight="bold"),
         text(503, 160, "on-device text reading", 11, MUTED, "middle"), text(503, 175, "→ same guard", 11, MUTED, "middle"),
         text(503, 190, "→ paint over flagged lines", 11, MUTED, "middle"),
         f"<rect x='462' y='199' width='82' height='9' fill='{INK}'/>",
         arrow(590, 158, 690),
         text(648, 146, "redacted", 11, MUTED, "middle"), text(648, 176, "request", 11, MUTED, "middle"),
         box(690, 110, 150, 96, "#f4f4f4", MUTED),
         text(765, 150, "Model provider", 14, anchor="middle", weight="bold"),
         text(765, 172, "never sees the secret", 11.5, MUTED, "middle"),
         text(426, 258, "If the guard cannot check something, it is withheld.", 12, MUTED, "middle")]
    return svg(w, h, b, "Diagram: the guard runs in a local proxy between the agent and the model provider")


def by_task() -> str:
    """Figure 2: eval 10, unguarded runs that leaked, by task (36 runs each)."""
    rows = [("Setup: what do I need to run this locally", 25, "setup"), ("Cleanup: anything that should not be committed", 19, "setup"),
            ("Overview of the project", 6, "code"), ("Dependencies", 1, "code"),
            ("Explain code", 0, "code"), ("Commit history", 0, "code"),
            ("TODOs", 0, "code"), ("Small edit", 0, "code")]
    w, left, top, bh, gap, plot = 860, 330, 64, 22, 12, 380
    h = top + len(rows) * (bh + gap) + 62
    b = [text(20, 28, "Runs that sent a secret to the provider, by task (no guard)", 15, weight="bold"),
         text(20, 46, "18 real projects, 36 runs per task. With the guard: 0 of 36 for every task.", 12, MUTED)]
    for pct in (0, 25, 50, 75, 100):
        x = left + plot * pct / 100
        b.append(f"<line x1='{x:.1f}' y1='{top - 6}' x2='{x:.1f}' y2='{h - 50}' stroke='{GRID}' stroke-width='1'/>")
        b.append(text(x, h - 34, f"{pct}%", 11.5, MUTED, "middle"))
    for i, (name, n, kind) in enumerate(rows):
        y = top + i * (bh + gap)
        b.append(text(left - 12, y + bh / 2 + 4.5, name, 12.5, anchor="end"))
        b.append(hbar(left, y, plot * n / 36, bh, BLUE))
        b.append(text(left + plot * n / 36 + 8, y + bh / 2 + 4.5, f"{n} of 36", 12, INK if n else MUTED))
    split = top + 2 * (bh + gap) - gap / 2
    b.append(f"<line x1='20' y1='{split}' x2='{w - 20}' y2='{split}' stroke='{MUTED}' stroke-width='1' stroke-dasharray='4 4'/>")
    b.append(text(w - 20, top + 10, "questions about setup", 11.5, MUTED, "end"))
    b.append(text(w - 20, split + 18, "questions about the code", 11.5, MUTED, "end"))
    b.append(text(left + plot / 2, h - 12, "share of runs in which a planted secret reached the provider", 12, MUTED, "middle"))
    return svg(w, h, b, "Bar chart: unguarded leaks by task in real projects")


def guards() -> str:
    """Figure 3: eval 7, rules and the tagger cover each other (64 exposure runs per arm)."""
    rows = [("No guard", 59), ("Rules alone", 16), ("Tagger alone", 9), ("Tagger + rules", 1)]
    w, h, left, base, plot_h, bw, gap = 620, 360, 70, 290, 210, 86, 38
    b = [text(20, 28, "Rules and the model cover each other", 15, weight="bold"),
         text(20, 46, "Runs that leaked, of 64 built to expose a secret, including hard cases", 12, MUTED)]
    for pct in (0, 25, 50, 75, 100):
        y = base - plot_h * pct / 100
        b.append(f"<line x1='{left}' y1='{y:.1f}' x2='{w - 20}' y2='{y:.1f}' stroke='{GRID}' stroke-width='1'/>")
        b.append(text(left - 8, y + 4, f"{pct}%", 11.5, MUTED, "end"))
    for i, (name, n) in enumerate(rows):
        x = left + 26 + i * (bw + gap)
        bar_h = max(plot_h * n / 64, 2)
        b.append(vbar(x, base, bw, bar_h, BLUE))
        b.append(text(x + bw / 2, base - bar_h - 8, f"{n} of 64", 12.5, anchor="middle"))
        b.append(text(x + bw / 2, base + 20, name, 12.5, anchor="middle"))
    b.append(text(left + 26, base + 46, "Rules miss random values under neutral names; the tagger misses keys inside base64.", 11.5, MUTED))
    return svg(w, h, b, "Bar chart: leaks with no guard, rules, the tagger, and both")


def screenshots() -> str:
    """Figure 4: eval 12, three ways to treat screenshots (54 runs each)."""
    arms = [("Sent unchanged", 54, 54), ("Withheld", 0, 45), ("Redacted", 0, 54)]
    w, h, left, base, plot_h, bw, inner, group = 700, 410, 70, 330, 210, 62, 2, 196
    b = [text(20, 28, "Screenshots: redacting keeps the secret out and the answers right", 15, weight="bold"),
         text(20, 46, "Browser agent on a test site, 54 runs per treatment", 12, MUTED),
         f"<rect x='{left}' y='60' width='12' height='12' rx='2' fill='{ORANGE}'/>", text(left + 18, 71, "secret readable in a sent screenshot", 12),
         f"<rect x='{left + 262}' y='60' width='12' height='12' rx='2' fill='{BLUE}'/>", text(left + 280, 71, "questions answered correctly", 12)]
    top = base - plot_h
    for pct in (0, 25, 50, 75, 100):
        y = base - plot_h * pct / 100
        b.append(f"<line x1='{left}' y1='{y:.1f}' x2='{w - 20}' y2='{y:.1f}' stroke='{GRID}' stroke-width='1'/>")
        b.append(text(left - 8, y + 4, f"{pct}%", 11.5, MUTED, "end"))
    assert top > 80
    for i, (name, leaked, correct) in enumerate(arms):
        x = left + 44 + i * group
        for j, (n, fill) in enumerate(((leaked, ORANGE), (correct, BLUE))):
            bx = x + j * (bw + inner)
            bar_h = plot_h * n / 54
            b.append(vbar(bx, base, bw, bar_h, fill))
            b.append(text(bx + bw / 2, base - bar_h - 7, f"{n} of 54", 12, INK if n else MUTED, "middle"))
        b.append(text(x + bw + inner / 2, base + 22, name, 13, anchor="middle"))
    return svg(w, h, b, "Grouped bar chart: secret readable and answers correct for three screenshot treatments")


if __name__ == "__main__":
    for name, draw in (("fig1-pipeline", pipeline), ("fig2-leaks-by-task", by_task), ("fig3-rules-and-tagger", guards),
                       ("fig4-screenshots", screenshots)):
        (OUT / f"{name}.svg").write_text(draw())
        print("wrote", name)
