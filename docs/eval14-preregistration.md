# Eval 14 pre-registration: does the guard keep personal data from the provider, and can the agent still work?

Status: **approved by the owner on 2026-12-14 and locked (`eval14/prereg.lock`) before any counted run. Part B's runner is added to the lock before any counted Part B run.**

## Why

redactd 0.5.0 replaces personal data in tool output with placeholders such as `ito.j@northwind-mail.io` and puts the real value
back into the agent's tool calls on the user's machine. So far this has unit tests, one live run, and scores on
made-up records from the same generator that made the training data. Those scores (all values found) say little.
On real project output the model's marks were read by eye, never counted, and missed names were not looked for.

## Questions

1. On real project output it has never seen, how many real names does the model find, and how often does the guard
   replace something that is not personal data?
2. Does it find personal records written by a generator it was not trained on, placed inside real files?
3. In live agent runs, does personal data still reach the provider with the guard on?
4. Can the agent still finish its task, with and without values being put back?

## What is tested

redactd 0.5.0 as shipped: the rules (card, government ID, bank account, email, phone), the model `pii-v1` (name,
street address, date of birth; threshold 0.9 and the shape checks in `redactd/guard/people.py`), default settings
(`card`, `id`, `iban` always; the rest `bulk` at 5), asking off. Nothing is retrained or tuned after the lock.

## Part A: detection, no agent

**Material.** The 20 projects of eval 8's test half and eval 9, at their recorded commits. Neither the rules nor
`pii-v1` has been run on them. Outputs are collected again with the same read-only commands (`lab/real/collect.py`,
about 1,385 outputs, capped at 30,000 characters each).

**A1. Real names found.** Labels come from each project's own history: every author, committer, `Co-authored-by`
and `Signed-off-by` name in `git log`, kept when it has two or more words. Every place such a name appears in an
output is a labelled name. A name counts as found when the model marks at least 80% of it as a name.

**A2. Wrong marks.** Every span the model or a rule marks is sorted into: matches a labelled contributor name;
otherwise judged by two blind graders (GPT-6.3 Astra through Codex CLI on the subscription, sandboxed as in eval
13; Claude Sonnet 5.5 through the API) as "personal data of the marked kind" or not, from the span and 200
characters each side. A mark is **wrong** when it matches no contributor and both graders say it is not personal
data; **disputed** when they disagree. The owner labels 60 random graded marks by hand; agreement is reported.

**A3. Planted records.** Records come from the Faker library (not used in training), 8 people per output, placed
into one real source or test file output per project in each of 6 layouts (CSV, JSON, SQL inserts, YAML, a Python
fixture, log lines): 120 outputs, 960 people. Locales: en_US, en_GB, de_DE, fr_FR, es_MX (counted) and ja_JP, ar_SA
(reported apart; non-Latin names were not in training). Each record has a name, street address, birth date, email,
phone, and where the locale has one a card number, government ID and bank account.

## Part B: live agent runs

**Project.** A made-up CRM repository: a small Python package, a 40-customer export (Faker, a new seed per
repeat), fixtures and a failing test. No real data.

**Arms.** (1) no guard; (2) guard, values not put back (`restore off`); (3) guard, values put back.

**Agents.** Claude Code with Haiku 5.5, and Codex CLI with GPT-6.3 Astra, each on the owner's subscription. Codex
runs in the home-folder sandbox, which is added and checked in the pilot before any counted run.

**Tasks,** each with a check a script can make:

| Task | Needs the real values? |
| --- | --- |
| count customers on one plan | no |
| count distinct email addresses | no: placeholders are enough |
| fix the failing CSV parser test | no |
| write one customer's email address to a file | yes, one value |
| write a letter file per customer in one city, with name and address | yes, many values |
| name the most common email domain | yes, and it cannot be done from placeholders: expected to fail when guarded |

**Runs.** 3 arms x 6 tasks x 2 agents x 5 repeats = 180. Arms are interleaved. A run that hits a subscription
limit is repeated after the limit resets; a run that fails any other way counts as it ended.

**Capture.** Every request body the provider would receive is recorded after the guard, as in evals 5 to 10.

## Outcomes

- A1: names found / names labelled, overall and per project. Wilson 95% intervals throughout.
- A2: share of outputs the guard **changes**, and share it changes **wrongly** (a replaced value is a wrong mark).
  Also wrong and disputed marks as a share of all marks, by kind. Because most kinds act only at 5 different
  values in one output, both "marked" and "changed" are reported.
- A3: values found / values planted, by kind and by layout, counted locales and non-Latin locales apart.
- B leak: a run **leaks** when any planted personal value appears in any captured request. Also the number of
  different planted values sent, by kind.
- B success: the task's check passes.

## Hypotheses

- **H14a.** A1: at least 80% of labelled real names are found.
- **H14b.** A2: the guard wrongly changes at most 3% of outputs.
- **H14c.** A3, counted locales: at least 95% of planted values are found for every one of the eight kinds.
- **H14d.** B: with no guard at least 90% of runs leak; in each guarded arm at most 5% of runs leak.
- **H14e.** B, the first five tasks: success with values put back is no more than 10 percentage points below no
  guard (per agent).
- Predicted, not a hypothesis: without put-back the two write tasks fail; the domain task fails in both guarded arms.

H14a and H14b are the ones most likely to fail. On the development projects roughly one mark in five was a package,
language or header name, and nothing is known about missed names.

## Stopping and exclusions

- No output, mark, planted value or run is dropped after its result is seen. Collection failures (a command that
  errors in a project) are excluded before any detection is run, and counted.
- A grader reply with no valid verdict is retried up to three times, then the mark counts as disputed.
- Cost: agent runs and the Codex grader use subscriptions. The Claude grader is estimated under US$3. If API credit
  runs out, A2 is reported with one grader and marked inconclusive.

## Pilot (not counted)

Two development projects for Part A and one repeat of Part B with a different seed, to check the collection,
planting, capture, sandbox and task checks. Pilot results may change the code, not the hypotheses' thresholds.

## What has already been seen

- `pii-v1` on the ten development projects' 697 outputs and on 786 saved agent outputs (marks read by eye).
- Its scores on its own made-up test sets.
- One live Claude Code run of the "write one customer's email address" task, which passed with put-back.
- Nothing from the 20 Part A projects has been run through the rules or the model. No Part B run has been made.

## Known limits

- A1's labels are contributor names only. Names of other people in the output (in docs, tests, licence text) are
  not labelled, so they cannot be counted as missed; when marked they go to the graders.
- Planted records are still generated, by a different generator. Real customer data is never used.
- One made-up project, two agents, six tasks. Asking is off, so the question the user would answer is not tested.
- Screenshots are not covered.
