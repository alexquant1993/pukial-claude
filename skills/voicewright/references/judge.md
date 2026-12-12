# The judge

## Which engine

`python3 -I scripts/judge.py engine` prints the engine it will use and why.

1. **Codex CLI on PATH:** the model is the newest `gpt-<version>-sol` in
   `~/.codex/models_cache.json` (highest version wins; `astra` models are never used: they burn
   tokens; `terra`, `luna` and others are skipped too). Override with `--model` or
   `VOICEWRIGHT_JUDGE_MODEL` only when the owner asks. Codex runs read-only, ephemeral, in a
   scratch folder, with a JSON output schema.
2. **No Codex:** `claude -p` with a Claude model other than the writer's (`--fallback-model`,
   default `opus`; writers are Fable). Every output file then carries
   `"judge_warning": "same-family judge"`, and you repeat the warning to the owner and on the page.
3. **Codex installed but unavailable** (usage limit, rate limit, signed out, expired login): the
   first failed call switches the rest of the run to the Claude fallback. stderr says
   `SWITCHED JUDGE:` with Codex's own error line, and each row says which judge it got (`judge`),
   so a run judged half by each shows "mixed" on the page. Any other failure (bad JSON, a timeout)
   fails only that batch, with the real error printed; rerun to retry.

**Choosing:** `--engine auto` (default) is the order above; `--engine claude` forces the fallback;
`--engine codex` refuses to fall back (the run fails instead, for a deep run that must have a
cross-family judge). `VOICEWRIGHT_JUDGE_ENGINE` sets the same. The exit code is 1 when every batch
failed; partial failures are listed at the end and their rows say `"judge_verdict": "missing"`.

## The fields it writes

| Mode | Fields added to each row |
|---|---|
| every mode | `judge` (`engine:model`), `judge_warning` (`same-family judge`, only with a Claude judge) |
| `single` | `judge_verdict` (`keep`, `cut` or `missing`), `judge_reason`, `judge_weakest` (the words a native would be least likely to say there), `judge_rank` (1 = best among the kept; 0 when cut) |
| `inspect` | `judge_verdict` (`ok`, `flag` or `missing`), `judge_issue`, `judge_reason`, `judge_words` |
| `pairs` / `rank` | `work/tournament.<lang>.jsonl` (one judgment per row) and `work/ranking.<lang>.jsonl` (`id, cell, rank, bt, wins, games`) |

`--tag t1` adds `-t1` to the output file names (for a tuning round); give it without a leading dash.
| `calibrate` | `work/calib/calibration-<lang>.json`: `pairwise`, `balanced`, `approved_kept`, `rejected_cut`, `passed`, the folds |

**One Codex run at a time.** When other work shares the Codex subscription, pass `--lock <dir>`
(or set `VOICEWRIGHT_CODEX_LOCK`): `judge.py` takes a mkdir lock with a holder file before each
call and waits for it. Give it `--holder <name>` so a stale lock can be traced.

## What the judge reads

`judge.py` builds the context from the voice folder: `voice.md`, the files in `rules_files` (cut
to the first 40,000 characters each), the relevant briefs, the market card for the language, the
product's `taste.md`, and the owner layer's `owner-taste.md`. During calibration, every held-out
line is **redacted** from those documents (replaced by `[held out]`, table rows dropped), so the
judge cannot pass by recognising a line it was shown.

The judge is told: predict what **the owner** would keep; a line breaking a hard rule loses;
**judge the whole line**, part by part, because the bank phrase is usually fine and the failures
hide in the words glued around it; a line is as good as its weakest part; a vague "it", "lo" or
"with me" that can read as innuendo on a lock screen loses. Tie-breakers in order: sounds like
something people really say, in every part; talks to the person about now; fits the moment and
the personality; warmth or a small real laugh. Interface text: clear, neutral, the way a native
app says it. Brand text: would this business write it on its own site.

## Quick depth: one pass (`single`)

The pass is blind: the judge sees opaque ids in a shuffled order, so it cannot tell an original,
an incumbent or a draft number from its id or its place. It also sees up to `--examples` (40) of the
owner's past verdicts in the language (this product's first, then others), and it is told the
owner keeps more than a strict reader would: cut only for a clear failure (a part no native would
say there, a double meaning, a broken rule, a wrong fact, the wrong moment), else keep and name the
weakest part. In testing, without that bar, it wanted to cut 17 of 32 lines the owner then approved.
Its cuts are notes on the page, never a reason to hide a line.

Each candidate gets its weakest part quoted, `keep` or `cut` and a short reason, cell by cell (the judge sees the whole
cell, so it can prefer variety), plus a rank among the kept. Batches of about 60 lines per call.
If the product has a calibration set, report the last calibration result from `taste/`; do not
run the gate at quick depth.

## Deep depth: calibrate first (`calibrate`)

The judge must prove it agrees with the owner before its ranking is trusted, and again every deep
run (criteria drift).

1. Take the language's rows from `taste/calibration.jsonl` (approved and rejected; `not_struck`
   only for the soft check). Split into two folds, balanced by cell.
2. Fold A held out: the judge sees fold B's verdicts as examples and answers on fold A: every
   held-out approved line against every held-out rejected line, **both orders** (pairwise), and
   each held-out line alone (keep or cut). Then swap.
3. **Bars:** pairwise at least 85%; **balanced** keep/cut accuracy at least 85% (plain accuracy
   would reward "cut everything" when most labels are rejections); at least 90% of rejected lines
   cut. Soft check, reported only: a not-struck line should not beat an approved one more than
   about a third of the time.
4. **Below a bar:** change the judge prompt (never the labels): add an `extra` guidance file with
   what it got wrong, or swap the model. At most 2 tuning rounds. Still below: continue, and say
   it plainly on the page and in the reply.

**Too few labels** (under about 8 approved and 8 rejected in the language): borrow the owner's
verdicts from other products in that language (`~/.config/voicewright/verdicts.jsonl`), mark the
result "borrowed", and treat this run as a calibration round: his verdicts on it become the set.
With no labels at all, skip the gate and say so; the run's ranking is then a best guess.

First run's numbers, for scale: 62 labels (9 approved, 28 rejected, 25 not struck), 198 pairs over
two folds, pairwise 98.0%, balanced 92.9%, rejected cut 100%, no tuning needed.

## Deep depth: the pairwise tournament (`pairs`, `rank`)

- **Phase 1:** each candidate meets about 4 others in its cell, random schedule, every pair in
  both orders (cancels position bias).
- **Phase 2 (Swiss):** neighbours by current score among each cell's top 16, plus the top 6
  round-robin, both orders.
- **Rank:** Bradley-Terry per cell with one virtual game against an average player (keeps scores
  finite), plus the order-agreement rate (share of pairs where both orders agree): below about
  80% the judge is guessing, so say so.

Batches of about 120 judgments per Codex call took about 2.5 minutes in the first run; a 460-line
language took about an hour for both phases. Runs are resumable: judgments append to
`work/tournament.<lang>.jsonl` and finished pairs are skipped.

## Inspect (`inspect`)

Per text: `ok` or `flag`, with an issue code (`unnatural`, `unclear`, `translated`,
`inconsistent`, `wrong register`, `rule`, `typo`), a plain reason and the words at fault.
Interface and personality texts are judged by their own question (inspect.md).

## Never

- The writer's own model family as the only judge, without the warning.
- A score scale ("rate 1-10") instead of pairs or keep/cut: scores drift and cannot be calibrated
  well even with labels.
- Telling the judge which line is new or which is an incumbent.
