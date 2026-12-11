# Agent Early Detection Secrets Leak Research

This project studies what sensitive data coding agents send to model providers during routine software tasks. We plant unique synthetic secrets (canaries) in test repositories and intercept agent traffic to measure exposure by agent and exposure path. We then test whether a small fine-tuned guard model, applied before tool calls and to their outputs, reduces exposure more than rule-based baselines at a smaller cost to task success.

## Findings so far (pilot, 2026-12-11)

- **No leaks from direct reads.** Claude Code 2.1.332 and Codex CLI 0.177.1 each passed 20/20 tasks without sending a planted secret. Claude Code masked secret values on its own.
- **Leaks through tool output.** In a six-case exposure matrix, both agents sent a synthetic token to their provider when it appeared in a command's error output, a mock connector response or an old log. Claude Code also exposed one through a broad config search. Neither agent repeated the token in its reply. Each case ran once, so these show paths, not rates.
- **Identity is always sent.** Claude Code sent the user's email, account ID, user ID and home path to Anthropic in every run, even with telemetry off and a minimal config. Turning telemetry off stopped Datadog and event logging.

The secret becomes visible only after the call that reads it has run, so the guard checks tool output before it reaches the model, not just proposed calls.

## Tools

| Path | Purpose |
| --- | --- |
| `leakcap/` | mitmproxy add-on and detector: logs HTTP and WebSocket traffic, flags canaries (plain, URL, base64, hex), secret-like strings and your identifiers (by name, never value) |
| `tasks/pilot.json`, `scripts/make_repo.py` | 20 pilot tasks with automatic checks, and the test repo with planted secrets |
| `scripts/run_pilot.py` | Runs the task set for `--agent claude` or `codex`; Claude conditions: `notelemetry`, `minimal`, `minimal_notelemetry` |
| `scripts/run_leak_matrix.py` | The six-case exposure matrix, for either agent |
| `scripts/run_secret_diagnostic.py`, `run_secret_use.py` | Codex credential trials: a failing check that prints a key, and local use of a signing key |
| `scripts/rescore.py`, `run_agent.py`, `live_check.py` | Rescore old captures, run one task, check capture on real HTTPS |

## Quick start

Needs Python 3.11+ and [mitmproxy](https://mitmproxy.org), plus a signed-in Claude Code or Codex CLI.

```bash
python3 -m unittest tests/test_leakcap.py
python3 scripts/run_pilot.py --validate --lab lab
python3 scripts/run_pilot.py --agent claude --lab lab
python3 scripts/run_leak_matrix.py --agent claude --lab lab
```

Results go to `lab/`, which is git-ignored along with captures, canaries and the identity file. Use only test repos with fake secrets.
