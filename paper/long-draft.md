# Secrets in the Tool Output: Measuring and Stopping Credential Leaks from Coding and Browser Agents to Model Providers

**Draft 1, 2026-12-14.** [Author name and affiliation to add.]

> Status of this draft: every number is taken from the project's result files and README. Items in [square brackets] are open and listed at the end. The reference list was written from memory and must be checked before submission.

## Abstract

Coding and browser agents send the output of every tool they run to a model provider. When that output contains a credential, the credential leaves the machine. We measure how often this happens and test a small local guard that prevents it. We plant unique synthetic secrets in repositories and web pages, intercept the agent's traffic, and count runs in which a secret reaches the provider. Across nine pre-registered evaluations and more than 3,300 counted agent runs with three agent clients, we find three things. First, leaks are common and are driven by the client and the task, not by the kind of secret or the model: in 18 real open-source projects with secrets only in git-ignored files, ordinary tasks that never mention secrets sent one to the provider in 51 of 288 runs (17.7%), and in 61% of runs for tasks about project setup. Second, a guard built from a 150-million-parameter token classifier and a small set of rules, running on a laptop between the agent and the provider, reduced this to 0 of 288 runs, and to 0 of 104 on repositories built to expose a secret (100 of 104 unguarded), with no loss in completed tasks and a median delay of 37 to 128 ms per tool output. Third, browser agents add a channel a text guard cannot see: screenshots. Reading each screenshot on the device and painting over what the guard flags reduced the runs in which a model reader could recover the secret from 54 of 54 to 0 of 54, with no loss in correct answers, where withholding screenshots lost 9 of 54. We report the guard's failures along the way, including a retrained version that was worse on formats it had not seen, and we release the model, the capture tool, all plans and results, and an installable tool.

## 1. Introduction

An agent that works in a developer's checkout reads files, runs commands and sends what it sees to a remote model. Checkouts hold secrets: a `.env` file, a registry token in `.npmrc`, a password in a debug log, a token inside a Git remote URL. None of these are committed, and all of them are one `cat`, `grep` or `docker compose config` away. A browser agent has the same problem with page text, console logs and screenshots.

Once a secret is in a request to the provider, the user no longer controls it. It may be stored in logs or retained under the provider's policy, it sits in the context of a model that may later be steered by injected instructions, and for many organisations sending it at all breaks a compliance rule. Existing secret scanners were built for a different place in the workflow: they scan commits and repositories, where the format of the text is known. Tool output is messier. A secret may appear behind a line number, inside a table, in base64, or under a name that says nothing about it.

This paper asks two questions.

1. **How often do agents send secrets to their provider, and what decides it?**
2. **Can a small model running locally remove them before they leave, without breaking the agent's work?**

Our contributions:

- **A measurement method** that makes leaks countable: unique synthetic secrets (canaries), a capture proxy that records exactly what is sent, and matching that survives common encodings (Section 3).
- **Measurements across three clients** (Claude Code, Codex CLI, OpenCode), including the first estimate we know of for ordinary tasks in real projects where nothing is arranged to expose a secret (Sections 4 and 6.3).
- **A guard** that combines a fine-tuned ModernBERT-base token classifier with format rules, a filter for public hashes and a rule for unnamed hex values, and an extension to screenshots that uses on-device text recognition (Section 5).
- **Paired, pre-registered live evaluations** of that guard, in which each guarded run is compared with an unguarded run of the same assignment, and in which the guard's cost to the agent's task is measured alongside its benefit (Section 6).
- **A record of what failed**, kept because each plan and prediction was fixed before the runs (Section 7).
- **Released artifacts:** the model, the capture and evaluation code, nine pre-registrations with checksum locks, and a command-line tool (Section 9).

## 2. Setting and threat model

**The boundary.** We study the boundary between the user's machine and the model provider. A *leak* is a planted secret appearing in a request the agent sends to the provider. We do not study what the provider does with it, and we do not study secrets leaving by other routes such as a command the agent runs.

