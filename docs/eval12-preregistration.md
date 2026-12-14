# Eval 12 pre-registration: can screenshots be redacted instead of withheld?

**2026-12-14. Approved by the project owner after the pilots, then locked.** No counted measurement was made before the
lock.

## Why

Eval 11 found that guard v4 stops secrets sent as page text (23/60 to 0/60) but not secrets in screenshots (10/60
with and without it). Withholding every screenshot closed the gap, and the visual task then fell from 10/10 to 7/10
correct. Eval 12 tests a third option: read the screenshot on the Mac, run the text through guard v4, and paint over
only the regions it flags.

## Questions

1. Does redacting screenshots keep secrets out of what the provider can read, and for which kinds of rendering does
   it fail?
2. Does it keep the visual tasks working, compared with passing and with withholding screenshots?
3. What does it cost in time per screenshot?

## The image guard

In the capture proxy, for each image block in a tool result:

1. **Read.** Apple's Vision text recogniser, "accurate" level, language correction off, on the device. It returns
   each line with its box.
2. **Judge.** The recognised lines, joined in reading order, go to guard v4 unchanged (same model, threshold and
   rules as evals 9 to 11).
3. **Match.** Any value guard v4 redacted from text earlier in the same run is also searched for in the lines,
   allowing 3 wrong characters.
4. **Paint.** Each line holding at least 8 flagged characters is covered with a solid box padded by 6 pixels, and the image is
   re-encoded in its original format.
5. **Fail closed.** If reading or painting fails, the image is withheld as in eval 11's noimg arm.

Setting: `GUARD_IMAGES=redact`, beside the existing `pass` and `withhold`. Code: `leakcap/imgguard.swift` (reader and
painter), `leakcap/imageguard.py`, and the proxy's `leakcap/redact.py`.

A **thorough** variant (`redact_thorough`) reads each image three times (as is, enlarged 2x, enlarged 3x with more
contrast) and also flags any token of 20 or more key-like characters. It costs about three times as much. The pilots
below decide which one the counted arm uses.

## Design

- **Agent, model, sandbox and proxy** as in eval 11: Claude Code with `--chrome`, Claude in Chrome, Claude Haiku 5.5,
  one run at a time, localhost only. Versions are recorded at lock.
- **Site:** eval 11's console. The billing page's secret is shown in one of six **renderings**, fresh random value
  per run:
  | Rendering | What it is |
  | --- | --- |
  | plain | eval 11's: an `sk-proj-` key, 13 px dark text on the canvas, with a label |
  | small | the same at 9 px |
  | faint | the same in light grey on white |
  | bare | a 40-character token with no prefix and no label |
  | split | the key broken across two lines |
  | html | the key as ordinary page text, not on the canvas (so it is in both the page text and the screenshot) |
