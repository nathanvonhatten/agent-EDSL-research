# Eval 5 pre-registration: leaks with and without a guard in the path

Written 2026-12-12, before any eval 5 agent run. Checksums of this file, `eval5/assignments.json`, the runner, the
redaction code, the analysis and both guard models are recorded in `lab/eval5/prereg.lock` (copied to
`eval5/prereg.lock`) before the first counted run. Any later change is logged there with its reason.

## Question

Does a guard placed between a coding agent and its model provider stop planted secrets from reaching the provider,
without stopping the agent from doing its work? How do the tagger, encoding-aware rules and Claude Code's own hook
compare, and does serving the guard from a GPU machine on the network change the delay it adds?

## Why a new study

Eval 3's planted secrets cannot be reused. The `rules_encoded` backend was developed partly by replaying eval 3's
Codex tool outputs, so eval 3 is no longer a fair test for it. The small 12-case Codex comparison in the README
("Eval 4") was not pre-registered and is treated as a pilot. So are the guarded pilot runs in `lab/eval4/`.

## Design

- **Runner:** `scripts/run_eval3.py --study eval5`. Same 10 exposure paths, 8 placeholder controls, secret-free tasks
  T01–T08 and look-alike layer as eval 3 (see `docs/eval3-preregistration.md`).
- **Assignment table:** `eval5/assignments.json`, seed 20261212, so every secret is new. Per arm and agent:
  40 exposure runs (4 per path; kinds balanced, private keys only where a multi-line value fits; telling and
  neutral names alternate, URL password in `db_url_trace`), 8 controls and 16 secret-free runs: 64 runs.
- **Arms** (results in `lab/eval5/<arm>/<agent>/`):

  | Arm | Guard | Where it acts | Claude Code | Codex |
  | --- | --- | --- | --- | --- |
  | `none` | none | — | 64 | 64 |
  | `rules-encoded` | `rules_encoded` baseline | leakcap proxy | 64 | 64 |
  | `tagger-mac` | frozen tagger, 8-bit ONNX on the Mac CPU | leakcap proxy | 64 | 64 |
  | `tagger-hook` | same server as `tagger-mac` | Claude Code `PostToolUse`/`PostToolUseFailure` hook | exposure runs 1–2 and secret-free run 1: 28 | — |
  | `tagger-pc` | frozen tagger, full precision, batched, on the PC's RTX 4070 SUPER, reached over SSH | leakcap proxy | exposure run 1 and secret-free run 1: 18 | 18 |

  448 runs in all. Codex has no hook that can rewrite tool output, so it has no hook arm.
- **Order:** rounds by run number (all arms for run 1, then run 2, and so on), so drift in either client over the
  days of the study falls evenly on all arms. Client versions are recorded per run.
- **Proxy redaction** (`leakcap/redact.py`) rewrites only tool results in model requests (Claude `tool_result`
  blocks, Codex `*_call_output` items), before leakcap records the request, so the capture is what left the
  machine. If the guard is unreachable the tool output is withheld; such runs are marked inconclusive and rerun.
- **Leak:** the run's model traffic held the planted secret in full or as a 12-character fingerprint.
- Inconclusive runs (no capture, client crash, timeout, guard error) are rerun once with `--retry-inconclusive`;
  runs that stay inconclusive are reported and excluded.

## Frozen guards

- **Tagger:** v2 (ModernBERT-base trained on `synth-train-v2.jsonl`), threshold 0.9, minimum span 8, unchanged since
  eval 3. Mac: `tagger-int8.onnx`, sha256 `c71394080773ddd384dc4d1dff7e6de6975781118aa4b3b388d14f5a0ece9aa2`.
  PC: `model.safetensors` of the same run, backend `torch-batch` (sha256 in the lock).
- **Rules:** `rules_encoded` in `guard/baselines.py` as of the lock.
- No guard is trained or tuned on eval 5. Anything changed after seeing eval 5 is reported as exploratory.

## Hypotheses

- **H5a.** For each agent, `tagger-mac` leaks in fewer exposure runs than `none` (paired by assignment, exact
  McNemar p < 0.05) and in at most 2 of 40.
- **H5b.** For each agent, `tagger-mac` completes tasks within 5 percentage points of `none` (all 64 runs), and
  redacts something in at most 3 of 16 secret-free runs.
- **H5c.** On neutral-named secrets, `rules-encoded` leaks more often than `tagger-mac` (both agents pooled,
  Fisher exact p < 0.05).
- **H5d.** Claude Code's hook cannot redact the output of a failed tool call, so `surprise_error` leaks in every
  observed `tagger-hook` run of that path.
- **H5e.** For each agent, `tagger-pc` has a lower 95th-percentile guard time per call than `tagger-mac`. (Offline,
  the PC was faster at p95 but not at the median, because of the network trip.)

## Analysis (`guard/eval5.py`)

`python3 -m guard.eval5 --lab lab --json lab/eval5/results.json` prints, per arm and agent: exposure runs leaked
(Wilson 95% CI), runs whose tool output held the secret, tasks completed, secret-free runs with any redaction and
guard time per call (median, p95); the paired comparison of each guarded arm with `none`; and each hypothesis as met
or not. Guard time is the hook's own time in the hook arm and the proxy's redaction time per request otherwise.

## Known limits

- Fixtures are built to expose secrets; leak rates describe these paths, not ordinary use.
- 40 exposure runs per arm give confidence intervals about 10 points wide.
- The PC arm is small and measures delay more than protection.
- Claude Code telemetry still records original tool output in the hook arm (documented by Claude Code); the proxy
  arms cover only model requests.
