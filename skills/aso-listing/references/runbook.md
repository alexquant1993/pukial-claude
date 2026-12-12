# Runbook: one listing (storefront × locale)

Every market runs the same steps with the same engine, so results are comparable across markets.
Commands run from anywhere; `S=<skill>/scripts`, `W=<workspace>`. Everything an agent may run
without Astro carries `--offline`.

## Contents

- [New strategy: steps 1–8](#new-strategy)
- [Recheck: steps R1–R6](#recheck)
- [Writing results/<locale>.md](#the-per-market-write-up)

## New strategy

### 1. Market file

`python3 $S/listings.py init $W --app <App> --brand <Brand> --listing <locale>=<store> … --write` creates
the market files from the template (store, locale, language, brand and category id filled). Fill the rest:

- `store` (2-letter storefront), `locale` (App Store Connect locale), `lang`, `brand`.
- `market_scale`: the storefront's size vs the US. It scales the rating horizons; US = 1.0. Leave 1.0
  now: after the top 10s are fetched (step 5), `python3 $S/aso_engine.py scale $W/<locale>.json
  [--ref $W/<US market>.json] --write` sets it to the median ratio of the benchmark apps' rating counts
  (the apps seen most in this app's H-phrase top 10s, so the same category and intent; `--apps` names
  them instead). Without `--ref` it reads the US counts with one search per app. Never borrow another
  app's or another category's figure. Too few benchmarks: it stays 1.0 and goes under "assumptions to
  confirm"; a wide range goes in the report too.
- `category_words`: the local name of the app's primary App Store category (Apple indexes it).
- `category_id`: Apple's genre id for that category (Finance 6015, Lifestyle 6012, Health & Fitness
  6013, Productivity 6007…); `discover` uses it for Astro's most-searched list.
- `platform`: `iphone` unless the app is tracked on another platform in Astro.
- `stopwords`: the language's articles, prepositions, conjunctions and pronouns, plus the local
  words for "app"/"apps". Start from a reference market of the same language if one exists.
- `banned`: the word "free" in the language (and "gratis", "kostenlos"…) plus every competitor
  brand from the app profile and from the top 10s you see later.
- `title_visible`: 26 (raise to 30 only for long compounds; say so in the report).
- `app_id` is optional; the app id normally lives in `listings.json → astro_app_id`.

### 2. Seeds

Under `seeds`, one key per user intent from the app profile (one per core feature, plus the niche
angle and the voice if it has one), 4–8 **native** phrases each: how a local person would type it
into the App Store, not a literal translation. Tag every seed in `relevance` (rules in SKILL.md).

### 3. Measure (Astro)

First `python3 $S/aso_engine.py ping $W/<locale>.json --app-id <id>`: one call through the lock that
proves Astro answers for that app and store (it also lists the server's tools).

`measure` (and `expand`, `discover`) waits 20 s after adding new phrases before reading popularity
back, because Astro measures new phrases late, and flags new phrases still at popularity 9 or lower
that look common (difficulty 40+) in `cache/<store>/suspects.json`; during `--fresh` only phrases the old cache never held count as new. Before you
decide on any of them, run `measure --repop` again later (hours, or the next day).

`python3 $S/aso_engine.py measure $W/<locale>.json --app-id <id>` — tracks every phrase under the
app and pulls popularity and difficulty.

### 3b. Discover (Astro)

`python3 $S/aso_engine.py discover $W/<locale>.json --app-id <id>` adds two sources next to the
competitor titles and extraction that `expand` mines: Astro's most-searched phrases for the store and
the market file's `category_id` (Apple genre id; Finance is 6015; `--pages`, 100 phrases each, only
those sharing a word with your relevant tags unless `--all`), and Astro's suggestions for the apps
that lead your best phrases (and for your own app after launch; a placeholder gets none). It
measures what it finds (related to your tags, popularity ≥ 15, at most 40 per source: `--min-pop`,
`--per-source`; wrong-script and mis-encoded text such as "bıll organizer" dropped) and records the
source in `$W/discover/`. It prints totals per source and how many phrases were newly added to
Astro's tracking versus already tracked, and flags likely brands (an app name from your top 10s with a
word none of your tags use) and other-language phrases (another language's function word). It stops
with the fix when the market file has no `category_id` (or pass `--no-most-searched`). Split rule:
tag a discovered phrase only when its own top 10 supports it (`serp`, then the market file); leave the
rest untagged, where the recheck lists the best of them as ideas; `untagged` shows the source next to
each phrase. Brands come back too: ban them or tag them X.

### 4. Expand, twice (Astro)

`python3 $S/aso_engine.py expand $W/<locale>.json --app-id <id>` mines the titles and subtitles of
every target phrase's top 10 plus Astro's competitor extraction, and measures what it finds. Then
`python3 $S/aso_engine.py untagged $W/<locale>.json --offline` lists new phrases above the floor:
tag every one in the market file (look at its top 10 when unsure; single words get their own top 10,
see SKILL.md). Repeat expand + untagged once. Stop when a round adds no relevant phrase with
popularity ≥ 15.

### 5. Top 10s (Astro)

`python3 $S/aso_engine.py serp $W/<locale>.json --app-id <id>` caches the live top 10 for every
target. Add any banned brand you see. Then `python3 $S/aso_engine.py real $W/<locale>.json --app-id
<id>`: the rating history of tracked competitors that lead your phrases (and, after launch, your own
ranks and ratings), for the report's competitor section.

### 6. Optimize (offline)

`python3 $S/aso_engine.py optimize $W/<locale>.json --offline` searches title × subtitle ×
keyword-field sets and writes `$W/scorecard_<store>_<locale>.md/.json`. A large market takes a few
minutes. Titles follow the title rule in the app profile (default keywords first, brand last).

### 7. Native-speaker pass (offline, you are the native speaker)

The optimizer knows numbers, not language. Reject any set whose title or subtitle doesn't read
naturally to a native speaker or promises a feature the app lacks. Build natural alternatives from
the top phrases and score them alongside:
`python3 $S/aso_engine.py optimize $W/<locale>.json --offline --set "label|title|subtitle|keywords" …`
(or `score … --set …` to print without writing). A lint line is a store-rule breach and the set
can't ship: limits, brand placement, words repeated from the title or subtitle, repeated words,
English singular/plural twins, stop words, brands, "free". A note is advice: a word the category
name already supplies, or (outside English) a singular/plural form that earns no measured value. Japanese keyword fields can be hand-built from a priority list of
the market's best phrases, skipping anything already visible.

If the storefront also searches another listing of the app (Canada, and vendor-reported pairs), score
the candidates with `crosslisting.py` (step 8 below) and rank them by its decision score; the report
and every recheck judge them by gain in taps a day under the same rule (`method.md` §5).

### 8. Consolidate, cross-listings, top 10 tables (offline)

- `python3 $S/consolidate.py $W/us.json $W/de.json … --offline` (list the market files; anything
  else, such as `listings.json` or a scorecard, is skipped with a note) rescores every vetted pair on
  the final engine into `$W/consolidated/<locale>.json`.
- Cross-listing pairs: `python3 $S/crosslisting.py $W/<storefront market>.json
  $W/<other listing>.json --decide primary|secondary --rule AB|B --fixed "fixed|t|s|k" --set "…"
  [--search] --offline --out $W/crosslisting`. `--rule B` (together only) for a listing that never
  stands alone in that store, `AB` (mean of alone and together) otherwise.
- `python3 $S/top10.py <locale> "<Market name>" --pick "Title|Subtitle" --workspace $W` renders a
  top-10 table as Markdown (only vetted, lint-clean sets), for a doc that needs one.

Then the review pass (`review-brief.md`) and the report (`doc-structure.md` → "New strategy"):
`listings.py import` the recommended sets, `recheck.py … --set` per listing with the vetted
runners-up, `report.py`, publish. After the owner picks, `listings.py adopt` records the decision
(R6); optionally `annotate` (below).

## Recheck

Months later: is the live listing still the right one?

### R1. Read the workspace

`listings.json` (the live sets), the app profile (has anything shipped or been dropped since?), the
last recheck tab of the strategy doc. If `listings.json` is missing (a workspace from before the
skill), build it from the strategy doc's final table and show it to the owner before going on.

### R2. Retag what the product changed

A shipped feature can turn a partial fit (M) into an exact one (H); a dropped feature does the
reverse. Update the tags in the market files and the app profile first, and say so in the report.

### R3. Refresh the data (Astro, one storefront at a time)

`python3 $S/aso_engine.py serp $W/<locale>.json --fresh --app-id <id>`

In order: one call to prove Astro answers (fails → nothing touched; recheck the cached data offline
and say it is the earlier data); re-measure every tracked phrase into `cache/<store>.refresh/`;
only then move the old cache to `history/<its data date>/<store>/` (never overwritten) and swap the
new one in; then refetch the top 10s. `cache/<store>/refreshed.json` records the snapshot and the
status: "refreshing" until every target has a top 10 (rerun the same command to resume, on any
day), then "done". A new `--fresh` within 7 days of a finished one is refused (`--force-fresh`
overrides), so a second locale in one store (fr-CA after en-CA) can't snapshot data that is already
fresh.

**When the refresh completes, the same command finishes the snapshot by itself:** for every listing in
`listings.json` with a market file for this store (its `market_files`, not the wider `storefronts` list), it fetches what that listing's market file still misses (fr-CA
after en-CA), runs `real` (competitors; after launch our ranks and ratings), then `recheck.py`, which
writes `rechecks/<date>/recheck_<store>_<locale>.md/.json` (on that data alone: no comparison), then
`report.py`. Allow a few minutes per listing and run it
in the background. `--no-report` stops after the refresh.

Before refreshing, open the app's keyword list for that store in Astro and let it update: the
recheck reports "popularity not refreshed" when every shared phrase kept its old value. If it does,
let Astro update and run `python3 $S/aso_engine.py measure $W/<locale>.json --repop --app-id <id>`:
it re-reads popularity into the refreshed cache only, with no new snapshot (a `--force-fresh` would
work too, but it costs every top 10 again). Only `recheck.py --compare` can tell (it needs a
snapshot); a stale refresh looks like ordinary data to a report that compares nothing.

The marker also records `baseline`: the first snapshot taken since the decision. Every later refresh
carries it forward, so a `--compare` recheck never drifts away from decision time.

`real` (run by the refresh above, or by hand: `python3 $S/aso_engine.py real $W/<locale>.json --app-id <id>`): competitors' rating history
always; after launch also the app's real rank per target phrase (one call each, with 60+ days of
history) and its real rating counts, which become the rating horizons (`now`, plus 6 and 12 months
projected from the growth). Before launch it says so and fetches only the competitors.

