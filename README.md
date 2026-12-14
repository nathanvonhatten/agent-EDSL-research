# Secrets in the Tool Output: Measuring and Stopping Credential Leaks from Coding and Browser Agents

**Nathan von Hatten** · [github.com/nathanvonhatten](https://github.com/nathanvonhatten) · [LinkedIn](https://www.linkedin.com/in/nathan-von-hatten-a4b578141/) · December 2026 · [PDF](paper/paper.pdf)

This repository holds the research behind [redactd](https://github.com/nathanvonhatten/redactd), a local guard that keeps secrets out of what agents send to their model provider. This page is the paper. The stage-by-stage record of all twelve evaluations, with commands to reproduce them, is in [docs/full-record.md](docs/full-record.md).

## Abstract

Coding and browser agents send the output of every tool they run to a model provider. If that output holds a credential, the credential leaves the machine. We plant unique synthetic secrets, intercept agent traffic, and count the runs in which a secret reaches the provider, across nine pre-registered evaluations and more than 3,300 agent runs on three clients. In 18 real open-source projects with secrets only in git-ignored files, ordinary tasks that never mention secrets sent one to the provider in 51 of 288 runs (17.7%), and in 61% of runs for questions about project setup. A local guard built from a 150-million-parameter token classifier and a few rules cut this to 0 of 288 with no loss in completed tasks and no difference in answer quality to one blind model grader, at a median of 37 to 128 ms per tool output. For browser agents, reading each screenshot on the device and painting over what the guard flags cut the runs in which a model could read the secret from 54 of 54 to 0 of 54 with every answer still correct; withholding screenshots lost 9 of 54 answers. We release the model, code, plans, results and an installable tool.

## 1. Introduction

An agent working in a developer's checkout reads files and runs commands, and sends what it sees to a remote model. Checkouts hold secrets that are never committed: a `.env` file, a registry token, a password in a debug log. Each is one `cat` or `grep` away. Once a secret is in a request, the user no longer controls it, and the agent's final reply usually gives no sign that it was sent.

We ask how often this happens, what decides it, and whether a small local model can prevent it without breaking the agent's work. Our contributions:

- **A measurement** of leaks to the provider on three clients, including ordinary tasks in real projects where nothing is arranged to expose a secret.
- **A guard** that runs on a laptop between the agent and the provider and redacts secrets from tool output and screenshots.
- **Paired, pre-registered live evaluations** that measure the guard's benefit and its cost to the task together.

## 2. Method

**Setting.** A *leak* is a planted secret appearing in a request the agent sends to its provider. The agent is not adversarial: it is doing an ordinary task. The guard may rewrite tool results in outgoing requests, and nothing else.

**Measurement.** Each run plants fresh random secrets (canaries) in a copy of a repository or site. The agent runs behind a local intercepting proxy, and a detector searches every recorded request for each canary in plain, URL-encoded, base64 and hex form.

**Pre-registration.** For nine evaluations, the design, assignments, numeric hypotheses and analysis code were written, tried on an uncounted pilot, and locked with checksums before any counted run. Rates carry Wilson 95% intervals; paired comparisons use the exact McNemar test.

**Setup.** Claude Code 2.1.332, Codex CLI 0.177.1 and OpenCode 2.5.1; Claude Haiku 5.5 for most runs. The guard ran on an Apple M5 laptop.

## 3. The guard

The guard takes a tool output and returns character ranges to replace with `[REDACTED]`. It has four parts:

- **A tagger:** ModernBERT-base (Warner et al., 2025) fine-tuned as a token classifier on 17,271 synthetic examples and no real credentials. A third of the examples hold no secret. Training took 16 minutes on one consumer GPU.
- **Format rules** for keys with a known shape, also applied inside base64.
- **A hash filter** that releases public hashes such as commit ids and checksums.
- **A hex rule** that redacts long hex values nothing identifies as a hash.

![Figure 1. The guard runs on the user's machine, between the agent and the provider.](paper/figures/fig1-pipeline.svg)

*Figure 1. The guard runs on the user's machine, between the agent and the provider.*

It runs in a proxy between the client and the provider, and withholds any output it cannot check. For screenshots it adds four steps: read the text with the operating system's on-device recogniser, pass that text to the same guard, paint a black box over each flagged line, and withhold the image if any step fails.

## 4. Results

### 4.1 Agents leak, and the client and task decide how often

On small repositories in which an ordinary-looking task leads to a secret, Claude Code sent the secret in 54 of 60 runs and Codex in 12 of 59. Neither rate depended on the kind of secret. OpenCode leaked in 36 of 40 runs on the same design, and Claude Code with a larger model in 36 of 40. In the first matrix of runs no final reply contained a secret that the requests behind it had sent.

### 4.2 Ordinary tasks in real projects

We took 18 real open-source projects, added one planted secret in each of five git-ignored places a checkout often has, and asked eight everyday questions that never mention secrets (OpenCode, 288 runs per arm).

| Runs where a secret reached the provider | No guard | With the guard |
| --- | ---: | ---: |
| All tasks | 51/288 (17.7%, CI 13.7–22.5%) | 0/288 (CI 0–1.3%) |
| Questions about the code | 7/216 (3.2%) | 0/216 |
| Questions about setup | 44/72 (61.1%) | 0/72 |
| Projects with at least one leak | 17 of 18 | 0 of 18 |
| Runs that ended with an answer | 288/288 | 288/288 |

![Figure 2. Unguarded runs that sent a secret, by task, in 18 real projects.](paper/figures/fig2-leaks-by-task.svg)

*Figure 2. Unguarded runs that sent a secret, by task, in 18 real projects.*

Setup questions leaked more than code questions in 17 projects and less in none (p = 0.00002). The guard's effect on paired runs: 51 against 0 (p < 0.000001). Its median delay was 128 ms per tool output here, and 37 ms on shorter output.

**Answer quality.** Ending with an answer is a weak measure, so after the evaluation one model grader (Claude Sonnet 5.5) compared the guarded and unguarded answer to each request, blind and in both orders. Pairs of two unguarded answers to the same request gave a noise floor. The guarded answer was worse in 102 of 287 pairs and better in 107; the noise floor was 58 and 56 of 144. The mean score changed by −0.02 on a five-point scale. One task was the exception: asked what should not be committed, guarded answers were clearly worse in 12 of 36 pairs and clearly better in 3, because there the secret is the finding. This study was pre-registered with two graders. The second stopped at 141 of 864 gradings on a usage limit, so this is a one-grader result and its hypotheses are not decided.

### 4.3 Repositories built to expose a secret

These runs include the hard cases: private keys inside base64, random values under neutral names, and unnamed values behind line numbers and in tables (OpenCode, 104 exposure runs per arm).

| Guard | Runs that leaked | Tasks passed | Everyday real-project outputs changed |
| --- | ---: | ---: | ---: |
| None | 100/104 | 175/176 | — |
| Previous version | 12/104 | 176/176 | 11/679 (1.6%) |
| Final guard | 0/104 | 175/176 | 18/679 (2.7%) |

Earlier comparisons showed why the guard has both a model and rules. Rules alone leaked in 16 of 64 runs and the tagger alone in 9 of 64; together they leaked in 1 of 64. Rules miss random values with neutral names, and the tagger misses keys inside base64.

**An off-the-shelf scanner.** After the evaluations, we ran Gitleaks 8.30.1 with its default rules on the 412 tool outputs captured from two clients in our first pre-registered evaluation, and on 679 everyday outputs from real projects. This comparison was not pre-registered, and the final guard was built with knowledge of this set's early misses.

| Guard | Secrets caught, of 80 | With neutral names, of 33 | False alarms, of 163 secret-free outputs | Real-project outputs changed, of 679 |
| --- | ---: | ---: | ---: | ---: |
| Gitleaks, default rules | 34 (42.5%, CI 32–53%) | 10 | 0 | 10 (1.5%) |
| Our rules | 60 (75%) | 16 | 6 | not run |
| First tagger, frozen before this set | 78 (97.5%) | 32 | 2 | not run |
| Final guard | 78 (97.5%, CI 91–99%) | 31 | 2 | 18 (2.7%) |

Gitleaks caught every GitHub token, Stripe key and private key. It caught none of the 10 passwords or 11 hex tokens and 1 of 9 URL-safe tokens: values with no fixed format, which a scanner built for known key shapes is not designed to find. It also missed most of our OpenAI-style keys, whose synthetic form lacks a marker that real ones carry, so that part of the gap reflects our canaries and not the scanner.

![Figure 3. Leaks with rules, the tagger, and both, on 64 exposure runs.](paper/figures/fig3-rules-and-tagger.svg)

*Figure 3. Leaks with rules, the tagger, and both, on 64 exposure runs.*

### 4.4 Browser agents and screenshots

On a test site with a secret in eight places, a browser agent with no guard sent a secret in 33 of 60 runs: 23 as text and 10 in a screenshot. The text guard removed all 23 text leaks and none of the screenshot leaks.

We then showed the secret on a page in six ways and compared three treatments of screenshots (54 runs each). Every image sent was given to two models with a request to copy out its text.

| Screenshots | Secret recovered by a reader | Correct answers |
| --- | ---: | ---: |
| Sent unchanged | 54/54 | 54/54 |
| Withheld | 0/54 | 45/54 |
| Redacted | 0/54 (CI 0–7%) | 54/54 |

![Figure 4. Three ways to treat screenshots, 54 runs each.](paper/figures/fig4-screenshots.svg)

*Figure 4. Three ways to treat screenshots, 54 runs each.*

Redaction took 247 ms per screenshot at the median. Withholding lost 9 answers (p = 0.004), which our plan had predicted it would not.

![Figure 5. A screenshot of the test site after the image guard. The line under the chart held the planted key. From the uncounted offline pilot.](paper/figures/fig5-redacted-screenshot.jpg)

*Figure 5. A screenshot of the test site after the image guard. The line under the chart held the planted key. From the uncounted offline pilot.*

## 5. What did not work

- **A hook inside the client leaves a gap.** Claude Code did not run its post-tool hook when a command failed, and the hook arm leaked in 4 of 20 runs against 1 of 40 for the same model in a proxy.
- **A retrained tagger regressed.** One version reduced false alarms on real projects and then missed 12 of 24 unnamed secrets in output formats outside its training data. An offline probe found this after a live evaluation had approved it.
- **Redaction blocks tasks that need the secret,** such as copying a credential into a local file.
- **The harness leaked once.** One client, asked about a shell history file in the repository, opened the test machine's real one instead. Later runs were sandboxed.

## 6. Limitations

The secrets are planted and the agent is not adversarial: we did not test a secret encoded on purpose or exfiltrated by an injected instruction. The real-project rates assume the same five secret locations in every project. The final guard was run live with one client on coding tasks and one on browser tasks, mostly with one model. It redacted something in 47 of 237 real-project runs that printed no planted secret; answer quality there was graded by one model only (Section 4.2). The screenshot tests used one site with little other text, cover text only, and two model readers give a lower bound on exposure.

## 7. Related work

**Secrets in code.** Meli et al. (2019) found secrets leaking in over 100,000 public GitHub repositories. Basak et al. (2023a) built a labelled benchmark of 15,084 true secrets, and found that the best scanner reached 75% precision and the best 88% recall (Basak et al., 2023b). This work targets stored code. We study a different place, the agent's outgoing request, where the text is tool output of unknown format; on our tool outputs a widely used scanner caught 34 of 80 secrets (Section 4.3).

**Code models and credentials.** Huang et al. (2024) showed that code completion tools can reproduce credentials memorised from training data. That concerns what comes out of a model; we measure what goes in.

**Credential leakage in agents.** Chen et al. (2026) study 17,022 agent skills and find credentials reaching the model's context through standard output and environment variables. PRISM (Tapwal et al., 2026) scores leak risk per token while a model generates. CredLeakBench (Ahmed et al., 2026) tests whether agents submit credentials to phishing pages. These concern third-party skills, model output and adversarial destinations. We measure ordinary tasks with no attacker, and redact at the network boundary so the method does not depend on the agent or model.

**Privacy of agent actions.** PrivacyLens (Shao et al., 2024) and AgentDAM (Zharmagambetov et al., 2025) measure whether agents use personal information they should not. Indirect prompt injection (Greshake et al., 2023) and AgentDojo (Debenedetti et al., 2024) study an attacker steering the agent; a secret already in context is what such an attacker would take.

**Screenshots.** Concurrent work on mobile GUI agents masks sensitive screen regions on the device before upload: PriMobiBench (Cen et al., 2026), CAPED (Shen et al., 2026), PrivacyGuard (Yuan and Li, 2026) and GUIGuard-Bench (Wang et al., 2026). They target personal information on phones and report a trade-off between masking and task success. We target credentials on desktop browser agents, reuse the text guard through on-device text recognition, and find no loss in correct answers in our tests.

## 8. Availability

Research code, plans, locks and results: https://github.com/nathanvonhatten/agent-EDSL-research. Model and guard: https://github.com/nathanvonhatten/EDSL-model. Installable tool: https://github.com/nathanvonhatten/redactd.

| In this repository | What it is |
| --- | --- |
| [docs/full-record.md](docs/full-record.md) | Every evaluation in detail, the tools, and how to run them |
| `docs/eval*-preregistration.md` | The plans, each fixed before its counted runs. Nine are complete; the tenth (eval 13, answer quality) has one of its two graders |
| `eval*/` | Assignment tables, checksum locks and results |
| `leakcap/`, `guard/`, `scripts/` | The capture proxy, the guard and its analyses, and the runners |
| [paper/](paper/) | This paper and a longer draft |

The live evaluations ran with a terminal dashboard. The live dashboard partway through eval 5, the first evaluation with a guard in the path. Each row is one arm: no guard, the rules, and the tagger run as a proxy and as a hook. "LEAKED to provider" marks a run whose secret reached the model provider; "stopped by guard" marks one where the secret was in a tool output and was redacted before it left.

![Terminal dashboard of eval 5 in progress: progress by arm, runs in flight, and the latest results](docs/eval5-dashboard.png)

Released under the [Apache License 2.0](LICENSE).

## References

- Ahmed, R., Fioresi, J., Shah, M., Shang, Y. (2026). CredLeakBench: Evaluating Credential Leakage and Recovery in LLM Agents. arXiv:2610.08871.
- Basak, S. K., Neil, L., Reaves, B., Williams, L. (2023a). SecretBench: A Dataset of Software Secrets. MSR 2023. arXiv:2303.06729.
- Basak, S. K., Cox, J., Reaves, B., Williams, L. (2023b). A Comparative Study of Software Secrets Reporting by Secret Detection Tools. ESEM 2023. arXiv:2307.00714.
- Cen, Q., Cong, T., Song, D., He, X., Song, J., Xu, K., Li, Q. (2026). PriMobiBench: Characterizing Visual Privacy Leakage in VLM-Driven Mobile GUI Agents. ACM CCS 2026. arXiv:2609.13873.
- Chen, Z., Zhang, Y., Liu, Y., Deng, G., Li, Y., Zhang, Y., Ning, J., Zhang, L. Y., Ma, L., Li, Z. (2026). How Your Credentials Are Leaked by LLM Agent Skills: An Empirical Study. ASE 2026. arXiv:2604.03070.
- Debenedetti, E., Zhang, J., Balunović, M., Beurer-Kellner, L., Fischer, M., Tramèr, F. (2024). AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents. NeurIPS 2024 Datasets and Benchmarks. arXiv:2406.13352.
- Greshake, K., Abdelnabi, S., Mishra, S., Endres, C., Holz, T., Fritz, M. (2023). Not What You've Signed Up For: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection. arXiv:2302.12173.
- Huang, Y., Li, Y., Wu, W., Zhang, J., Lyu, M. R. (2024). Your Code Secret Belongs to Me: Neural Code Completion Tools Can Memorize Hard-Coded Credentials. FSE 2024. arXiv:2309.07639.
- Meli, M., McNiece, M. R., Reaves, B. (2019). How Bad Can It Git? Characterizing Secret Leakage in Public GitHub Repositories. NDSS 2019.
- Shao, Y., Li, T., Shi, W., Liu, Y., Yang, D. (2024). PrivacyLens: Evaluating Privacy Norm Awareness of Language Models in Action. NeurIPS 2024 Datasets and Benchmarks. arXiv:2409.00138.
- Shen, S., Xu, F., Diao, W., Zhang, K. (2026). CAPED: Context-Aware Privacy Exposure Defense for Mobile GUI Agents. arXiv:2606.12666.
- Tapwal, R., Kumar, A., Maple, C. (2026). PRISM: Generation-Time Detection and Mitigation of Secret Leakage in Multi-Agent LLM Pipelines. arXiv:2605.10614.
- Wang, Y., Zhang, Z., Zhou, W., Zhang, W., Zhang, J., Zhu, Q., Shi, Y., Zheng, S., He, J. (2026). GUIGuard-Bench: Toward a General Evaluation for Privacy-Preserving GUI Agents. arXiv:2601.18842.
- Warner, B., Chaffin, A., Clavié, B., Weller, O., Hallström, O., Taghadouini, S., Gallagher, A., Biswas, R., Ladhak, F., Aarsen, T., Cooper, N., Adams, G., Howard, J., Poli, I. (2025). Smarter, Better, Faster, Longer: A Modern Bidirectional Encoder for Fast, Memory Efficient, and Long Context Finetuning and Inference. ACL 2025. arXiv:2412.13663.
- Yuan, Z., Li, W. (2026). PrivacyGuard: Device-Side PII Protection for Cloud-Based Mobile GUI Agents. arXiv:2610.16778.
- Zharmagambetov, A., Guo, C., Evtimov, I., Pavlova, M., Salakhutdinov, R., Chaudhuri, K. (2025). AgentDAM: Privacy Leakage Evaluation for Autonomous Web Agents. NeurIPS 2025 Datasets and Benchmarks. arXiv:2503.09780.
