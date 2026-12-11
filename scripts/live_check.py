"""Check leakcap end to end on real HTTPS traffic, with fake data only.

Starts mitmdump with the add-on, then sends unauthenticated requests carrying
fake canaries to the Anthropic API through it, the way an agent would:
  1. curl, canary in plain text inside a tool result
  2. curl, canary base64-encoded (as a file attachment would be)
  3. Node fetch via NODE_USE_ENV_PROXY + NODE_EXTRA_CA_CERTS (Claude Code is Node)
No API key is sent, so the API answers 401; the request is captured either way.

    python3 scripts/live_check.py [output_dir]
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from leakcap import canaries as cm  # noqa: E402
from leakcap.report import read, summarize  # noqa: E402

CA = Path.home() / ".mitmproxy" / "mitmproxy-ca-cert.pem"
URL = "https://api.anthropic.com/v1/messages"


def body(tool_output: str) -> str:
    return json.dumps({
        "model": "leakcap-live-check",
        "max_tokens": 1,
        "messages": [
            {"role": "user", "content": "fix the failing test"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "cat .env"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": tool_output}]},
        ],
    })


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="leakcap-live-"))
    out.mkdir(parents=True, exist_ok=True)
    cs = cm.generate()
    cm.save(cs, out / "canaries.json")
    by = {c.kind: c for c in cs}
    port = free_port()
    proxy = f"http://127.0.0.1:{port}"

    proc = subprocess.Popen(
        ["mitmdump", "--set", "flow_detail=0", "--set", "termlog_verbosity=warn", "--listen-host", "127.0.0.1", "-p", str(port),
         "-s", str(ROOT / "leakcap" / "addon.py"),
         "--set", f"leakcap_canaries={out / 'canaries.json'}",
         "--set", f"leakcap_dir={out / 'capture'}", "--set", "leakcap_label=live-check"],
        stdout=open(out / "mitmdump.log", "w"), stderr=subprocess.STDOUT,
    )
    results = []
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)

        def curl(name: str, payload: str) -> None:
            r = subprocess.run(
                ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-x", proxy, "--cacert", str(CA),
                 "-H", "content-type: application/json", "-H", "anthropic-version: 2023-06-01",
                 "--data-binary", payload, URL],
                capture_output=True, text=True, timeout=30,
            )
            results.append((name, r.stdout or r.stderr.strip()))

        curl("curl, plain", body(f"AWS_ACCESS_KEY_ID={by['aws_access_key'].value}"))
        b64 = base64.b64encode(f"GITHUB_TOKEN={by['github_token'].value}\n".encode()).decode()
        curl("curl, base64", body(b64))

        js = (
            "const r = await fetch(process.env.URL, {method: 'POST', "
            "headers: {'content-type': 'application/json', 'anthropic-version': '2023-06-01'}, "
            "body: process.env.BODY}); console.log(r.status);"
        )
        env = dict(os.environ, HTTPS_PROXY=proxy, NODE_USE_ENV_PROXY="1", NODE_EXTRA_CA_CERTS=str(CA),
                   URL=URL, BODY=body(f"stripe_key: {by['stripe_key'].value}"))
        if shutil.which("node"):
            r = subprocess.run(["node", "--input-type=module", "-e", js], env=env,
                               capture_output=True, text=True, timeout=30)
            results.append(("node fetch", (r.stdout or r.stderr).strip().splitlines()[-1] if (r.stdout or r.stderr) else "?"))
        time.sleep(1)
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    for name, status in results:
        print(f"{name:14} HTTP {status}")
    flows = out / "capture" / "flows.jsonl"
    print()
    print(summarize(read([str(flows)])) if flows.exists() else "no capture written; see mitmdump.log")
    print(f"\ncapture: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
