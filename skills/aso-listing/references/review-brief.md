# Review brief (template for the parallel review agents)

After every market has a pick, independent reviewers check them in parallel. They work on cached
data only, so any number of them can run at once without touching Astro. Split the listings across
reviewers (e.g. 8 for 12 listings: one per language, the English stores together). Fill the
`<…>` and send each reviewer this brief plus its listing(s).

---

# <App> ASO — listing review brief

<App> is <one line from the app profile>. Read `<workspace>/app-profile.md` first: it is the
relevance yardstick. The engine is `<skill>/scripts/` (`aso_engine.py`, `crosslisting.py`); the
method is `<skill>/references/method.md`. Taps a day = searches(popularity) × tap share at the
reachable rank × relevance × field weight (an open keyword, whose top 10 holds almost no rated apps,
counts at 10%). An option is judged against the current pick by its gain:
percent more taps a day, averaged over 12 scenarios; a change needs 10% or more (method.md §4, §6).
Its score is a fixed scale from taps a day (every 10 points is twice the taps).

## Hard rules

- **No Astro calls.** Every command gets `--offline`; a cache miss stops the command and names the
  phrase. Never add phrases to a market file's `relevance` or `seeds` (that needs a measure). If a
  phrase you need isn't measured, say so in the report.
- **Never write inside `<workspace>`.** Run in place with `--offline --out <your scratch dir>`.
- Don't edit the strategy doc, `listings.json` or memory: the coordinator merges your report.
- The optimizer takes minutes on a big market; keep candidate lists focused, or run in the
  background.

## Already decided (fixed — don't change)

- <locale>: `<title>` / `<subtitle>` / kw `<keywords>`
- <owner decisions that constrain the review, e.g. a phrase cleared by a trademark search>

## What to check for your listing(s)

1. **Cross-listing.** Vendor-reported second listings per store: <table from the research, e.g.
   CA→fr-CA, US→es-MX, DE/FR/NL/…→en-GB>. Find candidates with `crosslisting.py` in both scenarios
   (A alone, B with the fixed second listing), with the rule given here: `--rule <AB or B>` (AB =
   both; B = with the second listing only). Then get each candidate's gain over the current pick with
   `recheck.py <market> --offline --no-search --out <scratch> --set "label|title|subtitle|keywords" …`
   (`--live "title|subtitle|keywords"` when listings.json has no entry yet). Unless a candidate brings
   10% or more taps a day than the current pick, keep the pick.
2. **Visible text.** Title and subtitle must read naturally to a native speaker and promise only
   what the app does (app profile, "What it does"). This is the owner's priority.
3. **Keyword field.** ≤ 100 characters, commas without spaces; no word from the listing's own title
   or subtitle; no English singular/plural twins (outside English a pair is fine when each form
   earns measured value: read the scorecard's notes); no stop words; no competitor brands or "free".
   Flag any word that might be a local competitor's brand.
4. **Tags.** For every single-word target in the pick, open its own top 10
   (`cache/<store>/serp/<word>.json`). If the apps there serve another intent, the tag is wrong:
   report it and rescore with `--tag word=X` (crosslisting) or a scratch copy of the market file.
5. **Honesty.** Numbers only from the engine and the cache. Label anything else as judgement.

## Report format (your final message, ≤ 600 words per listing)

For each listing:

- **Verdict:** KEEP or CHANGE.
- **Final set:** title | subtitle | keyword field, with character counts (30/30/100).
- **Numbers:** for the current pick and the recommended set: score and taps a day at the primary
  horizon (A), taps a day added/total under B, and the recommended set's gain over the pick.
- **Why:** 2–4 plain-language bullets, functional first (what a shopper searching there sees).
- **Top 3 alternatives** by gain over the current pick: title | subtitle | score | gain | one-line note.
- **Fixes** made to the keyword field, and **flags for the owner** (anything needing a decision or
  a check outside the data, such as a trademark search).