Optional: `discover` and `expand` + `untagged` once, to catch new search phrases; tag them before
scoring.

### R4. Recheck (offline)

`python3 $S/recheck.py $W/<locale>.json` → `$W/rechecks/<today>/recheck_<store>_<locale>.md/.json`

**One report per date, each independent.** By default the recheck judges the listing on today's data
alone and compares nothing with earlier data: every set (the live one, the recorded runners-up, the
optimizer's best, your `--set`s) gets its taps a day, its fixed score (every 10 points is twice the
taps) and its gain vs the live set (percent more taps a day, the geometric mean over the 12
scenarios). The verdict is a change only for a gain of **10% or more** (`RULE_GAIN_PCT`); less is a tie
and stays with the live listing. A runner-up recorded with `gain_at_decision_pct` of 10+ needs that
plus 10; one recorded only with the old `margin_at_decision` (relative points) needs the plain 10%
and is listed in the Details for re-recording with `adopt`. A set with the live title and subtitle
(only the keyword field differs) counts as read. Comparison with earlier data is available on request:
`--compare` (below).

A listing rechecked on the very data it was decided on is always a Keep ("decided on <date> with this
same data"): the owner chose with those numbers, so only new data can reopen the choice. This check
needs no snapshot: it compares the cache marker (or data date) with `data_refresh_ids` / `data_date`, and
the entry's `data_fingerprint` (when `adopt` recorded one) with today's tags and popularity, so a
`measure --repop` or a retag after the decision gets a real verdict.

The `.md` opens with what the owner reads: the verdict in plain words (Keep · Change suggested ·
Possible change · Keep for now) and the next step, the listing in use, the keywords it covers
(popularity, difficulty, fit, our rank, taps a day, our score), the contenders for the title and the
subtitle, the keywords left out and why, and the best combinations (score, taps a day, gain vs in use). Below a rule comes "Details: how
the verdict was reached", for you. `python3 $S/report.py $W` then puts every listing's newest recheck
on one page (`rechecks/<today>/report.html`); rerun it after any recheck you rerun by hand.

A completed refresh (R3) already ran this for every listing of the store. Run it by hand to rerun one: with vetted variants (`--set`), `--pair-search`, `--compare` when the owner asks how things moved, or after `measure --repop`.

With the optimizer it takes about 3–4 minutes on a large market: run it with `run_in_background` and
wait for the completion notification (the harness backgrounds long commands after ~3 minutes, even
with a 600000 ms timeout). The same goes for `optimize`. A second run the same day never overwrites
the first report: it is written as `-2`, `-3`. Options:

| Flag | Use |
|---|---|
| (default) | today's data alone: no snapshot is opened, nothing is compared |
| `--compare` | also compare with the data the listing was decided on: the snapshot whose `refreshed.json` `id` matches `data_refresh_ids[store]`, else `history/<data_date>/<store>` (the last one that day), else the marker's `baseline` |
| `--since-last` | compare with the last refresh's snapshot instead (implies `--compare`) |
| `--snapshot DIR` | compare with any snapshot folder (implies `--compare`) |
| `--set "label\|t\|s\|k"` | add sets you read as a native speaker (R5); for these reruns add `--no-search --out <scratch dir>` (seconds, no optimizer) |
| `--pair-search` | also search sets built for the cross-listing (slow). Always use it for a rule-B listing (e.g. fr-CA next to en-CA): the plain optimizer searches for the listing alone and never tries the sets that add most next to the other listing |
| `--no-search` | skip the optimizer: rescore the live and vetted sets only (fast) |
| `--live "t\|s\|k"` | the live set, when `listings.json` has no entry yet |
| `--listings PATH`, `--locale L` | another `listings.json`, or a listing other than the market file's locale |
| `--noise N`, `--horizons`, `--overrides` | noise threshold (default 5; only with `--compare`), real rating counts, store-keyed popularity corrections |

**With `--compare`: the scale check (in the Details).** Before trusting the drift, read the scale check block: popularity change by its
value then (9 or lower, 10–30, 31+), the rank correlation, how many phrases rose 20+ from 9 or lower,
and whether difficulty moved. Astro measures new phrases late, so phrases read right after
`add_keywords` can sit at the floor and jump later (one budgeting app's US data: 66 of the 69 jumps of 20+
started at 9 or lower; "budget tracker" 7→41; difficulty unchanged on all 624). When the block says
it looks like catch-up, the recheck also shows the verdict with those phrases held at their old
values (gain held), and which verdict is safe: a change only if one set reaches its bar under both.
If they disagree, keep the live listing, have Astro refresh, run `measure --repop`, and recheck. The
owner's part shows the same thing in plain form: the verdict "Keep for now", ⚠ on each keyword that
jumped from near zero, and in Best combinations the column "Gain without the ⚠ jumps". None of this
appears without `--compare`.

`--compare` compares the data the listing was decided on (`data_refresh_ids`, then `data_date` in
`listings.json`, then the marker's `baseline`; or `--since-last` / `--snapshot DIR`) with the current
cache: popularity moves ≥ 5 points (the skill's default noise threshold, `--noise`), floor
crossings, top-10 entrants and leavers, competitors whose ratings passed ours, the live set's taps a
day and score then vs now, the score and taps recorded at the decision, and a note when popularity
was not refreshed. Targets the snapshot never fetched a top 10 for (a phrase retagged in R2, or
tagged after `expand`) are scored 0 on the snapshot side and listed as "not in snapshot". In both
modes, with a `cross` entry in `listings.json` the recheck scores the cross-listing and decides by
its required `rule`.

### R5. Native-speaker pass on any CHANGE candidate

A CHANGE candidate from the optimizer has not been read by a native speaker. Read it, build natural
variants and rescore them in the same recheck: `python3 $S/recheck.py $W/<locale>.json --set
"label|title|subtitle|keywords" …` (same options, same horizons, same data). Only a vetted set
can be recommended; a set that keeps the live title and subtitle and changes only the keyword field
needs no read.

### R6. Report and update

Rebuild the page (`python3 $S/report.py $W`), publish it and add only what it can't know
(`doc-structure.md`). Update `listings.json` only after the owner decides — never before.

After the owner adopts a change, record it in the same step, by script:
`python3 $S/listings.py adopt $W --report $W/rechecks/<date>/recheck_<store>_<locale>.json --pick <label>
[--alternatives v1,v2]`, then again with `--write` after the owner's yes. It sets the new title, subtitle
and keywords; `decided` (today); `data_date`, `data_refresh_ids` and `data_fingerprint` from the data the report used (so the
next `--compare` measures drift from there, not from the old decision); `scores_at_decision`
(`{date, score, taps_per_day}`: the pick's fixed score and taps a day per horizon); and `alternatives`
re-recorded against the new live set, each with `gain_at_decision_pct` = its gain over the pick in
percent, over the same scenarios (default: every read set that brings 10%+ more than the pick, and
the best others up to 3 in all). It no longer writes `margin_at_decision`. It refuses an
optimizer set nobody has read, a set that breaks a store rule, and a report made for another live set.
A KEEP changes nothing.

## The per-market write-up

`$W/results/<locale>.md`. `python3 $S/writeup.py $W/<locale>.json --pick "Title|Subtitle"` writes every
number in it from the scorecard; you delete the rows a native speaker rejects and add the notes, the
English glosses and the market notes. The notes show on the report page next to each combination.

- **Recommended set**: title, subtitle, keyword field with character counts; Robust, Overall,
  Coverage (the optimizer's ranking within the run); the fixed score; taps a day at each horizon.
- **Top 10** table (`| # | Title | Subtitle | Note |`): the vetted options, one plain note each.
  `top10.py` reads this table's notes.
- **Top 8 phrases** behind the pick: phrase, English gloss, popularity, difficulty, top-10 median
  ratings, apps under 1k ratings, tag.
- **Market notes** (≤ 5 bullets): local incumbents, intent traps, anything the owner must decide.

## Showing the decision inside Astro (optional)

`python3 $S/aso_engine.py annotate $W/<locale>.json --app-id <id> [--notes]` prints the write calls
that would tag every tracked phrase the live listing matches with "<Brand> live" (creating the tag
if needed) and, with `--notes`, note each phrase's relevance tag and field. It only reads. Show the
plan to the user and rerun with `--confirmed` only after their explicit yes.
