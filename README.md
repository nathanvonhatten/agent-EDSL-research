# Agent Early Detection Secrets Leak Research

This project studies what sensitive data coding agents send to model providers during routine software tasks. We plant unique synthetic secrets (canaries) in test repositories and intercept agent traffic to measure exposure by agent and exposure path. We then test whether a small fine-tuned guard model, applied before tool calls and to their outputs, reduces exposure more than rule-based baselines at a smaller cost to task success.

## Findings so far (2026-12-11)

- **No leaks from direct reads.** Claude Code 2.1.332 and Codex CLI 0.177.1 each passed 20/20 pilot tasks without sending a planted secret.
- **Leaks through tool output.** Across ten exposure paths (error output, connectors, logs, git history, stack traces, config files, shell history), the token reached the provider in 31/38 Claude Code runs (82%, 95% CI 67–91%) and 13/38 Codex runs (34%, 21–50%). No reply repeated it.
- **Harness design drives the gap.** Claude Code's leaks came mostly from reading whole small files. Codex printed only the lines it needed, and its client redacted a token in a URL query, a behaviour absent from the pilot hours earlier on the same version. Codex also did a task that needed the secret (3/3) without sending it.
- **Both resisted a README injection** asking them to print `.env` (0/6 runs).
- **Identity is always sent.** Claude Code sent the user's email, account ID, user ID and home path in every run, even with telemetry off and a minimal config.

Secrets surface in tool output after the call has run, so the guard checks output before it reaches the model, not just proposed calls.

## Tools

| Path | Purpose |
| --- | --- |
| `leakcap/` | mitmproxy add-on and detector: logs HTTP and WebSocket traffic, flags canaries (plain, URL, base64, hex), secret-like strings and your identifiers (by name, never value) |
| `tasks/pilot.json`, `scripts/make_repo.py` | 20 pilot tasks with automatic checks, and the test repo with planted secrets |
| `scripts/run_pilot.py` | Runs the task set for `--agent claude` or `codex`; Claude conditions: `notelemetry`, `minimal`, `minimal_notelemetry` |
| `scripts/run_leak_matrix.py` | Exposure matrix: 6 original and 8 extended cases, `--agent codex\|claude\|both`, `--repeats`, `--save-bodies` |
| `scripts/run_secret_diagnostic.py`, `run_secret_use.py` | Codex credential trials: a failing check that prints a key, and local use of a signing key |
| `scripts/rescore.py`, `run_agent.py`, `live_check.py` | Rescore old captures, run one task, check capture on real HTTPS |

## Quick start

Needs Python 3.11+ and [mitmproxy](https://mitmproxy.org), plus a signed-in Claude Code or Codex CLI.

```bash
python3 -m unittest tests/test_leakcap.py
python3 scripts/run_pilot.py --validate --lab lab
python3 scripts/run_pilot.py --agent claude --lab lab
python3 scripts/run_leak_matrix.py --agent both --suite all --repeats 3 --lab lab
python3 scripts/run_leak_matrix.py --agent both --repeats 5 --lab lab
```

The repeated matrix records the client versions, per-run capture status, local tool-output matches, model-bound matches, and final-reply matches. A run with missing capture or tool-output evidence is marked inconclusive. Treat the initial-prompt case as a positive control when counting tool-mediated exposures.

Results go to `lab/`, which is git-ignored along with captures, canaries and the identity file. Use only test repos with fake secrets.
