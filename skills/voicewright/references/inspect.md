# Job: inspect existing text before release

The owner has text already (an app's ARB or strings files, a website, a store listing, an email
sequence) and wants to know what to fix before it ships. The output is short on purpose: **only
the texts that need attention, each with 2-3 alternatives**, plus a count of what passed.

## 1. Collect and sort the texts

```
python3 -I scripts/extract_texts.py lib/l10n/app_es.arb --lang es -o work/texts.es.jsonl
```

It reads ARB, flat or nested JSON, Apple `.strings`, gettext `.po`, Android `strings.xml`, HTML
and Markdown, and writes `{id, lang, text, context}` rows (`context` holds the key, an ARB
`@key` description, or the HTML element). For a paired source language (an ARB with an English
master) pass `--source app_en.arb` so each row also carries `source_text`: useful for meaning,
never as a shape to follow.

Sort each text into a **kind**, because they are judged differently:

| Kind | The question | Typical texts |
|---|---|---|
| `interface` | **Is this how a native app or site says it?** Clear, neutral, the words the big products in that market use, natural word order, consistent terms. | Buttons, labels, settings, errors, empty states, forms, legal-ish lines |
| `personality` | **Would a friend send this?** Real phrases, talks to the person about now, fits the personality, no machine shapes. | Mascot lines, celebrations, nudges, playful empty states |
| `brand` | **Would this business write it on its own site?** Plain, concrete, specific to it, no slogan shapes. | A website's headings and paragraphs, a store listing, marketing emails |

Inspect runs at quick depth. A personality line found during inspect gets quick alternatives built
on harvested phrases, plus a one-line offer to write it properly at deep depth.

`extract_texts.py` guesses (`--kind-rules` lets you set key patterns, for example
`mascot|voice|celebrate=personality`); fix the guess by reading the keys.

**Look at each text's history before judging it.** Pass `--git` so every row carries the last
commit that added or changed that exact text, and read the product's approvals: `gates.py` marks
a text the owner already approved (`approved:<date>`, from `taste/calibration.jsonl` and his
verdicts on this product), and the project may record wording decisions elsewhere (a decisions
register, a voice guide, review notes in commit messages). A text that was changed on purpose,
or that he approved, needs a broken rule, a typo or a clear error of meaning to be flagged, and the
flag says it was approved before. Sometimes the right answer is **"flag, but keep the original"**:
say what is odd, and let the original stay the first option.

Pick a sample if the file is large: at quick depth up to about 80 texts, mixed across areas and
weighted toward what users see most (onboarding, home, notifications, errors).

## 2. Gates and attestation

```
python3 -I scripts/gates.py --voice voice/ work/texts.es.jsonl -o work/gated.es.jsonl --attest --inspect
```

`--inspect` never cuts: everything becomes a flag (a hard-rule hit is a flag marked `rule:`).
A product with no `voice/` folder can still be inspected: gates then use only the owner layer and
generic form checks, and you say so.

## 3. Judge: flag or pass

```
python3 -I scripts/judge.py inspect --voice voice/ --lang es --in work/gated.es.jsonl --out work/inspected.es.jsonl
```

For each text the judge answers `ok` or `flag`, and for a flag: the **issue** (`unnatural`,
`unclear`, `translated`, `inconsistent`, `wrong register`, `rule`, `typo`), a one-line reason in
plain words, and the words that cause it. Interface texts are judged against the interface
question, personality lines against the friend question. Without Codex the warning applies.

**Then read the flags yourself.** A judge over-flags interface text that is plain but correct;
keep only flags you could defend to a native in one sentence. Mark each one you drop with
`"dropped": "<why>"` on its row in `work/inspected.<lang>.jsonl`: it then shows as passed, and the
reason stays in the run.

## 4. Alternatives for flagged texts only

For each kept flag, write **2-3 alternatives** (Fable writer for personality lines; you or a
Fable writer for interface text), in the target language, from:

- for interface text: how the big products in that market say the same thing (name the pattern,
  for example "Guardar cambios" as the settings button, not "Salvar cambios"), the product's own
  terms elsewhere in the file (consistency), and placeholders kept exactly;
- for personality lines: the bank and exemplars, as in the write job.

Write them to `work/alternatives.<lang>.jsonl`, one row each:
`{"id": "unknownError-a1", "of": "unknownError", "text": "...", "fixes": "a calque: people say 'algo salió mal'"}`.
Each alternative keeps the original's placeholders, plural forms and length budget, and says in a
few words what it fixes; a personality alternative also names its bank phrase (`bank_expr`). Then
one judge pass ranks original and alternatives together, so the owner sees the strongest first,
and an original that wins stays as "keep as is". The pass is blind (it sees opaque ids in a
shuffled order), so you can keep the readable ids:

```
python3 -I scripts/judge.py single --voice voice/ --lang es --in work/alts-and-originals.es.jsonl --out work/judged-alts.es.jsonl
```

(one cell per flagged text: give each original and its alternatives `"cell": "<original id>"`).

## 5. The review page

```
python3 -I scripts/build_proposals.py voice/runs/<run> --job inspect --meta work/meta.json
python3 -I scripts/review_page.py voice/runs/<run>
```

One group per flagged text, in the judge's order: the original (marked `original: tick to keep it
as is`, wherever it lands) and the alternatives, with the context, the issue and the reason; the
judge's cuts are notes, never hidden. The owner ticks the one to use (or ✓ on the original to keep it), crosses
any he dislikes, or edits. Passed texts appear in a collapsed list with their count, so he can
spot-check. Fold his answers back as usual: an inspect round is also calibration data (his ✓ on
an original is an `approved` interface line; his ✗ on an alternative is a `rejected` one).

## Report

In your reply: how many texts were checked, how many flagged by the gates, by the judge, and kept
after your read, the issue counts, the page link, and anything systematic ("the file uses
`usted` in 6 errors and `tú` everywhere else").