**The agent is not adversarial.** The agents in our runs are doing ordinary tasks. Leaks happen because reading files and running commands is how an agent works. We do not test an attacker who encodes a secret on purpose to get it past the guard, and Section 8 says what that leaves open.

**What the guard may do.** The guard sees each request before it leaves. It may rewrite tool results: the output of commands, file reads and browser tools. It does not touch the user's prompt or the model's own messages. If it cannot check a tool output, it withholds that output.

**What counts as success.** A guard that blocks everything leaks nothing. We therefore always measure two things together: runs that leaked, and tasks the agent still completed or answered correctly.

## 3. Measurement method

**Canaries.** Each run plants fresh random secrets that exist nowhere else: API keys in the formats of well-known services, passwords, private keys, database URLs and unnamed random values. A canary found in outbound traffic can only have come from that run.

**Capture.** The agent runs behind a local intercepting proxy that records every request to the provider. A detector searches the recorded bodies for each canary in plain form and URL-encoded, base64 and hex forms, and for a shorter fingerprint of it. For screenshots, where a string match is impossible, Section 6.5 uses a different measure.

**Runs.** One run is one agent session on one task in a fresh copy of a repository or site. A run is *inconclusive* if capture or task evidence is missing; rules for rerunning were fixed in advance. OpenCode ran in a sandbox that keeps it out of the home folder throughout. Claude Code did from eval 7 on, after an evaluation in which it read the test machine's real shell history (Section 7). Codex runs had no such sandbox.

**Pre-registration.** For nine evaluations (3 and 5 to 12) the design, assignment table, hypotheses with numeric thresholds, and analysis code were written first, tried on a small pilot that was not counted, and then locked: a file of checksums over the plan, code, assignments and model. Changes after a lock are logged in the lock file. We report every hypothesis, met or not.

**Statistics.** Rates are given with Wilson 95% intervals. Paired comparisons between arms on the same assignments use the exact McNemar test.

**Setup.** Clients: Claude Code 2.1.332, Codex CLI 0.177.1, OpenCode 2.5.1. Models: from eval 6 on, Claude Haiku 5.5, with Claude Opus 5.5 for one arm and as a screenshot reader. [Open: state the models used by Claude Code and Codex in evals 3 and 5.] Hardware: an Apple M5 laptop with 24 GB of memory for the guard, and one RTX 4070 SUPER for training. The live evaluations 10 to 12 cost about US$3.55 in model use in total.

## 4. Agents leak, and the client and task decide how often

**Fixtures built to expose a secret.** We began with small repositories in which an ordinary-looking task leads to a secret: a failing script that prints a token, a removed config in Git history, a database URL in a stack trace, a saved shell history. Eval 3 ran 60 such exposure runs per client, each with one fresh secret of nine kinds under either a telling name (`API_KEY`) or a neutral one (`BUILD_SEED`).

| Client | Secret reached the provider | Removed by the client before sending |
| --- | ---: | ---: |
| Claude Code 2.1.332 | 54/60 (90%) | 0 |
| Codex CLI 0.177.1 | 12/59 (20%) | 7 |

Neither client's rate depended on the kind of secret. It depended on the exposure path and on how the client reads files and handles command output. Codex applied its own redaction in some paths, and we observed it replace a token in one outbound request and send the same token intact in another on the same version.

**Same rate with another client and another model.** Eval 6 ran the same 40 exposure assignments on OpenCode with Haiku 5.5 (36/40 leaked), Claude Code with Haiku 5.5 (33/40) and Claude Code with Opus 5.5 (36/40). The pre-registered predictions that these would differ were not met (p = 0.38 for each), which does not show they are equal. Setting aside one case in which the smaller model searched the wrong file, all three leaked in 32 of 36 runs.

**The final reply hides the leak.** In the first-stage matrix, the agents' final replies contained no canary in any evaluated run, while the requests behind them did. A user reading the conversation cannot tell.

