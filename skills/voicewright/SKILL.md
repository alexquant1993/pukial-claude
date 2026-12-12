---
name: voicewright
description: >-
  Write, inspect and set up the user-facing words of a product so they sound like a native wrote
  them, in any language: push notifications, mascot or personality lines, onboarding, empty states,
  error and button text, app-store or website copy, emails. It harvests real phrases people say,
  writes from them, gates out machine-writing tells, has a judge from another model family rank
  the drafts, and gives the owner a review page whose ticks feed a taste file that learns. Use it
  whenever someone wants copy, lines, microcopy, notifications, a tone of voice, a brand voice or a
  personality written, rewritten, translated "so it sounds natural", or checked before a release:
  "review our Spanish strings", "these notifications sound robotic", "write the homepage copy",
  "give the app a voice", "audit the ARB / strings / website text", "does this sound native?", even
  when no skill or method is named. Not for code comments, docs for developers, or one-word
  dictionary questions.
---

# voicewright

Text that users read is the product talking. When a model writes it, three things go wrong in
predictable ways: it copies English sentence shapes into every language (setup and twist, "Not X.
Y.", tidy sayings, triples), it invents word combinations no native would put together, and a
reviewer from the same model family waves those lines through because it shares the blind spots.
In the first real run a native owner rejected about half of the AI-written Spanish lines that two
AI reviewers had passed. The same owner approved 188 of 192 lines once they came out of this
skill's pipeline. `references/evidence.md` has the numbers and the research behind each step.

The fix is a pipeline, not a better prompt: **harvest real phrases, write from them, gate the
machine tells out, let a judge from another family rank, and let the owner decide.** Every
decision he makes is kept, so the next run starts closer to his taste.

## The three jobs

| Job | When | Read |
|---|---|---|
| **Write** | New lines or copy: notifications, mascot lines, onboarding, a homepage, an email. | `references/write.md` |
| **Inspect** | Text already exists (an app's ARB or strings files, a website, a store listing) and should be checked before release. Flags what sounds unnatural or unclear and proposes 2-3 alternatives for the flagged texts only. | `references/inspect.md` |
| **Set up a voice** | A product has no `voice/` folder yet, or a new language joins. Produces the personality core, the moment and surface briefs, a market card per language and the product's taste file. | `references/setup.md` |

A request often needs two: writing for a product with no voice folder means **set up first, then
write** (keep the setup small: only the briefs the job needs). Say which jobs you will run.

## Three kinds of text, three questions

Every line is tagged with a kind, because each is judged by its own question:

| Kind | The question | Typical texts |
|---|---|---|
| `interface` | Is this how a native app or site in that market says it? Clear, neutral, the words the big products use. | Buttons, labels, settings, errors, forms |
| `personality` | Would a friend send this? Real phrases, about now, no machine shapes. | Mascot lines, nudges, celebrations, playful empty states |
| `brand` | Would this business write it on its own site? Plain, concrete, specific to it, no slogan shapes. | A website's hero and about text, a store listing, a shop's emails |

## Two depths: pick one and say it

Say the depth and why in your first reply, again on the first line of your final reply, and on the
review page ("Depth: deep, because these are personality lines for a product the owner has not
judged yet. Say 'quick' for a fast draft."). The owner can switch it. Not saying it is the one
mistake every test run noticed.

| | Quick | Deep |
|---|---|---|
| For | Interface text, website and brand copy, inspecting existing text (mascot lines found there get quick alternatives and a one-line offer of deep), or personality lines for a product the owner has **already** judged (its `taste/calibration.jsonl` has his verdicts) | **Personality lines for a product he has not judged yet**, launch copy, a new language or market, more than about 30 lines |
| Steps | harvest, write (4× drafts, at least 8 per group), gates, **one judge pass** (keep or cut, weakest part named), review page | harvest, **the owner approves the phrase bank**, write (10× drafts), gates, **judge calibration gate**, **pairwise tournament** (Bradley-Terry) that sets the order, a keep-or-cut pass on the leaders for notes only, **reach check** per country, review page |
| Owner time | minutes | a short bank review, then about 30-40 minutes per language |

**The rule that matters most:** personality lines (a mascot, nudges, celebrations, anything with a
character) for a product with no verdicts of its own are always deep, however few lines are asked
for. In testing, a quick run of 12 evening nudges for a new app got 1 of 12 approved; the same
owner approved 188 of 192 deep-run lines for another app. Quick has too few drafts, an untuned judge
and no bank review to find the few lines that sound native as a whole. Concrete copy (a bakery's
hours, a button, a hero line naming the product) does fine at quick. In round 2 of testing the
deep run of the same 12 nudges got 24 of 24 approved.

**The keep-or-cut pass is stricter than the owner.** In testing he approved every line it wanted
to cut. Its cuts are notes on the page, never a reason to hide a line; in deep runs the
tournament decides the order.

## The two layers of taste

Taste lives in two places, and every ✓ or ✗ the owner gives feeds both:

- **Owner layer, on this Mac, shared by every product:** `~/.config/voicewright/owner-taste.md`
  (principles true for any product: real phrases, talk to the person about now, no English shapes
  in other languages), `verdicts.jsonl` (every verdict, any product) and `banlist.<lang>.txt`. The
  corpora cache is `~/.cache/voicewright/corpora/<lang>/`, fetched once. If `owner-taste.md` is
  missing, create it from `assets/owner-taste.seed.md` and tell the owner it is a seed.
- **Product layer, committed with the project:** a `voice/` folder at the repo root (or where the
  product's docs live). `references/voice-folder.md` has the layout and every file's format;
  `python3 -I scripts/init_voice.py <dir>` scaffolds it.
- **Runs:** every job's files go in `voice/runs/<yyyy-mm-dd>-<job>-<slug>/` (proposals, answers and
  report committed; `work/` inside it never committed). A product with no `voice/` folder gets one
  from `init_voice.py` first, even for a quick inspect, so the run and the owner's verdicts have a
  home.

Read both before writing or judging. When they disagree, the product's rules win for that product
(a product may want exclamations the owner avoids elsewhere); say so when it matters.

## The judge comes from another model family

Run `python3 -I scripts/judge.py engine` first: it reports which judge this Mac has.

- **Codex CLI installed:** the judge is OpenAI's newest `sol` model, read from
  `~/.codex/models_cache.json` (never an `astra` model: they burn tokens). One Codex run at a time;
  `judge.py` takes a mkdir lock (`--lock DIR`, or `VOICEWRIGHT_CODEX_LOCK`) when other work shares
  the subscription.
- **Codex out of quota or signed out:** `judge.py` switches to the Claude fallback by itself,
  prints the real Codex error and stamps the warning on every row judged after the switch. Never
  hide Codex from PATH to force it; `--engine claude` (or `VOICEWRIGHT_JUDGE_ENGINE=claude`) does
  that. For a deep run, prefer waiting for the quota over a same-family judge, and ask the owner.
- **No Codex:** the judge falls back to a different Claude model than the writer, and you must
  tell the owner, in the reply and on the review page: "The judge is a Claude model, like the
  writer, so it shares the writer's blind spots: expect it to pass lines a native would cut. Your
  review carries more weight this time."

`judge.py` exits non-zero when every batch failed: check its exit code, never pipe it through
`tail` (that hid a failed run once).

Why it matters: models favour text that looks like their own, so a same-family judge is weakest
exactly where the writer is weakest. `references/judge.md` has the calibration gate, the
tournament and the prompts.

## Who does what (name the model for every helper)

| Role | Model | Why |
|---|---|---|
| Orchestrator (you), brief rendering, reach check, setup drafts | the session model, or Opus | Holds the whole job; renders briefs into the target language faithfully |
| Harvesters | Sonnet | Search and collect real phrases with sources; cheap |
| Writers | Fable | The strongest writer; several in parallel, each on its own slice |
| Judge | Codex `sol` (fallback: another Claude model, with the warning) | Another family, calibrated on the owner |

Helpers put their full report in their reply. Tell writers to **write wide and take risks**: their
temperature cannot be raised, so range has to come from the instruction and from different bank
phrases per writer. Give each writer one document, built by `scripts/writer_pack.py`: it holds
everything a writer needs and nothing it must not see (no rejected line, no fence list).

## The pipeline in one picture

```
 voice/ + owner layer ──► brief in the TARGET language (never an English line to copy)
                                   │
 corpora cache + web ──► HARVEST real phrases (bank, each with a real source) ──► exemplars
                                   │
                         WRITE (Fable, wide) every line names its bank phrase
                                   │
                         GATES (scripts/gates.py): form, hard rules, ban list, shape flags,
                         double meanings, sources, the project's own validator; flags are notes
                                   │
          quick: one judge pass            deep: calibration gate ► pairwise tournament ► reach
                                   │
                         REVIEW PAGE ► owner ticks ✓ / ✗ / edits ► "Copy my answers"
                                   │
                         FOLD BACK (scripts/fold_answers.py) into both taste layers
```

## The review page and folding answers back

The owner gives the final ✓ or ✗ (or edits a line) on a review page built by
`scripts/review_page.py` from the run's `proposals.json` (`scripts/build_proposals.py` writes it
from the judged lines, at least 4 per group). Publish it as a claude-artifacts page
when that server is connected (read its `pages` guide first); otherwise hand him the local
self-contained HTML path. Its "Copy my answers" button gives compact text he pastes back. Then:

1. `python3 -I scripts/fold_answers.py <run-dir> answers.txt` records the verdicts in the
   product's `taste/` (calibration set, verdict ledger) and in the owner layer.
2. You turn his reasons into taste: a new principle or contrast pair in `taste/taste.md` when a
   reason is about this product, in `owner-taste.md` when it would hold for any product, and a
   phrase on the ban list when he rejected a wording that will tempt writers again. Say what you
   added.
3. Lines he crossed out in a whole group go back to the writers with his reasons, never shown to
   them as lines.

Details and the answer format: `references/review.md`.

## Rules that hold in every job

- **The brief and the examples are in the target language.** Never show a writer an English line
  to "adapt": it anchors the shape, the main cause of translated-sounding copy.
- **Every proposed line names the real phrase it builds on** and where that phrase is attested
  (corpus count, tweet, subtitle, forum post). A phrase with no real source, or whose only source
  is a template or demo site, is flagged on the page for the owner to decide, never hidden.
- **The whole line must be natural, not just its phrase.** Writers build on one real phrase and
  glue the rest on; the glue is where lines fail ("one part sounds good, then the other doesn't").
  The judge names each line's weakest part, and a vague "it" with no object ("¿Lo hacemos?", "do
  one tiny thing with me") is cut: on a lock screen it reads as innuendo.
- **A rule that takes the subject away must give a stand-in.** "Never name the habit" left the
  writers with "lo" and "it". If the product can't name the thing, give writers a placeholder
  (`{habit}`), a title line that names it, or a concrete word for the action.
- **Attestation flags, it does not cut.** In the first run the n-gram check did not separate the
  lines the owner approved from the ones he rejected; good lines can be new sentences made of
  common chunks. Show the flag; let the judge and the owner decide.
- **Hard rules beat taste.** The product's rules file (named in `voice/voice.md`) wins over any
  style preference; a line breaking one is cut, however good it sounds.
- **Interface text and personality lines are judged differently.** Interface text: "is this how a
  native app says it?" (clear, neutral, the words the big apps in that market use). Personality
  lines: "would a friend send this?"
- **Privacy.** Corpus downloads and phrase searches are public GETs: never put the owner's name,
  email, product name or private details in a search, URL or outside request. The judge gets the
  product's voice documents and the lines, refers to "the owner", and nothing else about him.
- **No outside people.** The owner is the only human in the loop. Persona agents are used only to
  check regional reach ("would someone in Bogotá understand this?"), never to judge nativeness.
- **Nothing ships from here.** The skill proposes and records verdicts; applying approved lines to
  the app or site is separate work unless the owner asks for it.

## Scripts (all `python3 -I`, stdlib only)

| Script | Does |
|---|---|
| `init_voice.py <dir> [--lang es --lang en]` | Scaffold `voice/` from the templates; seed the owner layer if missing |
| `corpus_fetch.py --lang es [--deep]` / `--status` | Fill the shared corpora cache (light: minutes; deep: about an hour, run in the background) |
| `exemplars.py --lang es --phrase "se nota"` | Real sentences containing a phrase, second person first (for briefs and writers) |
| `attest.py IN.jsonl` / `--phrases F --lang es` | Do the line's word pairs and triples occur in real speech? (a note, not a cut) |
| `extract_texts.py FILE... [--git]` | Pull user-facing texts out of ARB, JSON, .strings, .po, Android XML, HTML or Markdown, with each text's last commit |
| `merge_bank.py work/harvest.es.*.jsonl -o work/bank.es.jsonl` | Merge the harvesters' files into one bank: joined evidence, recomputed sure/check |
| `gates.py --voice voice/ IN.jsonl [--bank B] [--attest]` | Form checks, hard-rule word lists, ban lists, shape and double-meaning flags, the brief's facts, the bank's sources, the project's validator |
| `writer_pack.py --voice voice/ --lang es --run R --cells a,b [--fits f] [--slice 1/2] -o F` | The one document a writer gets: brief, voice, taste without rejected lines, its share of the bank, real messages first |
| `judge.py engine` / `single` / `inspect` / `calibrate` / `pairs` / `rank` | The cross-family judge (`references/judge.md`); `--engine auto`, `codex` or `claude` |
| `build_proposals.py <run-dir> --job write` (or `inspect`, `bank`) | `proposals.json` (`proposals.bank.json`) from the run's work files: notes by id, at least 4 per group, rulings and country checks included |
| `review_page.py <run-dir> [--proposals proposals.bank.json]` | The owner's review page (`page/index.html`, or `page/bank.html`) |
| `fold_answers.py <run-dir> answers.txt` | Fold the pasted answers into both taste layers (finds the right proposals file by itself) |

## References

- `references/evidence.md`: why each step exists, with the first run's numbers. Read once.
- `references/voice-folder.md`: both layers, every file's format.
- `references/setup.md`, `references/write.md`, `references/inspect.md`: the three jobs.
- `references/harvest.md`: sources that work, sources that were blocked, the bank format.
- `references/judge.md`: engine choice, calibration gate, tournament, prompts.
- `references/shapes.md`: the machine-writing shapes to keep out, per language.
- `references/review.md`: the review page, the answer format, folding back.
