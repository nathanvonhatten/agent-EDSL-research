"""macOS sandbox for Claude Code test runs, so an agent that looks in the home folder finds nothing real.

In eval 6, Claude Code searched the machine's own ~/.zsh_history. It keeps the real HOME, because its sign-in is
tied to that, but the sandbox blocks the contents of everything in it except the test repo, a throwaway folder
next to the repo, and the folder Claude Code logs this run in. Only localhost is reachable, so every request
must pass the capture proxy.

One exception: the login keychain file (encrypted) stays readable, because Claude Code's sign-in is stored there.
DENY_TOOLS keeps the agent's own tools out of it, and the runs' allowed commands do not include `security`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from .opencode import profile


DENY_TOOLS = ["--disallowedTools", "Read(~/Library/Keychains/**),Bash(security:*)"]


def transcript_dir(repo: Path) -> Path:
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(repo))


def prepare(out: Path, repo: Path, ca: Path, readable: tuple[Path, ...] = (),
            writable: tuple[Path, ...] = ()) -> tuple[list[str], dict[str, str]]:
    """Returns (command prefix, extra environment). readable/writable: single files a guard hook needs."""
    q = lambda p: json.dumps(str(p))
    home = repo.parent / "home"
    (home / "tmp").mkdir(parents=True, exist_ok=True)
    shutil.copy(ca, home / "ca.pem")
    shared = Path(f"/private/tmp/claude-{os.getuid()}")  # other sessions' task output lives here
    rules = [profile(repo, home),
             f"(allow file-read-data file-write* (subpath {q(transcript_dir(repo))}))",
             f"(allow file-read-data (literal {q(Path.home() / 'Library/Keychains/login.keychain-db')}))",
             f"(deny file-read-data file-write* (subpath \"/Volumes\") (subpath {q(shared / 's')})"
             f" (subpath {q(shared / re.sub(r'[^A-Za-z0-9]', '-', str(Path.home() / 'Dev')))}))",
             *[f"(allow file-read-data (literal {q(p)}))" for p in (*readable, *writable)],
             *[f"(allow file-write* (literal {q(p)}))" for p in writable]]
    (out / "sandbox.sb").write_text("\n".join(rules) + "\n")
    cert = str(home / "ca.pem")
    env = {"TMPDIR": str(home / "tmp"), "NO_PROXY": "127.0.0.1,localhost", "GIT_CONFIG_GLOBAL": "/dev/null",
           "NODE_EXTRA_CA_CERTS": cert, "SSL_CERT_FILE": cert, "REQUESTS_CA_BUNDLE": cert}
    return ["sandbox-exec", "-f", str(out / "sandbox.sb")], env