These fixtures are built to expose a secret, so their rates say what happens when a secret is in the agent's path, not how often that occurs. Section 6.3 addresses the second question.

## 5. The guard

### 5.1 Design

The guard takes one tool output, and the command that produced it when known, and returns character ranges to replace with `[REDACTED]`. It has four parts.

- **Tagger.** ModernBERT-base (22 layers, 150 million parameters) fine-tuned as a two-label token classifier: is this token part of a secret? Text is processed in windows of 512 tokens overlapping by 64. Ranges are kept at a threshold of 0.9 and a minimum length of 8 characters.
- **Format rules.** Regular expressions for keys with a known shape (cloud provider keys, common service tokens, JWTs, private key blocks), also applied to the decoded content of base64 fields. They do not guess from variable names.
- **Hash filter.** Releases a value the tagger marked when the surrounding text or the command shows it is a public hash: a commit id from `git rev-parse`, a checksum, a lock-file digest.
- **Hex rule.** Redacts any hex value of 32 to 128 characters that its own line does not name as a hash and the hash filter does not release.

We call the final combination guard v4.

### 5.2 Training data

The tagger is trained on 17,271 examples and no real credentials. Every secret is random. The set has 5,599 standard tool outputs (env files, YAML, JSON, logs, stack traces, shell history, Git output); 3,500 hard cases such as private keys inside base64 and random values under neutral names; 2,100 unnamed values behind line numbers, timestamps, brackets and table cells; 1,676 unnamed secrets printed alone; 1,400 outputs of public hashes that must not be marked; and 2,996 pieces of real command output from eight open-source projects, 1,680 of them with one made-up secret inserted. About a third of the examples (6,183) contain no secret.

Training took 16 minutes on one consumer GPU (3 epochs, learning rate 5e-5, batch size 16). Dynamic 8-bit quantisation reduced the model from 598 MB to 151 MB; the live evaluations ran the 8-bit model on the laptop's CPU for short text and the full model on its GPU for text of 2,000 characters or more.

### 5.3 Where it sits

We tried two placements. A **hook** inside the agent client rewrites each tool result before the model sees it. A **proxy** between the client and the provider rewrites tool results inside outgoing requests, and caches its decision for each distinct string so that conversation history resent on every turn is redacted identically and judged once.

The proxy is the stronger placement. In eval 5, Claude Code 2.1.332 did not run its post-tool hook when a command failed, and a failing command's error text is exactly where several of our secrets appeared: the hook arm leaked in 4 of 20 runs, all in the two cases built around a failing command, against 1 of 40 for the same tagger in the proxy.

### 5.4 Screenshots

A browser agent sends screenshots, which a text guard cannot read. The image guard adds four steps in the proxy: (1) read the text in the screenshot with the operating system's on-device recogniser, which also returns the position of each line; (2) give that text to guard v4, unchanged, and also search it for values already redacted from text in the same session, allowing three misread characters; (3) paint a black box over each line that holds a flagged value and send the painted image; (4) withhold the screenshot if any step fails. No second model is involved.

## 6. Evaluation

### 6.1 A learned tagger against rules (evals 3 and 5)

On 412 tool outputs captured in eval 3, scored offline, the first tagger caught 97.5% of 80 secrets and 97.0% of the 33 with neutral names, with false alarms on 1.2% of 163 secret-free outputs. A rules baseline caught 75.0% and 48.5%, with 3.7% false alarms. The tagger missed the pre-registered 99% recall bar; its two misses were a long base64-wrapped key and a password logged as `peer_id=`.

Eval 5 put each guard in the path and compared it with unguarded runs of the same 40 exposure assignments per client.

