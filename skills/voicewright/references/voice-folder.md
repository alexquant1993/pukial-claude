# The two taste layers and every file's format

## Owner layer (this Mac, every product)

```
~/.config/voicewright/
  owner-taste.md        principles true for any product (seed: assets/owner-taste.seed.md)
  verdicts.jsonl        every verdict the owner gave, any product (appended by fold_answers.py)
  banlist.<lang>.txt    wordings he rejected that would tempt writers anywhere (one regex per line)
~/.cache/voicewright/corpora/<lang>/   shared corpora (scripts/corpus_fetch.py; see harvest.md)
```

`owner-taste.md` holds only what would be true for a bakery's website and a fintech app alike.
Product facts (its personality, its moments, its hard rules) never go there.

`verdicts.jsonl` rows: `{"date","product","lang","kind":"personality|interface","cell","text",
"verdict":"approved|rejected|edited","reason","edited_to"}`. A new product with no calibration set
borrows these rows for its first calibration (judge.md), with the caveat that they come from other
products.

## Product layer (`voice/`, committed with the project)

```
voice/
  voice.md                 who speaks, the hard rules (or pointers to the product's rules files), Settings
  briefs/<id>.md           one per moment or surface: what happened, how the person feels, what the text must do
  markets/<lang>.md        one per language: how the product sounds there, rulings, starter phrase bank, fence lists
  taste/
    taste.md               the owner's taste for THIS product: principles with his own examples
    calibration.jsonl      labelled lines for the judge's calibration gate
    verdicts.<lang>.md     human-readable ledger of every round
    banlist.<lang>.txt     product-specific rejected wordings (one regex per line, # comments)
    rulings.md             setup decisions he approved or changed (fold_answers.py; never calibration)
  runs/<yyyy-mm-dd>-<job>/
    proposals.json         what was shown (committed)
    answers.txt            what the owner pasted back (committed)
    answers.json           parsed answers (committed)
    report.md              counts per step, calls made, judge numbers (committed)
    work/                  drafts, gated rows, judgments, codex scratch (NOT committed)
  .gitignore               runs/*/work/
```

`scripts/init_voice.py <dir>` creates this from `assets/templates/`, with `voice/.gitignore`.

### voice.md: the Settings block

`voice.md` ends with a `## Settings` section of `key: value` lines that the scripts read:

```
## Settings
product: Bakery site            # a short name; never sent to outside services
languages: en, es               # language codes; one market card each
source_language: en             # the language briefs are mastered in
owner_language: es              # the owner's native language (his verdicts weigh most there)
max_chars: 80                   # default cap; a brief may set its own (`Max chars:` near its top)
digits: allow                   # allow | cut (cut only where numbers are risky: a money app's amounts)
brand_names: Horno de Barrio    # names to ignore in attestation (the product name is added by itself)
validator: dart run tool/voice_lines/check.dart {file}    # optional: the project's own checker; {file} is a JSONL of {id,lang,cell,text}
rules_files: docs/design/DECISIONS.md, docs/design/voice-guide.md   # optional: the product's rules, read by writers and the judge
straight_quotes: cut            # cut | allow
emoji: reaction-only            # none | reaction-only | any
```

The validator, if given, must exit 0 and print one JSON object per line: `{"id": "...", "ok":
true|false, "problems": ["..."]}`. A project without one leaves the line out.

When a product already has rules documents (a design register, a voice guide), **point to them
in `rules_files` instead of copying rules into `voice.md`**: one source of truth, and the owner
edits only one place.

### Briefs

One file per moment or surface. Put a `Cells: m7, m30` line near the top to say which cells it covers
(otherwise it covers cells whose id starts with the file name). Two more optional lines near the top:
`Max chars: 60` (the cap for these cells) and `Must say: 7; 8; martes|Tuesday` (facts every line must
carry, one regex per item: the gates flag a line that drops one, in every language). Keep each to what a
writer and a judge need:

- **What happened** (the trigger, where the text appears, how long it stays on screen).
- **How the person feels** at that moment.
- **What the text must do** (inform, invite, celebrate, reassure) and what it must not.
- **Groups and counts:** the cells (for example `moment × personality`) and how many lines each
  needs. In write runs a cell id is `<brief-id>-<variant>`, for example `m7-gentle`.
- **Hard rules that apply here** (by ID if the product has a register).

Briefs are mastered in `source_language`; at write time the orchestrator renders each into the
target language (meaning only, no example lines) and stores that rendering in the run's `work/`.

### Market cards

One per language: how the product sounds there. Sections (template in
`assets/templates/market-card.md`): register and address (tú/usted, du/Sie), loudness on happy
moments vs calm places, avoiding gender naturally, which variety (one Latin American Spanish for
the interface, a regional anchor for playful lines), diminutives and softeners, word notes,
**rulings** numbered R1, R2... (marked provisional until the owner approves them), a starter
phrase bank, and **fence lists** the gates read:

```
## Fence lists
### blocked        (cut: wrong variety or register)
vosotr[oa]s
usted
### gender         (cut: a gendered word about the reader)
orgullos[oa]
### ban            (cut: wordings the owner rejected in this language)
cabe destacar
```

Each `### name` heading starts a list; each following non-empty line is a regex matched on whole
words, lowercased. Lists named `blocked`, `gender`, `partner`, `money`, `hard_ground`,
`swearing`, `ban`, `fixed` cut; any other name flags. Modifiers go in brackets after the name, separated
by `;`: `### milestone_time (cells: m7,m30; cut)` scopes a list to some cells and makes it cut (or `flag`).

### taste.md

The owner's taste for this product, as principles with his own examples: positive and negative
pairs, contrast pairs (same idea, his approved wording vs his rejected one), and per rejected line
the shape codes from `references/shapes.md` and his reason. Writers read the principles and what
approved lines share; **writers never see rejected lines in full** (seeing them anchors the shape).

So that `writer_pack.py` can take them out, write negatives where it looks: after `Rejected:` or
`Negative:` on a line (up to the next `Approved:` or `Positive:`), as "rejected `X` vs approved `Y`",
in a table row that says rejected or ✗, or in a section whose heading says rejected. The
same holds for `owner-taste.md`.
The judge reads everything except the held-out half during calibration.

### calibration.jsonl

One labelled line per row:

```
{"id":"es-m7g-001","lang":"es","kind":"personality","cell":"m7-gentle","cell_desc":"milestone card, 7 days; Gentle",
 "text":"Se nota que vas mejorando.","verdict":"approved","reason":"","source":"2026-12-08-write","date":"2026-12-08"}
```

`verdict` is `approved`, `rejected`, `edited` (the original, with `edited_to` holding his version,
which also gets its own `approved` row) or `not_struck` (shown and neither ticked nor crossed: a
weak signal, never used to argue a shape is fine).
