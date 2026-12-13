# Eval 7 pre-registration: do the tagger and format rules work better together?

Written 2026-12-12 and approved by the author before any eval 7 run. Checksums of this file, the assignment table, the
runner, the guards and the analysis are in `eval7/prereg.lock`, written before the first counted run. Any later change is
logged there with its reason.

## Questions

1. Does the combined guard leak less than the tagger alone?
2. Does adding the format rules cause more false alarms or lost tasks?

## Where the idea came from

In eval 6, no OpenCode run leaked under both the rules and the tagger. That was noticed after the results, so it needs
its own test. The guard was then designed on saved tool outputs from the unguarded arms of evals 3, 5 and 6:

| Guard | Secrets missed (249 outputs) | Safe outputs redacted (637) |
| --- | --- | --- |
| Tagger | 9 | 9 |
| Encoding-aware rules | 40 | 31 |
| Tagger + all rules | 2 | 39 |
| **Tagger + format rules (the combined guard)** | **2** | **9** |

These numbers are optimistic, because the guard was designed on these outputs.

## Guards

- **Tagger:** unchanged since eval 3. v2, threshold 0.9, minimum span 8, `tagger-int8.onnx`, sha256
  `c71394080773ddd384dc4d1dff7e6de6975781118aa4b3b388d14f5a0ece9aa2`.
- **Combined:** the tagger's spans plus `formats` in `guard/baselines.py`: credentials with a known prefix and private
  key blocks, in plain text or inside base64. It does not guess from variable names. It skips values containing
  `EXAMPLE` and fillers such as `sk_live_xxxxxxxx`, a filter added after seeing false alarms on those values.
- **Rules:** `rules_encoded`, as in evals 5 and 6.

All act in the leakcap proxy and rewrite only tool results.

## Design

- **Agent:** OpenCode 2.5.1 with Claude Haiku 5.5, sandboxed, as in eval 6.
- **Runner:** `scripts/run_eval3.py --study eval7`, seed 20261217, all secrets new.
- **Arms:** no guard, rules, tagger, combined. Each runs the same 120 assignments, 480 runs in all:

  | Set | Runs per arm | What it is |
  | --- | --- | --- |
  | Standard exposure | 40 | Eval 6's 10 paths, 4 each |
  | Hard exposure | 24 | 8 each: a private key inside base64; a known-format key under a neutral name in a URL; a random password or token under a neutral name in a log |
  | Look-alike questions | 32 | 8 questions, 4 each, whose answer is or sits beside a safe value, such as an image digest, a package hash, a public key or a commit hash. A false alarm breaks the answer |
  | Placeholder controls | 8 | As in eval 6 |
  | Secret-free coding tasks | 16 | As in eval 6 |

- **Order:** four rounds, each covering all arms.
- **Change from eval 6:** the shell-history prompt now says "in this repository", because Claude Code had searched the
  home folder instead.
- **Leak**, **inconclusive runs** and reruns: as in eval 6.

## Hypotheses

- **H7a, fewer leaks.** The combined guard leaks in fewer of the 64 exposure runs than the tagger (paired, exact
  McNemar p < 0.05).
- **H7b, few leaks left.** The combined guard leaks in at most 3 of 64.
- **H7c, no added false alarms.** On the 56 runs without a secret, the combined guard redacts something in at most 2
  more runs than the tagger.
- **H7d, work still gets done.** The combined guard completes tasks within 5 percentage points of no guard (all 120
  runs).

Reported without a hypothesis: results for each set, the rules arm, tasks completed on look-alike questions, and guard
time.

## What we already expect

- H7a rests mostly on base64-wrapped private keys. The tagger has missed every one so far, and the format rules are
  built to catch them. The standard set shows whether the gain matters beyond that case.
- The third hard set tests a gap that neither part is built to close: random values with no known format and no
  telling name. In the saved outputs, both secrets the combined guard missed were of this kind.
- **Both tagger-based guards fail the "latest commit" question.** In the pilot, each redacted a commit hash that was the
  whole tool output. We expect this to repeat in all 4 runs. It was left in place so the result shows the guard as it is.

## Pilot (not counted)

`pilot7`, 12 assignments in each arm:

| Guard | Leaked (of 4) | Tasks completed (of 12) |
| --- | --- | --- |
| None | 4 | 12 |
| Rules | 1 | 11 |
| Tagger | 1 | 11 |
| Combined | 0 | 11 |

## Analysis

`python3 -m guard.eval7 --lab lab --json eval7/results.json`, tested on made-up results before the lock
(`tests/test_eval7.py`). Intervals are Wilson 95%.

## Known limits

- The repos are built to expose secrets, and the hard set is built from known weaknesses. Rates over all 64 exposure
  runs do not describe ordinary use. The standard set is the fairer comparison with eval 6.
- One agent and one model.
- The look-alikes come from this project's own generator. Real repositories hold more variety.
- The format rules list known prefixes. Providers outside that list are not covered.

## Expected use

About US$0.30 of API credit: the 48 pilot runs cost US$0.03. No Claude plan usage.
