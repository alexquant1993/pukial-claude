# Job: set up a voice

A product needs a `voice/` folder before lines can be written or judged against its taste. Setup
produces four things, each short and in plain words. The owner approves them on a review page,
like lines: every ruling you make for him is provisional until he ticks it.

```
python3 -I scripts/init_voice.py <repo-or-docs-dir> --lang en --lang es
```

scaffolds `voice/` from `assets/templates/` and seeds the owner layer if this Mac has none.

## Where the material comes from

Read before asking. A product usually has more than it seems: a design document, existing copy,
an app-store listing, a pitch, a website, earlier verdicts. Ask the owner only what you cannot
find, in one short batch, and offer a default for each question. If he is away, make the call,
mark it provisional, and list it on the review page (*Chose / Why / Reversible*).

## 1. `voice.md`: who speaks and the hard rules

Write `voice.md` and the briefs in the source language (`source_language`, usually the one the
owner thinks in for this product); market cards in their own language or in the source language,
with every example in the target language.

- **Who is speaking:** the product, a mascot, a person? One paragraph: what it is to the reader
  (a friend beside her, a helpful shop assistant, a calm expert), what it wants for them, what it
  never is (a coach, a therapist, a salesman).
- **The personality core** (if the product has personality levels or a single persona): for each,
  **attitude, not sentence shapes**: who it is to the reader, what it cares about first, how it
  treats a win, how it treats a no, how far it teases and about what, and what it never does.
  Writing "short, dry, two-beat lines" here would impose English craft on every language; the
  sentence shapes belong to each market card, from native evidence.
- **Hard rules:** what a line may never say (money amounts, names, gender of the reader, health
  claims, the partner, swearing, legal promises...). If the product already has rules documents,
  list them in `rules_files` and point to them; do not copy.
- **A rule that takes the subject away must give a stand-in.** "Never name the habit" seems
  harmless, but it left writers with "lo hacemos" and "one tiny thing with me", which read as
  innuendo. Give them what to say instead: a placeholder the app fills (`{habit}`), a title line
  that names it while the body talks, or a concrete action word.
- **Digits:** `digits: cut` only when numbers are risky for the product (a money app quoting
  amounts); a bakery's "since 1998" or its hours need them (`digits: allow`, the default).
- **Settings** (voice-folder.md).

## 2. Briefs (`briefs/<id>.md`)

One per moment or surface the product speaks in. Near the top, besides `Cells:`, a brief may
set `Max chars: 60` (that surface's cap) and `Must say: 7; 8; martes|Tuesday` (facts every line
must carry, in any language: the gates flag a line that drops one, so the hours or the founding
year cannot drift between languages). For a website: the hero, the about section, the
order or contact call to action, opening hours, an error page. For an app: onboarding screens,
each notification, celebrations, empty states, errors. Each brief: what happened, how the person
feels, what the text must do, the cells and counts, the rules that apply (voice-folder.md). A good
brief is half a page; if it needs examples, it is not clear enough yet.

## 3. A market card per language (`markets/<lang>.md`)

How the product sounds **in that language**, built from native evidence, not from the English
voice:

- **Register and address:** tú or usted, du or Sie, how formal the market's best products are in
  this genre. Look at how two or three leading local products in the same category talk (their
  site, their store listing, their notifications if visible). Name them as evidence.
- **Loudness:** may happy moments use `¡…!`, interjections, emoji? Which places stay calm always
  (lock-screen pushes, errors, anything about money lost)? Mark lines that use loudness so the
  owner can veto them as a group.
- **Avoiding gender naturally** (for gendered languages): verbs instead of adjectives about the
  reader, epicene nouns, describing the action.
- **Which variety:** one neutral variety for interface text (for Spanish usually Latin American,
  understood in Spain) and, for playful lines, a regional anchor checked for reach.
- **Softeners and diminutives**, sparingly.
- **Rulings R1, R2...:** each a decision with its reason, marked `provisional` until he approves.
- **Starter phrase bank:** 30-60 everyday expressions per moment family, taken from the harvest
  (run it before writing this section on a new product) and verified with `attest.py --phrases`;
  mark the unverified ones `check`.
- **Fence lists** for the gates (voice-folder.md format).

Fetch the corpora first if the language is new on this Mac
(`scripts/corpus_fetch.py --lang <code>`, light set: minutes).

## 4. The taste file (`taste/taste.md`)

Start from the owner layer: copy the principles that apply, and say which are inherited. If the
owner has verdicts from other products (`~/.config/voicewright/verdicts.jsonl`), note the ones in
this language as a starting calibration set, clearly marked "from other products". If he has
verdicts on this product's existing copy, record them with shape codes and reasons
(`references/shapes.md`): that is the most valuable thing in the folder.

## 5. The owner's review

Build a review page whose groups are the setup's decisions: each ruling, the personality core per
level, the loudness rule per language, the register choice, the starter bank (collapsed), and, if
the job included lines, those lines. Give every decision group and item `"kind": "ruling"`:
`fold_answers.py` then records them in `taste/rulings.md` and keeps them out of the calibration
set (a ruling is not a line, and the judge must not be tuned on it). He ticks or crosses each;
fold answers back. Only approved rulings lose the `provisional` mark.

## When the job also asks for lines

Write a few lines in each new voice as part of setup (the user often asks: "set up a voice and
write the homepage copy"). Interface and brand copy go through the write job at quick depth.
**Personality lines go deep** (SKILL.md): a new product has no verdicts of its own, and that is
exactly where quick failed. Either way the owner's first verdicts become the product's first
calibration set.
