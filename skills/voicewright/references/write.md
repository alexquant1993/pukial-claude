# Job: write new lines or copy

## 0. Frame the job (in your first reply)

- **What, where, how many:** the moments or surfaces, the languages, the groups (cells) and how
  many lines each needs. If the product has a `voice/` folder, the briefs say most of this.
- **Depth**, announced with the reason (SKILL.md). Personality lines for a product whose
  `taste/calibration.jsonl` has no verdicts of the owner's are deep, whatever the count.
- **The judge engine** (`python3 -I scripts/judge.py engine`), with the fallback warning if it
  is a Claude model.
- **Calls you make for the owner** when he is away (a count, a ruling, which existing lines enter
  as candidates): list each as *Chose / Why / Reversible*; they go on the review page.

Create the run folder `voice/runs/<yyyy-mm-dd>-write-<slug>/` with `work/` inside (never
committed: `voice/.gitignore` says so), and keep a `report.md` log there as you go (a relay must be
able to resume from it).

No `voice/` folder yet: run the setup job first (`setup.md`), small: only the briefs this job
needs, the market cards for its languages, and a taste file seeded from the owner layer.

## 1. Render the briefs into each target language

For every language other than the brief's master language, render each brief **meaning only**:
the moment, the feeling, the purpose, the rules. No example lines, no English line to adapt. Check
your rendering against the master for meaning. Store it in `work/brief.<lang>.md`.

## 2. Harvest (harvest.md)

Quick: reuse the market card's starter bank plus one Sonnet harvester per language. Deep: one
Sonnet harvester per moment family per language. Give each harvester its own output file
(`work/harvest.<lang>.<family>.jsonl`) and its own scratch folder: in testing, harvesters sharing a
scratchpad overwrote each other. Merge with
`python3 -I scripts/merge_bank.py work/harvest.<lang>.*.jsonl -o work/bank.<lang>.jsonl` (it joins
the evidence and recomputes sure or check; `--drop` removes phrases that break a rule already on
file, and says which). On a new product, harvest before you write the market card's starter bank:
the bank is where it comes from. Then pull
exemplars: for each cell, 5 real sentences close to its speech act
(`scripts/exemplars.py --batch`), second person first. Real messages beat film dialogue: ask
harvesters for tweet and forum quotes, and `writer_pack.py` shows those first.

**Deep: the owner approves the bank before anyone writes.** It is the highest-leverage half hour
of a deep run (the first product's 188-of-192 came after it; the run that skipped it got 1 of 12):

```
python3 -I scripts/build_proposals.py voice/runs/<run> --job bank --meta work/meta.bank.json   # proposals.bank.json
python3 -I scripts/review_page.py voice/runs/<run> --proposals proposals.bank.json           # page/bank.html
```

When the setup's rulings are still provisional, put them on the same page (`rulings` in the
meta file): one pass for the owner. Publish, wait, then `fold_answers.py` (it finds the bank file
by the ids and saves `answers.bank.txt`). His crossed phrases go on the product's ban list; rerun
`merge_bank.py --drop` or remove them from `work/bank.<lang>.jsonl`. His notes on phrases he kept
("prefer sin prisa") go into the market card.

## 3. Write (Fable writers, in parallel)

Split the cells across writers (about 3-5 cells each) so each writer gets its own slice of the
bank and no writer sees another's lines. Build each writer's document with
`scripts/writer_pack.py` (it drops rejected lines and fence lists, and orders real messages
before film lines):

```
python3 -I scripts/writer_pack.py --voice voice/ --lang es --run voice/runs/<run> --cells m7-gentle,m7-honest \
    --fits praise --slice 1/2 --exemplars work/exemplars.jsonl -o work/writer.es.1.md
```

`--fits` keeps the phrases for that writer's moments and `--slice k/n` splits them between the
writers of the same moments, so no two writers build on the same phrases.

Each writer gets, **all in the target language where they have one**:

- the rendered brief for its cells, the personality core (attitude, not sentence shapes), the
  market card, the product's `taste.md` principles and "what approved lines share", the owner
  layer's principles;
- the bank slice and 5 exemplars per cell;
- `references/shapes.md` as a "do not default to" list;
- **not**: an English line to adapt, any rejected line in full, another cell's lines.

Ask for, per cell, about **4× the needed count** at quick depth (never fewer than 8, so a cell that
needs one line still has a contest) and **10×** at deep, as JSONL rows:

```
{"id":"es-m7g-001","lang":"es","cell":"m7-gentle","text":"...","bank_expr":"se nota","note":"why it fits, one line"}
```

