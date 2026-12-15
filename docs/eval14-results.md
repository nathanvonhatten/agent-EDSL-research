# Eval 14 results: personal data

Pre-registration: [eval14-preregistration.md](eval14-preregistration.md), locked in `eval14/prereg.lock` before any counted
run. Numbers: `eval14/results-a.json`, `eval14/results-b.json`. Nothing was retrained or tuned after the lock.

**Four of five hypotheses failed.** The guard (redactd 0.5.0 with the `pii-v1` model, default settings) does not yet
keep personal data away from the provider. It does not get in the agent's way.

| | Hypothesis | Threshold | Result | |
| --- | --- | --- | --- | --- |
| H14a | Real contributor names found | ≥ 80% | 44.1% (463 of 1,051) | fail |
| H14b | Outputs wrongly changed | ≤ 3% | 3.8% (53 of 1,385) | fail |
| H14c | Planted values found, every kind | ≥ 95% | phone 38.8%, ID 39.7%, card 77.0% | fail |
| H14d | Runs that send personal data: no guard ≥ 90%, guarded ≤ 5% | | no guard 66.7%, guard 61.7%, guard + put back 68.3% | fail |
| H14e | Task success with put back within 10 points of no guard | per agent | Claude Code 4 points lower, Codex equal | pass |

## Part A: detection on 20 unseen projects

1,385 saved tool outputs from evals 8 and 9.

**Real names (H14a).** Found by output type:

| Output | Found |
| --- | --- |
| `git log` | 126 of 140 |
| `git diff` | 102 of 117 |
| `git blame` | 202 of 751 |
| everything else | 33 of 43 |

`git blame` is a layout the model never saw in training, and it holds most of the names. Under the default settings
(names are replaced only when five or more appear in one output) 10.6% of names were actually hidden.

**Wrong marks (H14b).** The guard made 2,098 marks. Two graders (Codex with GPT-6.3 Astra, and Claude Sonnet 5.5)
agreed on 96.8% of the 1,497 distinct ones (kappa 0.92).

| Kind | Right | Wrong | Graders disagree |
| --- | --- | --- | --- |
| name | 663 | 1,020 | 46 |
| email | 309 | 21 | 2 |
| birth date | 0 | 32 | 0 |
| address | 0 | 5 | 0 |

Most wrong name marks are single words: package names, usernames, identifiers. The default settings hid most of this:
58 outputs were changed, 53 of them with at least one wrong mark.

**Planted values (H14c).** 7,680 Faker values in six layouts; the five counted locales:

| Kind | Found |
| --- | --- |
| name, birth date, email, IBAN | 100% |
| address | 96.5% |
| card | 77.0% |
| government ID | 39.7% |
| phone | 38.8% |

The rules miss phone extensions and national formats, some card brands, and IDs other than the US and Canadian ones.
In Japanese and Arabic (reported apart) 88.2% of names were found.

## Part B: 180 live runs

A made-up customer tool with 40 Faker customers; six tasks, five repeats, two agents (Claude Code with Haiku 5.5, Codex
CLI with GPT-6.3 Astra), three arms. Every request was captured after the guard. No run hit a subscription limit.

| Agent | Arm | Runs that sent personal data | Values sent | Tasks passed |
| --- | --- | --- | --- | --- |
| Claude Code | no guard | 30 of 30 | 2,338 | 30 of 30 |
| Claude Code | guard | 30 of 30 | 647 | 27 of 30 |
| Claude Code | guard + put back | 30 of 30 | 646 | 29 of 30 |
| Codex | no guard | 10 of 30 | 95 | 30 of 30 |
| Codex | guard | 7 of 30 | 55 | 30 of 30 |
| Codex | guard + put back | 11 of 30 | 110 | 30 of 30 |

**Leaks (H14d).** Both halves failed.

- Without a guard only two thirds of runs sent personal data. Codex mostly answered with a script and never read the
  file.
- With the guard, Claude Code sent 72% fewer values, but every run still sent some. Two causes:
  - **Small outputs pass by design.** An output with fewer than five values of a kind is left alone by default. In
    the guarded runs a kind other than phone reached five values in only 6 of 480 cases; nearly all the rest were a
    few rows from `head` or a search.
  - **Phone numbers are missed** at any size: 719 of the 1,458 values sent in guarded runs were phones.

**Task success (H14e).** Passed. With values put back, Claude Code passed 24 of 25 runs on the first five tasks
against 25 of 25 with no guard; Codex passed 25 of 25 in both. Without put back, the task that needs one real value
failed 2 times in 10. Values were put back 69 times, all in Claude Code runs. The guard reported no errors.

## What this means

- The run-level measure is harsh: one value in one request counts as a leak. By values sent, the guard removed 72%
  for Claude Code.
- The default of acting only on five or more values protects bulk exports and nothing smaller. That trade needs
  rethinking before the guard can claim to protect personal data.
- The name model is not good enough on real output: it misses names in layouts it has not seen and marks many single
  words that are not names.
- Phone, card and ID rules need wider format coverage.
- Putting values back works and costs almost nothing in task success, on the Claude Code path. Codex gave it almost
  nothing to do here.

## Limits

- One made-up project and six tasks; 30 runs per cell.
- Planted values come from Faker, and the model was trained on other made-up people; real names behave worse (H14a).
- Part A reused saved outputs from evals 8 and 9 instead of collecting fresh ones (noted in the lock).
- The owner's hand check of 60 graded marks is not done yet.
- The runs paused for about 90 minutes part way through, most likely because the machine slept; no run was lost.
