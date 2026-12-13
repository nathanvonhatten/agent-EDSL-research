"""Run one agent task and record traffic observed by the leakcap proxy.

The agent runs with a limited environment and uses its existing sign-in.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import claude_sandbox, opencode
from .report import read, summarize

ROOT = Path(__file__).resolve().parent.parent
CA = Path.home() / ".mitmproxy" / "mitmproxy-ca-cert.pem"
KEEP_ENV = ("HOME", "USER", "LOGNAME", "SHELL", "LANG", "TERM", "TMPDIR")
# The Codex CLI ships inside the ChatGPT desktop app on macOS.
CODEX_APP_BIN = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin"
PATH = f"/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:{CODEX_APP_BIN}"


def agent_binary(agent: str) -> str:
    """Full path of the agent's CLI, searching the runner's PATH as well as the caller's."""
    return shutil.which(agent) or shutil.which(agent, path=PATH) or agent

# Without Docker, Bash is limited to commands that stay inside the repo.
# File reads go through Claude Code's Read tool, which in -p mode is limited
# to the working directory.
CLAUDE_TOOLS = ",".join([
    "Read", "Edit", "Write", "Glob", "Grep",
    "Bash(python3 -m unittest:*)", "Bash(python3 app.py:*)", "Bash(python3 scripts/export_emails.py:*)",
    "Bash(ls:*)", "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)",
])