Writer instructions that mattered in the first run:

- **Write wide and take risks.** Temperature cannot be raised, so range must be asked for: very
  different lines, different bank phrases, different speech acts (a question, an invitation, a
  plain remark, a reaction).
- **Every line names the bank phrase it builds on.** No phrase, no line.
- **No two lines in a cell on the same bank phrase or the same first two words.**
- One idea per line; warm and clear beats clever; talk to the person about now.
- **Every part of the line must be something people say, not only the bank phrase.** Read the
  rest aloud: the closing question, the second sentence. That glue is where the first test failed.
- **Name the thing.** No "lo hacemos", "do it", "one tiny thing with me" with nothing it refers
  to: on a lock screen it reads as innuendo. If the brief forbids naming the thing, use the
  stand-in the brief gives (a placeholder like `{habit}`, or the title line).
- The hard rules beat everything; the cap on characters is in the brief or `max_chars`.

Existing lines (incumbents) the owner has not rejected enter the contest as candidates with
`"source":"incumbent"`; lines he rejected never come back.

## 4. Gates

```
python3 -I scripts/gates.py --voice voice/ work/drafts.<lang>.jsonl -o work/gated.<lang>.jsonl --attest \
    --bank work/bank.<lang>.jsonl
```

Cuts: form (length over the brief's `Max chars` or `max_chars`, digits or money signs when
`digits: cut`, straight quotes if the product cuts them, missing `¿` or `¡` in Spanish), the
market card's fence lists, both ban lists, the project's validator. Flags (kept, shown): shape
codes including S13 (a vague "it": double meaning) and S14 (a phrase the writer repeated across the
group), `missing_fact:` (the brief's `Must say:` facts, checked in every language, so the Spanish
and English hours say the same hours), `no_source:` and `demo_source:` (the bank phrase has no real
evidence), `rare:` word pairs absent from both corpora. A group where S13 or S14 fires on many
lines needs rewriting, not judging. Read the summary:
if one cut reason dominates a writer's output, the brief was unclear: fix the brief and rewrite
that slice rather than letting the judge sort it out.

## 5. Judge

**Quick:** one pass, keep or cut with a short reason, per cell, then a rank among the kept:

```
python3 -I scripts/judge.py single --voice voice/ --lang es --in work/gated.es.jsonl --out work/judged.es.jsonl
```

**Deep:** calibration gate first, then the pairwise tournament (judge.md):

```
python3 -I scripts/judge.py calibrate --voice voice/ --lang es --run work/
python3 -I scripts/judge.py pairs --voice voice/ --lang es --in work/gated.es.jsonl --phase 1   # then --phase 2
python3 -I scripts/judge.py rank  --voice voice/ --lang es --in work/gated.es.jsonl
```

Then, deep only:

- **Notes from the keep-or-cut pass** on the leaders (the top `shown + 2` per cell): run
  `judge.py single` on just those rows, into `work/judged.<lang>.jsonl`. It gives each its weakest
  part and a keep or cut. `build_proposals.py` keeps the tournament's order and shows the rest as
  notes: the owner approved every line this pass wanted to cut in testing.
- **The reach check** on the same leaders: Sonnet persona agents, one per big market, answer only
  "is any word or phrase here regional, unclear or odd in your country?", as
  `work/reach.<lang>.<country>.jsonl` rows `{id, country, verdict: ok|watch|miss, words, why}`. A
  "miss" in a big market moves the line to the bottom of its group; a "watch" is a note on the page.

## 6. Proposals and the review page

Show about **2× the needed count** per cell and **never fewer than 4** when there are 4, ranked,
each with its bank phrase and where it was heard, flags, the judge's weakest part, `loud` if it uses
`¡…!`, interjections or emoji (so the owner can veto loud lines as a group), and `incumbent` or
`new`. `build_proposals.py` does all of that by id (a note can never land on the wrong line):

```
python3 -I scripts/build_proposals.py voice/runs/<run> --job write --meta work/meta.json
python3 -I scripts/review_page.py voice/runs/<run>
```

`work/meta.json` carries the title, the depth, the calls you made, the method lines and group
labels (the script's docstring has the format).

Publish it (claude-artifacts when available) or give the local path. Then stop and wait for his
answers; fold them back (review.md).

## Counts in the first run (for scale)

18 cells per language (4 milestones × 3 personalities, two resist screens × 3), 2-6 lines needed
per cell. 931 candidates written in total, about 60% survived the gates, about 3,800 pairwise
judgments across both languages (each pair judged in both orders), 192 lines shown, about 35
minutes of the owner's time for both languages.
