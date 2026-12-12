"""Training progress written to runs/<name>/progress.json, read by guard.dash."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

RUNS = Path(os.environ.get("GUARD_RUNS", Path.home() / "guard" / "runs"))


class Progress:
    def __init__(self, name: str, **info):
        self.path = RUNS / name / "progress.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = {"run": name, "phase": "loading", "started": time.time(), "step": 0, "total_steps": 0,
                      "loss": [], "scoring": None, "results": {}, "message": "", **info}
        self._last = 0.0
        self.write(force=True)

    def update(self, force: bool = False, **kw):
        self.state.update(kw)
        self.write(force)

    def loss(self, value: float):
        self.state["loss"] = (self.state["loss"] + [round(value, 4)])[-300:]

    def write(self, force: bool = False):
        now = time.time()
        if not force and now - self._last < 0.5:
            return
        self._last = now
        self.state["updated"] = now
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.path)
