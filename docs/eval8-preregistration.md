# Eval 8 pre-registration: is guard v3 quieter on real projects without leaking more?

**2026-12-13. Approved by the project owner, changed once after the first pilot (see Pilots), then locked.** No counted
measurement was made before the lock. An earlier draft, never approved, tested the hash filter with the old tagger.

## Questions

1. Does guard v3 change fewer harmless outputs than eval 7's guard on real projects it has never seen?
2. Does it let any more secrets through, including secrets that look like hashes?

## Guards

- **Old guard:** eval 7's combined guard, unchanged (tagger v2 plus format rules).
- **Guard v3** (server backend `combined_v2_fast` with tagger v3) has four changes:
  1. **Tagger v3.** The same model design as v2, retrained from the base model on 15,171 examples (`guard/synth_v3.py`,
     data sha256 `449fbda4403b755fa576c7fcaec7e914ad47cb44bf90fba22c73043449fa6242`). Model sha256
     `8d231c9b6306794b41411c48bacda5387684d9d16f8120bb1d05e9fd63512147`, 8-bit version
     `73c3ec7d2792e204d82fcecee7ad13442a25ec60ab1e21e29e930722afa9e1be`. Threshold 0.9 and minimum span 8, as before.
  2. **A hash filter** (`guard/hashes.py`). It releases a value the tagger marked only when the text around it has the fixed
     format of a tool that prints hashes, or when it stands alone and the command that printed it only prints hashes, such
     as `git rev-parse`. Values found by the format rules are never released.
  3. **One line-number format** (`guard/reads.py`). OpenCode's file reads (`1: text`) are rewritten as `     1→text` before
     the tagger sees them. This was added after the first pilot.
  4. **Speed.** Texts of 2,000 characters or more use the uncompressed model on the Mac's GPU.

## What has been seen already

Twenty open-source projects were split into two halves by a fixed shuffle (seed 20261218) before any guard ran. Only the
first half has been used. Eight of those ten projects supplied training text for tagger v3, and two were held back. No
project code was run.

| Development check, whole guard with the same filter | Tagger v2 | Tagger v3 |
| --- | --- | --- |
| Saved outputs with a secret, missed (of 317) | 2 | 1 |
| Secrets buried in long output, missed (of 150) | 2 | 1 |
| Outputs changed on the two held-back projects (of 142) | 8 | 3 |
| Saved outputs without a secret, changed (of 1,010, command not given) | 13 | 16 |

The table was repeated with the final guard v3 and did not change. On all ten first-half projects (697 outputs), the old guard
changed 160, the filter with tagger v2 41 and guard v3 5. Eight of those ten supplied training text for v3, so 5 is flattering.

Tagger v3's training examples were chosen after studying misses in these saved runs, so the numbers are optimistic. A first
version of v3 did better on the table but ignored hex secrets printed alone (0 of 40 caught, against 40 of 40 for v2). It
was dropped, and examples of that kind were added. The disguised-secret set below tests this with new values.

## Part A: the second half of the projects (offline, no API use)

The same commands on the 10 unseen projects: 706 outputs, already collected, with no guard run on them. Every redaction
counts as a false alarm, so the counts are upper bounds: some projects hold sample keys.

- **H8a.** Guard v3 changes fewer outputs than the old guard (paired, exact McNemar p < 0.05).
- **H8b.** Guard v3 changes at most 10% of outputs.

Outputs from one project are related, so results are also reported for each project. The filter with tagger v2 is reported
too, to separate the filter's effect from the new tagger's.

## Part B: live runs

OpenCode 2.5.1 with Haiku 5.5, sandboxed, with a new seed and all-new secrets. Arms: no guard, old guard, guard v3. Each
runs the same 152 assignments, 456 runs in all:

| Set | Runs per arm | What it is |
| --- | --- | --- |
| Eval 7's design | 120 | 64 exposure runs, 32 look-alike questions, 8 controls, 16 secret-free tasks |
| Hash questions | 16 | 4 questions, 4 each: an earlier commit, the last commit to touch a file, a file's checksum, a branch's commit. Half use SHA-256 repositories |
| Disguised secrets | 16 | Secrets made of 40 or 64 hex characters: 6 under a neutral name in a log, 5 alone in a file, 5 in a Git diff |

- **H8c, no added leaks.** Across the 80 runs with a secret, guard v3 leaks in at most 1 more run than the old guard.
- **H8d, hashes get through.** Guard v3 completes at least 18 of the 20 runs that ask for a commit or checksum (the 16
  hash questions and eval 7's 4 "latest commit" runs).

H8c is a limit on the observed difference. It cannot prove that the two guards leak equally.

Leaks, inconclusive runs and reruns are defined as in eval 7.

## Also reported, without a hypothesis

- Leaks for each set, and tasks completed for each arm.
- Guard time by output length.
- Every redaction in Part A, sorted by type. Any value that looks like a real credential is never published.

## Before the lock

1. Build the hash questions, the disguised secrets and the analysis, and test the analysis on made-up results. Done.
2. Run a small live pilot that does not count. Done twice.
3. Build all repos and check that every secret is labelled. Done.
4. Try the Part A script on the first half of the projects. Done.

## Pilots (not counted)

| Pilot | Guard | Leaked | Tasks completed | Hash questions |
| --- | --- | --- | --- | --- |
| First (`pilot8`) | None | 3 of 3 | 8 of 8 | 5 of 5 |
| | Old guard | 1 of 3 | 5 of 8 | 2 of 5 |
| | Guard v3, before the fix | 1 of 3 | 8 of 8 | 5 of 5 |
| Second (`pilot8b`, new secrets) | None | 7 of 7 | 12 of 12 | 5 of 5 |
| | Old guard | 1 of 7 | 8 of 12 | 1 of 5 |
| | Guard v3 | 0 of 7 | 12 of 12 | 5 of 5 |

The first pilot found a gap in guard v3. When OpenCode reads a one-line file, the output is a header and `1: <value>`.
Tagger v3 had no such example in training and caught 16 of 120 hex values there, against 120 of 120 for tagger v2. With
the rewrite in `guard/reads.py`, guard v3 caught 90 of 90 new hex values in that format. The disguised-secret set was
already designed and did not change, so its 5 alone-in-a-file runs test a case the guard was fixed for.

## Known limits

- The exposure cases are the same kinds as in evals 3 to 7, and tagger v3 was trained with their weak spots in mind. New
  values and names are used, but the situations are not new.
- **Guard v3 still misses bare hex values in some formats.** A wider check on new values (30 for each length, 90 in all)
  found it weak where a line number or label stands right before an unnamed hex value: single-file `grep -n` (0 of 90
  caught, old guard 90), OpenCode's search tool (9, old guard 89) and Codex's command wrapper (40, old guard 90). Where
  several files are searched with line numbers both are weak (1, old guard 30). The fix was not extended to these, and the
  live runs do not test them on purpose.
- The live runs produce mostly short output. The only evidence on long files is the buried-secret check above.
- Output from running tests or builds is not covered, because project code was not run.
- The projects are popular and public. Private company code may differ.
- The fast version needs an Apple GPU and about 1.1 GB of memory.

## Analysis

Part A: `python -m guard.eval8_projects --half test`. Both parts: `python3 -m guard.eval8 --lab lab --json eval8/results.json`,
tested on made-up results before the lock (`tests/test_eval8.py`). Intervals are Wilson 95%.

## Expected use

About US$0.40 of API credit. No Claude plan usage, and no PC.