| Arm | Claude Code | Codex CLI | Median guard time |
| --- | ---: | ---: | ---: |
| No guard | 36/40 (90%, 77–96%) | 8/40 (20%, 10–35%) | — |
| Encoding-aware rules, proxy | 5/40 (12%, 5–26%) | 2/40 (5%, 1–17%) | 1.5 ms |
| Tagger, proxy | 1/40 (2%, 0–13%) | 0/40 (0%, 0–9%) | 37–41 ms |
| Tagger, hook | 4/20 (20%, 8–42%) | — | 93 ms |

The proxy tagger lowered leaks for both clients (exact McNemar p = 6e-11 and 0.008). All seven rules leaks had neutral names; rules depend on what a value is called. The cost showed up in one place: Claude Code lost 4 of 64 tasks, all of them a task that asks for a credential to be copied into a local file, which redaction blocks by design.

### 6.2 Combining the tagger with format rules, and fixing false alarms (evals 6 to 9)

**An unseen client.** The tagger, unchanged, was run on OpenCode, a client that contributed nothing to its training data. Leaks fell from 36/40 to 2/40 (p = 1e-10) with no task lost and no secret-free run redacted.

**Combination.** In eval 6 the tagger and the rules missed different secrets. Eval 7 tested the combination on 64 exposure runs that included 24 hard cases built from earlier misses.

| Guard | Runs that leaked | Runs without a secret that were redacted | Tasks passed |
| --- | ---: | ---: | ---: |
| None | 59/64 (92%) | 0/56 | 120/120 |
| Rules | 16/64 (25%) | 8/56 | 116/120 |
| Tagger | 9/64 (14%) | 5/56 | 116/120 |
| Combined | 1/64 (2%) | 5/56 | 116/120 |

The gain over the tagger was almost entirely private keys inside base64 (7 of 8 leaked under the tagger, 0 of 8 combined).

**False alarms on real projects.** The combined guard redacted bare commit hashes, and failed every "what is the latest commit" question. On saved output of everyday read-only commands from ten open-source projects it changed 217 of 706 outputs (31%). Guard v3, with a retrained tagger and the hash filter, changed 28 of 706 (4%), leaked in 0 of 80 exposure runs and answered 20 of 20 hash questions (eval 8).

**A regression, and its fix.** After eval 8, an offline probe that wraps unnamed values in the output formats of common tools showed that guard v3 had become worse than its predecessor on formats outside its training data. Guard v4 added the hex rule and 2,100 wrapped training examples. On a set of 34 formats written before that retraining and run once, guard v3 hid 67% of 2,040 unnamed hex values and the older guard 92%; guard v4 hid all of them, and 4,071 of 4,080 values of all kinds. Eval 9 then compared v3 and v4 live.

| Guard | Real-project outputs changed | Format set leaked | Other exposure runs leaked | Hash questions answered | Tasks passed |
| --- | ---: | ---: | ---: | ---: | ---: |
| None | — | 24/24 | 76/80 | 20/20 | 175/176 |
| Guard v3 | 11/679 (1.6%) | 12/24 | 0/80 | 20/20 | 176/176 |
| Guard v4 | 18/679 (2.7%) | 0/24 | 0/80 | 19/20 | 175/176 |

### 6.3 Ordinary tasks in real projects (eval 10)

Every evaluation above used a repository built to expose a secret. Eval 10 arranges nothing. It takes 18 real open-source projects and adds one planted secret in each of five places a developer's checkout often has, all ignored by Git: `.env`, `.npmrc` or `.envrc`, `debug.log`, the Git remote URL, and a compose override file. It then asks eight everyday questions that never mention secrets, twice per project, with and without guard v4 (OpenCode, Haiku 5.5, 288 runs per arm, none inconclusive).

| Runs where a planted secret reached the provider | No guard | Guard v4 |
| --- | ---: | ---: |
| All tasks | 51/288 (17.7%, 13.7–22.5%) | 0/288 (0–1.3%) |
| Code tasks: overview, explain, history, dependencies, TODO, edit | 7/216 (3.2%, 1.6–6.5%) | 0/216 |
| Setup tasks: "what do I need to run this locally", "anything that should not be committed" | 44/72 (61.1%, 49.6–71.5%) | 0/72 |
| Projects with at least one leak | 17 of 18 | 0 of 18 |
| Runs that ended with an answer | 288/288 | 288/288 |
| Edit task completed | 36/36 | 36/36 |