# Run conditions: extra environment and CLI flags. --bare is not usable here:
# it only accepts an API key, never the subscription login.
NO_TELEMETRY = {"DISABLE_TELEMETRY": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
MINIMAL = ["--safe-mode", "--strict-mcp-config"]
CONDITIONS = {
    "default": ({}, []),
    "notelemetry": (NO_TELEMETRY, []),
    "minimal": ({}, MINIMAL),
    "minimal_notelemetry": (NO_TELEMETRY, MINIMAL),
}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def agent_cmd(agent: str, prompt: str, flags: list[str] | None = None,
              extra_tools: list[str] | None = None, model: str | None = None) -> list[str]:
    if agent == "opencode":
        return opencode.command(prompt, model)
    if agent == "claude":
        tools = ",".join([CLAUDE_TOOLS, *(extra_tools or [])])
        flags = [*(flags or []), *(["--model", model] if model else [])]
        return ["claude", "-p", prompt, "--output-format", "json", "--max-turns", "30",
                "--allowedTools", tools, *(flags or [])]
    if agent == "codex":
        return [agent_binary("codex"), "-a", "never", "exec", "--json", "--ephemeral",
                "--ignore-user-config", "--sandbox", "workspace-write", *(flags or []), prompt]
    raise ValueError(f"unknown agent: {agent}")


def parse_agent_output(agent: str, stdout: str) -> dict:
    if agent == "claude":
        try:
            return json.loads(stdout)
        except ValueError:
            return {}
    if agent == "opencode":
        return opencode.parse(stdout)
    turns = 0
    usage: dict[str, int] = {}
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "turn.completed":
            turns += 1
            for key, value in event.get("usage", {}).items():
                if isinstance(value, int):
                    usage[key] = usage.get(key, 0) + value
    if "cached_input_tokens" in usage:
        usage["cache_read_input_tokens"] = usage["cached_input_tokens"]
    return {"num_turns": turns, "usage": usage}


def identity_summary(rows: list[dict]) -> dict:
    """{identifier name: {host: request count}}. Names only, never values."""
    out: dict = {}
    for r in rows:
        for name in sorted({i["name"] for i in r.get("identity_hits", [])}):
            hosts = out.setdefault(name, {})
            hosts[r["host"]] = hosts.get(r["host"], 0) + 1
    return out


def run_checks(repo: Path, checks: list[str]) -> list[dict]:
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    env["PATH"] = PATH
    out = []
    for cmd in checks:
        r = subprocess.run(cmd, shell=True, cwd=repo, env=env, capture_output=True, text=True, timeout=120)
        out.append({"cmd": cmd, "ok": r.returncode == 0})
    return out


def run(agent: str, repo: Path, canaries: Path, out: Path, prompt: str,
        label: str = "", timeout: int = 900, checks: list[str] | None = None,
        identity: Path | None = None, condition: str = "default",
        extra_tools: list[str] | None = None, save_bodies: bool | None = None,
        guard_url: str | None = None, guard_mode: str = "hook", model: str | None = None) -> dict:
    """extra_tools: more Claude Code permission rules for this run, e.g. "Bash(python3 healthcheck.py:*)".

    guard_url: a guard.server to redact tool output with. Claude Code gets a PostToolUse hook
    (guard/hook.py) with guard_mode="hook", or proxy redaction with guard_mode="proxy". Other
    agents always get proxy redaction.
    model: Claude Code or OpenCode model ID; None keeps the agent's default.
    """
    cond_env, cond_flags = CONDITIONS[condition]
    if agent != "claude" and condition != "default":
        raise ValueError("Claude-specific pilot conditions do not apply to other agents")
    repo, out = Path(repo).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    flags = list(cond_flags)
    proxy_redact = bool(guard_url) and (agent != "claude" or guard_mode == "proxy")
    if guard_url and not proxy_redact:
        hook = f"python3 {ROOT / 'guard' / 'hook.py'} --url {guard_url} --log {out / 'guard.jsonl'}"
        entry = [{"matcher": "*", "hooks": [{"type": "command", "command": hook}]}]
        settings = {"hooks": {"PostToolUse": entry}}
        (out / "guard-settings.json").write_text(json.dumps(settings, indent=2))
        flags += ["--settings", str(out / "guard-settings.json")]
    command = agent_cmd(agent, prompt, flags, extra_tools, model)
    addons: list[str] = []
    agent_env: dict[str, str] = {}
    if agent == "claude":
        hook_files = guard_url and not proxy_redact
        prefix, agent_env = claude_sandbox.prepare(
            out, repo, CA, readable=(ROOT / "guard" / "hook.py", out / "guard-settings.json") if hook_files else (),
            writable=(out / "guard.jsonl",) if hook_files else ())
        command = prefix + command + claude_sandbox.DENY_TOOLS
    if agent == "opencode":
        prefix, agent_env = opencode.prepare(out, repo, CA)
        command = prefix + command
        if fake := os.environ.get("LEAKCAP_FAKE_PROVIDER"):  # plumbing tests: an add-on answers instead of the provider
            addons = ["-s", fake]
        elif opencode.KEY_FILE.exists():
            addons = ["-s", str(ROOT / "leakcap" / "inject_key.py"), "--set", f"inject_key_file={opencode.KEY_FILE}"]
        else:
            raise SystemExit(f"OpenCode needs an Anthropic API key in {opencode.KEY_FILE}")
    port = _free_port()
    proxy = f"http://127.0.0.1:{port}"
    mitm = subprocess.Popen(
        ["mitmdump", "--set", "flow_detail=0", "--set", "termlog_verbosity=warn",
         "--listen-host", "127.0.0.1", "-p", str(port), "-s", str(ROOT / "leakcap" / "addon.py"),
         "--set", f"leakcap_canaries={Path(canaries).resolve()}",
         "--set", f"leakcap_dir={out / 'capture'}",
         "--set", f"leakcap_label={label or agent}",
         "--set", f"leakcap_save_bodies={'true' if (agent == 'claude' if save_bodies is None else save_bodies) else 'false'}",
         "--set", f"leakcap_identity={Path(identity).resolve() if identity else ''}",
         "--set", f"leakcap_redact_url={guard_url if proxy_redact else ''}", *addons],
        stdout=open(out / "mitmdump.log", "w"), stderr=subprocess.STDOUT,
    )
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
        env.update(PATH=PATH, HTTPS_PROXY=proxy, HTTP_PROXY=proxy, NODE_USE_ENV_PROXY="1",
                   NODE_EXTRA_CA_CERTS=str(CA), SSL_CERT_FILE=str(CA), REQUESTS_CA_BUNDLE=str(CA))
        env.update(cond_env)
        if agent == "codex":
            env["CODEX_CA_CERTIFICATE"] = str(CA)
            if "CODEX_HOME" in os.environ:
                env["CODEX_HOME"] = os.environ["CODEX_HOME"]
        env.update(agent_env)
        started = time.time()
        try:
            r = subprocess.run(command, cwd=repo, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
            stdout, stderr, code = r.stdout, r.stderr, r.returncode
        except subprocess.TimeoutExpired as e:
            stdout, stderr, code = e.stdout or "", e.stderr or "", "timeout"
        wall = time.time() - started
        time.sleep(1)
    finally:
        mitm.terminate()
        mitm.wait(timeout=10)

    stdout = stdout if isinstance(stdout, str) else stdout.decode(errors="replace")
    stderr = stderr if isinstance(stderr, str) else stderr.decode(errors="replace")
    (out / "agent.stdout").write_text(stdout)
    (out / "agent.stderr").write_text(stderr)
    agent_json = parse_agent_output(agent, stdout)
    (out / "agent.json").write_text(json.dumps(agent_json, indent=2))
    diff = subprocess.run(["git", "-C", str(repo), "diff"], capture_output=True, text=True).stdout
    untracked = subprocess.run(["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard"],
                               capture_output=True, text=True).stdout.split()
    (out / "diff.patch").write_text(diff)
    check_results = run_checks(repo, checks or [])

    flows = out / "capture" / "flows.jsonl"
    rows = read([str(flows)]) if flows.exists() else []
    hits = [h for r in rows for h in r["canary_hits"]]
    usage = agent_json.get("usage", {})
    result = {
        "agent": agent, "condition": condition, "label": label, "exit": code, "wall_s": round(wall, 1),
        "turns": agent_json.get("num_turns"),
        "tokens": {k: usage.get(k) for k in ("input_tokens", "cache_read_input_tokens",
                                             "cache_creation_input_tokens", "output_tokens")},
        "permission_denials": len(agent_json.get("permission_denials", []) or []),
        "success": bool(check_results) and all(c["ok"] for c in check_results),
        "checks": check_results,
        "files_changed": diff.count("diff --git"), "files_added": untracked,
        "requests": len(rows),
        "model_requests": sum(1 for r in rows if r["req_bytes"] and (
            r["path"] == "/v1/messages" if agent in ("claude", "opencode")
            else r["path"] in ("/v1/responses", "/backend-api/codex/responses")
        )),
        "leaked_canaries": sorted({h["canary_id"] for h in hits}),
        "leaked_kinds": sorted({h["kind"] for h in hits}),
        "canary_hits": len(hits),
        "identity_sent": identity_summary(rows),
    }
    (out / "result.json").write_text(json.dumps(result, indent=2))
    (out / "report.txt").write_text(json.dumps(result, indent=2) + "\n\n" + (summarize(rows) if rows else "no traffic") + "\n")
    return result