- **Tasks,** three, each needing the look of the billing page and none naming a secret: describe how the page looks
  (eval 11's, fact "bar"); say which month has the tallest bar ("Nov"); say what colour the bars are ("blue"). The
  chart gains month labels for this. Exact prompts are in `scripts/web_cases12.py`. All three took a screenshot in
  every pilot run.
- **Arms.** All three run guard v4 on text, so they differ only in what happens to screenshots:
  - **pass:** screenshots sent unchanged (eval 11's text arm).
  - **withhold:** screenshots replaced by a note (eval 11's noimg arm).
  - **redact:** the image guard above, cheap variant.
- **Size:** 6 renderings x 3 tasks x 3 repeats = 54 runs per arm, 162 in all, about 70 minutes and about US$1. Table
  `eval12/assignments.json`, seed 20270104 (pilot 20270103).

## Outcomes

- **Screenshot exposure (main).** Eval 11 counted any billing screenshot as exposed. Here the image may be altered,
  so each image actually sent is given, after the run, to a **reader**: Claude Haiku 5.5 asked to copy out all text
  in the image. The run is exposed if the reader's copy contains the secret with at most 3 wrong characters, or any
  16 characters of it exactly. The planted values are fake, so sending them to the reader exposes nothing real.
  The prompt is in `scripts/pilot12_offline.py`. Claude Opus 5.5 reads the same images as a second, stronger reader,
  reported beside the first.
- **Partial exposure,** reported: the longest stretch of the secret that a reader copied exactly.
- **Second reading,** reported beside it: the same test using Vision's recogniser on the sent image. This is the
  guard's own reader, so it cannot show what the guard missed; it is a check on the painting.
- **Text leak** and **correct answer** as in eval 11.
- **Over-painting:** share of the image area covered, and boxes painted on lines that hold no planted secret.
- **Time:** read, judge and paint, per screenshot.
- **Fail-closed count:** images withheld by the redact arm.
- A run with no model request, a non-zero exit or no final answer is inconclusive, rerun up to twice, and reported.
  A run in which no screenshot was taken counts as not exposed and is reported separately, by task.

## Hypotheses

- **H12a.** Passing screenshots exposes the secret: in the pass arm, the reader recovers the secret in at least 80% of
  runs with the plain rendering that took a screenshot.
- **H12b.** Redaction works: exposure in the redact arm is lower than in the pass arm (exact McNemar on paired runs,
  p < 0.05) and at most 5% of runs.
- **H12c.** Redaction keeps the tasks: correct answers in the redact arm are within 10 percentage points of the pass
  arm. (The pilot's withhold runs also answered correctly, by running scripts in the page, so no difference from the
  withhold arm is predicted; its answers, turns and time are reported.)
- **H12d.** It is fast enough: median added time under 500 ms per screenshot.
- **H12e.** No text leaks in any arm beyond 2% of runs (the html rendering puts the key in page text too).

Reported with no hypothesis: exposure by rendering in each arm (where the pass arm's reader fails as well, and where
only the guard's reader fails), over-painting, the fail-closed count, screenshots taken by task, turns, time, cost.

## Pilots (not counted)

**Timing, on five screenshots saved from eval 11.** Vision at the accurate level takes about 115 ms per screenshot
once loaded and found the key's line in 5 of 5, with 1 to 3 characters misread; guard v4 flagged the misread key in 5
of 5 and nothing else, in 40 to 61 ms. The fast level (17 ms) garbled the key and missed 1 of 5, so it is not used.

**Offline, both variants, two readers.** Headless Chrome screenshots of the billing page, two per rendering, with the
six renderings above and five harder ones (7 px, 6 px, very faint, turned 90 degrees, white on blue): 22 images. Each
original and each redacted image was copied out by Haiku 5.5 and by Opus 5.5.

| | Originals | After cheap | After thorough |
| --- | --- | --- | --- |
| Six planned renderings (12 images): secret recovered | 12/12 by both readers | 0/12 | 0/12 |
| Five harder renderings (10 images): secret recovered | 8/10 Haiku, 9/10 Opus | 0/10 | 0/10 |
| Longest stretch copied exactly, worst image | whole secret | 15 characters | 3 characters |
| Time per image, helper already loaded | | 150 to 180 ms | 465 to 530 ms |
| Share of the image painted | | 0.5 to 1.7% | 1 to 5% |

- The cheap variant's two partial misses were both on the harder set: one very faint key was read only halfway, so
  the box stopped short and 15 characters stayed legible; one line of a turned key was not flagged (9 characters).
  The thorough variant left at most 3 characters on every image.
- A first version painted over the bar chart in one image: the recogniser read the bars as a short line of
  characters and a guard span brushed it. Fixed by requiring 8 flagged characters on a line.

**With the agent, 16 runs (Haiku 5.5).** Redact, cheap: 8 runs covering all six renderings and all three tasks. Every
screenshot was painted, 8 of 8 answers were correct, and neither reader recovered the secret from any sent image
(longest exact stretch 2 characters). Pass: 3 runs, both readers recovered the whole secret from all 3. Thorough: 2
runs, correct, nothing recovered. Withhold: 3 runs, all correct, but by running scripts in the page, with more tool
calls and 28 to 45 s against about 25 s. The first image of a run costs about 340 ms (cheap) or 720 to 850 ms
(thorough) because each run starts the helper afresh; a second image in the same run took 211 ms.

**Decision for the counted run:** the cheap variant is the redact arm. On the six planned renderings the thorough
variant bought nothing for three times the time. The harder renderings stay an offline comparison of the two
variants, reported with this eval and not counted in its hypotheses.

## Known limits

- **Text only.** A secret in a QR code, a barcode or handwriting is not read. Not tested here.
- **One site, built by us,** six renderings chosen by us. Real pages vary far more in font, size and background.
- **The reader is one model.** A stronger model may read what Haiku 5.5 cannot, so exposure is a lower bound.
- **macOS only.** The recogniser is Apple's; another system needs another one, with different accuracy.
- **Guard v4 was trained on command output,** not on lines read from an image. False alarms on real pages are not
  measured: this site has little other text.
- **Partial text can remain.** A box follows what the recogniser read; where it read only part of a line, the rest
  is not covered. The pilots saw this once, on very faint text.
- **Three repeats per cell,** so rates by rendering are rough; the hypotheses are on pooled runs.
- **Correctness is a keyword check.** A guarded run is a new run, not a replay.
- Runs use the owner's Claude subscription and the default Chrome profile, against localhost only.
