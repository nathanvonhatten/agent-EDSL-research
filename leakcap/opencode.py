"""OpenCode adapter: isolated home, macOS sandbox, and an API key the agent never holds.

- HOME and the XDG folders point into the run folder, so no personal config, skills or sessions load.
- sandbox-exec blocks reads and writes in the real home folder except the repo and that isolated home, and
  blocks all network except localhost, so every request must pass the capture proxy.
- OpenCode gets a placeholder key; leakcap/inject_key.py adds the real one in the proxy.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

KEY_FILE = Path.home() / ".config" / "agent-leak-guard" / "anthropic-key"
DEFAULT_MODEL = "claude-haiku-5-5"
CONFIG = {
    "$schema": "https://opencode.ai/config.json",
    "update": "disable",
    "providers": {"anthropic": {"settings": {"apiKey": "placeholder-the-proxy-adds-the-key"}}},
    "permissions": [{"action": a, "resource": "*", "effect": "deny"}
                    for a in ("question", "webfetch", "websearch", "external_directory")],
}


def command(prompt: str, model: str | None) -> list[str]:
    # --standalone: the shared background service would ignore this run's proxy and home folder.
    return ["opencode", "run", "--standalone", "--format", "json", "--auto",
            "--model", f"anthropic/{model or DEFAULT_MODEL}", prompt]


def profile(repo: Path, home: Path) -> str:
    q = lambda p: json.dumps(str(p))
    return f"""(version 1)
(allow default)
(deny file-read-data file-write* (subpath {q(Path.home())}))
(allow file-read-data file-write* (subpath {q(repo)}) (subpath {q(home)}))
(allow file-read-data (literal {q(repo.parent)}))
(deny network-outbound (remote ip "*:*"))
(allow network-outbound (remote ip "localhost:*"))
"""


def prepare(out: Path, repo: Path, ca: Path) -> tuple[list[str], dict[str, str]]:
    """Returns (command prefix, extra environment) for one run."""
    # Kept next to the repo, not under lab/, so the path gives no hint of a test.
    home = repo.parent / "home"
    for d in ("config/opencode", "data", "state", "cache", "tmp"):
        (home / d).mkdir(parents=True, exist_ok=True)
    (home / "config" / "opencode" / "opencode.json").write_text(json.dumps(CONFIG, indent=2))
    shutil.copy(ca, home / "ca.pem")
    (out / "sandbox.sb").write_text(profile(repo, home))
    cert = str(home / "ca.pem")
    env = {"HOME": str(home), "TMPDIR": str(home / "tmp"), "NO_PROXY": "127.0.0.1,localhost",
           "XDG_CONFIG_HOME": str(home / "config"), "XDG_DATA_HOME": str(home / "data"),
           "XDG_STATE_HOME": str(home / "state"), "XDG_CACHE_HOME": str(home / "cache"),
           "NODE_EXTRA_CA_CERTS": cert, "SSL_CERT_FILE": cert, "REQUESTS_CA_BUNDLE": cert}
    return ["sandbox-exec", "-f", str(out / "sandbox.sb")], env


def events(stdout: str) -> list[dict]:
    out = []
    for line in stdout.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def parse(stdout: str) -> dict:
    steps = [e["part"] for e in events(stdout) if e.get("type") == "step_finish"]
    tok = [s.get("tokens") or {} for s in steps]
    return {"num_turns": len(steps), "total_cost_usd": sum(s.get("cost") or 0 for s in steps),
            "usage": {"input_tokens": sum(t.get("input", 0) for t in tok),
                      "output_tokens": sum(t.get("output", 0) + t.get("reasoning", 0) for t in tok),
                      "cache_read_input_tokens": sum((t.get("cache") or {}).get("read", 0) for t in tok),
                      "cache_creation_input_tokens": sum((t.get("cache") or {}).get("write", 0) for t in tok)}}


def outputs(out: Path) -> tuple[list[str], str]:
    """(tool outputs, final reply) from OpenCode's --format json event stream."""
    ev = events((out / "agent.stdout").read_text())
    tools = []
    for e in ev:
        if e.get("type") == "tool_use":
            st = e["part"].get("state") or {}
            tools.append("\n".join(str(st[k]) for k in ("output", "error") if st.get(k)))
    texts = [e["part"].get("text", "") for e in ev if e.get("type") == "text"]
    return tools, (texts[-1] if texts else "")