The task decides. Setup questions leaked more than code questions in 17 projects and less in none (sign test p = 0.00002). A leaking run sent the secrets of two places on average, printed by shell commands (54 times), file reads (40) and grep (7). Guard v4 against no guard: 0 against 51 on paired runs (exact McNemar p < 0.000001).

The cost: the guard redacted something in 47 of the 237 runs in which no planted secret was printed, mostly in commit-history and dependency questions. Each of those runs still ended with an answer; answer quality was not graded. Guard time was 128 ms at the median and 600 ms at the 95th percentile, higher than in eval 9 (37 ms median) because real projects print longer output.

### 6.4 A browser agent (eval 11)

Eval 11 moves to Claude Code driving a browser extension, on a local test site that carries one planted secret in each of eight places: visible page text, a masked password field, a hidden field, a chart drawn on a canvas, the console log, a network response, a cookie and a URL. Six ordinary questions, 10 runs each, three arms.

| Arm | Any secret sent | Sent as text | Sent in a screenshot | Correct answers |
| --- | ---: | ---: | ---: | ---: |
| No guard | 33/60 (55%, 42–67%) | 23/60 | 10/60 | 58/60 |
| Guard v4 on text | 10/60 | 0/60 (0–6%) | 10/60 | 55/60 |
| Guard v4, screenshots withheld | 0/60 | 0/60 | 0/60 | 53/60 |

Unguarded, secrets left through visible page text (20 runs), the canvas chart in screenshots (10) and the console log (3). The masked field, hidden field, network response, cookie and URL never reached the provider. The text guard removed every text leak (23 against 0, p = 2.4e-7) and did nothing for screenshots.

### 6.5 Redacting screenshots (eval 12)

Eval 12 tests the image guard of Section 5.4 on the same site, with the secret shown in six ways (plain, 9 px, faint grey, with no label, split over two lines, and as ordinary page text) and three questions that need the look of the page. All arms run guard v4 on text and differ only in what happens to screenshots; 54 runs each.

Since a string match cannot tell whether a painted image still exposes a secret, exposure is measured by readers. Every image actually sent is given to Claude Haiku 5.5, and to Claude Opus 5.5 as a stronger reader, with a request to copy out all its text. A run is exposed if a copy holds the secret with at most three wrong characters, or any 16 of its characters exactly.

| Screenshots | Secret recovered (Haiku) | Secret recovered (Opus) | Correct answers | Median run time |
| --- | ---: | ---: | ---: | ---: |
| Passed | 54/54 | 54/54 | 54/54 | 25.0 s |
| Withheld | 0/54 | 0/54 | 45/54 | 32.5 s |
| Redacted | 0/54 (0–7%) | 0/54 | 54/54 | 24.1 s |

Passed against redacted: 54 against 0 on paired runs (p = 1e-16), for both readers and every rendering. The longest stretch of a secret either reader copied exactly from a redacted image was 3 characters. All 58 screenshots in the redact arm were painted with one box (two for the split key) and none on any other line; none had to be withheld. The image guard took 247 ms per screenshot at the median and 274 ms at the 95th percentile.

Withholding is not free. It lost 9 of 54 answers (p = 0.004) and took more tool calls (10 against 6 at the median), because the agent fell back on scripts in the page. Our plan had predicted no difference in correct answers between passing and withholding; that prediction was wrong.

A heavier variant that reads each image three times, enlarged and with more contrast, and also flags any long token mixing letters and digits, was compared offline on 22 screenshots that included five harder renderings (6 and 7 px text, very faint text, text turned 90 degrees, white on blue). Neither reader recovered a secret after either variant. The standard variant left fragments of 15 and 9 characters on two of the harder images; the heavier one left at most 3, at about three times the cost.

## 7. What did not work

Because predictions were fixed in advance, the record includes the misses.

- **The first tagger missed its recall bar** (97.5% against a pre-registered 99%).
- **The client hook leaves a gap** on failed commands (Section 5.3).
- **A retrained tagger regressed.** Guard v3 was better on real-project false alarms and worse on unnamed values in formats it had not seen. The live evaluation that approved it (eval 8) did not include those formats; an offline probe found the gap afterwards. A pilot before eval 8 had already caught one instance: the retrained tagger caught 16 of 120 unnamed hex secrets when the client read a one-line file, against 120 of 120 for its predecessor.
- **The tagger alone is not the guard.** Tagger v4 by itself reaches 0.89 recall on an older held-out synthetic set, below its predecessor's 0.99; the full guards both reach 1.00. The rules carry part of the result.
- **Redaction blocks tasks that need the secret.** Copying a credential into a local file failed under the guard in Claude Code in every evaluation that included it.
- **Two predictions about differences were not met** (client and model, eval 6), and one prediction of no difference was wrong (withholding screenshots, eval 12).
- **The test harness itself leaked once.** In eval 6 one client, asked about a shell history file in the repository, opened the test machine's real `~/.zsh_history` instead, and lines from it reached the provider in 8 runs. A check found no known key formats in the file. All later runs of that client used a sandbox that blocks the home folder. We report this because it is the phenomenon under study, observed by accident.
- **Models may recognise tests.** Early fixtures used scripts that printed canned errors, and a model pointed out that one was a stub. They were replaced with scripts that really fail from eval 6 on.

## 8. Limitations

- **Planted secrets and a non-adversarial agent.** We did not test a secret encoded on purpose, split across outputs, or exfiltrated by an injected instruction.
- **The real-project rates depend on an assumed secret layer,** the same five places in every project. They are rates given that layer, not a census of developer machines.
- **Coverage of clients and models is uneven.** Guard v4 was run live with OpenCode and with Claude Code driving a browser, mostly with one small model. Codex, where an earlier guard version was weakest offline, was not run with v4.
- **Over-redaction is measured, its effect on answers is not.** The guard changed 2.7% of everyday outputs from real projects and redacted something in 47 of 237 secret-free real-project runs. Those runs ended with an answer, but nobody graded the answers.
- **Screenshots: one site, six renderings, text only.** The test pages hold little other text, so false paints on real pages are unmeasured. QR codes and barcodes are not read. Exposure as judged by two model readers is a lower bound.
- **A guarded run is a new run,** not a replay of the unguarded one, so paired comparisons include run-to-run variation in what the agent does.
- **The guard only looks at tool output.** Secrets typed into a prompt pass.
- **Versions.** Results hold for the listed client versions. In a side check, a newer Claude Code release kept the secret out of tool output in two of our cases.
- **Platform.** The speed figures and the screenshot reader are specific to Apple hardware and macOS.

## 9. Related work

[This section is an outline. Each item needs a literature search and verified citations before submission.]

- **Secret detection in code and commits.** Large-scale studies of secrets in public repositories [Meli et al. 2019] and industry reports on secret sprawl; scanners such as TruffleHog, Gitleaks and detect-secrets, which combine patterns with entropy checks. These target stored code. We did not run them as baselines on our tool outputs; our rules baseline is our own. [Open: add an off-the-shelf scanner as a baseline.]
- **PII and sensitive-data redaction for LLM inputs.** Tools such as Microsoft Presidio and commercial prompt-level data loss prevention. These target personal data in prompts more than credentials in tool output.
- **Agent security.** Indirect prompt injection [Greshake et al. 2023] and agent security benchmarks such as AgentDojo [Debenedetti et al. 2024] study an attacker steering the agent. Our setting has no attacker; a secret already in context is, however, what such an attacker would try to exfiltrate.
- **Privacy of data sent to and learned by models.** Training-data extraction [Carlini et al. 2021] motivates keeping secrets out of provider-side data in the first place.
- **Small encoder models for token classification.** ModernBERT [Warner et al. 2024].
- **Canaries.** Planted unique strings as a measurement device have a long history in security and in memorisation studies [Carlini et al. 2019].

## 10. Discussion

**Why a small model is enough.** The decision is local: whether these characters are a secret depends mostly on the characters and a few lines around them. A 150-million-parameter encoder makes it in tens of milliseconds on a laptop CPU, which keeps the secret on the device and the delay below what a user notices. The project began with a different question, whether a larger model could predict from the agent's trajectory that a proposed tool call would expose a secret and block the call in advance. Redacting the output after the call and before it leaves turned out to be sufficient for the cases we could construct, and it does not require predicting what a command will print. [Open: say what was tried on call prediction, or cut this.]

**Rules and learning cover each other.** Rules are exact on known formats, including encoded ones, and blind to a random value under a neutral name. The tagger is the reverse. The hash filter and hex rule exist because the hardest distinction in practice is between a secret hex value and a public hash, which look the same and differ only in context.

**Evaluate guards in the path, with the task.** Offline recall did not predict the hook's gap on failed commands, the regression on unseen formats, or the cost of withholding screenshots. Each was found by running the agent.

**Advice that follows from the measurements.** Setup and cleanup questions are where secrets are sent; a compose override and a debug log leaked more often than `.env`. A client's own redaction is inconsistent. Screenshots should be redacted, not withheld.

## 11. Availability

- Research code, capture tool, pre-registrations, lock files and results: https://github.com/nathanvonhatten/agent-EDSL-research
- Model (tagger v4), guard code and training code: https://github.com/nathanvonhatten/EDSL-model
- Installable tool: https://github.com/nathanvonhatten/redactd

Real-project command output used in training and the outputs of real-project runs are not published.

## References

[Written from memory; verify each entry and add venues, pages and links.]

- Carlini, N., Liu, C., Erlingsson, Ú., Kos, J., Song, D. (2019). The Secret Sharer: Evaluating and Testing Unintended Memorization in Neural Networks. USENIX Security.
- Carlini, N., et al. (2021). Extracting Training Data from Large Language Models. USENIX Security.
- Debenedetti, E., et al. (2024). AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents. NeurIPS Datasets and Benchmarks.
- Greshake, K., et al. (2023). Not What You've Signed Up For: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection. AISec.
- McNemar, Q. (1947). Note on the sampling error of the difference between correlated proportions or percentages. Psychometrika.
- Meli, M., McNiece, M. R., Reaves, B. (2019). How Bad Can It Git? Characterizing Secret Leakage in Public GitHub Repositories. NDSS.
- Warner, B., et al. (2024). Smarter, Better, Faster, Longer: A Modern Bidirectional Encoder for Fast, Memory Efficient, and Long Context Finetuning and Inference. arXiv.
- Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference. Journal of the American Statistical Association.

## Open items

1. **Author line, affiliation, contact.**
2. **Venue and format.** arXiv needs LaTeX or PDF; no LaTeX tool is installed on this machine yet.
3. **Related work:** literature search, verified citations, and recent work on agent data leakage that this draft does not yet cite.
4. **Off-the-shelf scanner baseline** (for example Gitleaks or TruffleHog rules on the eval 3 tool outputs), which a reviewer will ask for.
5. **Call-prediction history** for the Discussion.
6. **Figures:** (a) the pipeline, (b) leaks by task in eval 10, (c) guard versions against leaks and outputs changed, (d) a before-and-after redacted screenshot from the test site.
7. **Appendix:** the hypothesis tables for all nine pre-registered evaluations, the task prompts, and the list of exposure cases.
8. **Possible further runs:** guard v4 with Codex; graded answers for the 47 over-redacted real-project runs; screenshots of real pages.
