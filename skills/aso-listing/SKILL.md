---
name: aso-listing
description: >-
  Decide and recheck an iPhone app's App Store metadata (title, subtitle, hidden keyword field) across
  storefronts and languages with one data-backed engine: Astro popularity and live top 10s, estimated
  search taps a day on a fixed 0-100 score. New strategy: app profile, market files with native seeds
  and relevance tags, optimizer, native-speaker and review passes. Recheck: refresh the data, rescore
  the live listings on that date's data alone, change only for 10% more taps a day. Both end in one
  report page: per market, the title, subtitle and keywords to use, each keyword's popularity,
  difficulty and our score, and the best combinations. Use it for App Store keywords, ASO
  metadata, the app name or subtitle for search, the keyword field, localising or adding markets or
  languages to the App Store listing, "recheck our ASO", "is our listing still right", or Astro keyword
  data. Not for screenshots (aso-appstore-screenshots), Google Play listings, or translating the app
  itself.
---

# App Store listing metadata: decide and recheck

The title, subtitle and keyword field decide which App Store searches an app can appear in. This
skill picks them with numbers, the same way in every market, so a German pick and a Japanese pick
mean the same thing, and so the decision can be rechecked months later against fresh data instead
of from memory.

Every option is scored in **estimated search taps a day**: searches (from Apple's popularity score,
via Astro) × the share of taps the app can win at the rank it can reach (from each phrase's live top
10 and the ratings the app is expected to hold) × relevance to the app × field weight (title >
subtitle > assembled from the keyword field). Two of those inputs are assumptions, so an option is
compared with the listing in use by its **gain**: how many percent more taps a day it brings, averaged
over 12 scenarios; a change needs **10% or more**. The owner reads every option and keyword on one
**fixed score** from taps a day (every 10 points is twice the taps; 100 is about 1,000 or more), so
scores compare across dates and markets. (The optimizer's scorecard ranks sets within one run by
Robust, a relative average.) The method, its sources and its limits are in `references/method.md`.

**Not covered: Google Play.** Play has no keyword field and indexes the long description, so it
needs a different model. Say so if asked; don't stretch this engine to it. Screenshots and other
store images belong to `aso-appstore-screenshots`.

## Prerequisites

- **Astro** (Mac app) open with its **MCP server on** (Astro → Settings → MCP Server → Enable,
  `127.0.0.1:8089`). Only the steps that fetch data need it; scoring, reviews and rechecks of
  already-fetched data run offline. Check access with `scripts/aso_engine.py ping <market> --app-id
  <id>`: it lists the server's tools (trust that list over Astro's docs) and counts the tracked
  phrases. Access, every tool, the answer shapes and troubleshooting: `references/astro.md`.
- An **app in Astro to track phrases under**: before launch a placeholder "temporary app" (Astro
  measures popularity only for tracked phrases), after launch the real app. The user can create it
  in Astro, or you create it with `add_app` after their explicit yes (`astro.md` §5).
- **Platform**: iPhone unless the user says otherwise (`--platform`, or `"platform"` in the market
  file); Astro tracks iPhone and Mac separately.
- `python3` (stdlib only). Scripts are in `scripts/`; run them from anywhere with explicit paths.

## Ground rules (and why)

- **One Astro call at a time, always through the engine.** Astro's local server has handed answers
  to the wrong caller when calls overlapped (a UK search got a Japanese reply) and allows 60 calls a
  minute for everyone. The engine holds a machine-wide lock for the whole call and checks every
  answer. Never call Astro in parallel or with raw calls in a loop; parallel work runs `--offline`.
- **Writes to Astro only with the user's yes; `remove_keywords` never.** `add_app`, `set_keyword_tag`,
  `set_keyword_note` and `manage_tag` change data the user's other projects share: show the exact call
  and wait for an explicit yes in chat (`astro … --confirmed`, `annotate … --confirmed`). The routine
  `add_keywords` inside `measure`/`expand`/`discover` is the normal way phrases get measured. A
  registered `astro` MCP in Claude Code bypasses the lock: single read-only lookups only, never while
  the engine runs.
- **Write only where a command is meant to write.** Reading someone's workspace for a check or a
  review uses `--offline` plus `--out <scratch>`. A recheck of a live workspace writes only its
  dated folders (`history/`, `rechecks/`) and the refreshed `cache/`.
- **Numbers only from the engine and the cache.** Anything else (a reading of intent, a trademark
  hunch, a guess about a competitor) is labelled as judgement. The owner wants data, not hunches.
- **The owner decides.** You recommend; `listings.json` changes only after the owner says so.

## Which mode

- No workspace, or a new app or market → **New strategy**.
- A workspace with `listings.json` (or an existing strategy doc) and the question "is it still
  right?" → **Recheck**. A workspace from before this skill works as is:
  `references/workspace.md` → "A workspace from before the skill".

## Mode 1: New strategy

The workspace is one folder per app, e.g. `~/Documents/marketing/<app>-aso/`; layout and the
`listings.json` schema are in `references/workspace.md`. Per-market commands: `references/runbook.md`.

1. **Create the workspace, then the app profile.** `scripts/listings.py init <workspace> --app <App> --brand
   <Brand> --listing en-US=us [--listing de-DE=de …] [--category-id <genre id>]` shows what it creates (app
   profile, `model.json`, one market file per listing, `listings.json`); rerun with `--write`. It never
   overwrites a file. Then fill `app-profile.md` with the user:
   what the app does (shipped features only), what it does **not** do, planned features, price model
   (paid or hard paywall: never "free"), platform, category, audience and niche angle, competitors,
   markets and their priority. Inspect the app's code or docs to fill what you can before asking.
   This page is the yardstick for every relevance tag and every visible promise.
2. **`model.json` stays frozen in the workspace** (`init` copied it), so later rechecks use the model the
   decisions used.
3. **Market files, offline.** Fill each market file `init` created: local category name, stop words,
   banned words (the local "free" + competitor brands), and **native seeds**: 4–8 phrases per user
   intent, written the way a local person types them into the App Store, not translated. Tag every seed
   (rules below). Market scale comes later, from data (step 5).
4. **Stop before the first Astro call** if Astro isn't confirmed open or there is no app id. Tell
   the user exactly what to do: open Astro and enable the MCP server, then either send the
   placeholder's id or say yes to you creating it (`add_app` with `temporary: true`, iPhone). Show
   the plan for the Astro steps (measure, discover, two expand rounds, top 10s, roughly 20–40
   minutes per market, one market at a time) and wait. Once they reply, run `ping`.
5. **Fetch and discover (Astro, serial):** `measure` → `discover` (Astro's most-searched list for the
   store and the market's `category_id`, and its suggestions for the leading competitors) → `expand`
   (competitor titles + extraction) + `untagged` → tag every new phrase → repeat expand once →
   `serp` → `real` (rating history of tracked competitors that lead your phrases). Tag new phrases
   by looking at their own top 10s; every source only proposes phrases. Then two checks by script:
   `aso_engine.py singles <market>` lists every single-word target with its own top 10 (retag what
   it shows), and `aso_engine.py scale <market> [--ref <US market file>] --write` sets the market
   scale from the benchmark apps' rating counts (non-US stores; a wide range goes in the report).
6. **Optimize (offline):** `optimize` writes a scorecard per market.
7. **Native-speaker pass (offline):** read every candidate as a native speaker, drop what doesn't
   read naturally or over-promises, score natural alternatives with `--set`, write
   `results/<locale>.md` with a vetted top 10: `scripts/writeup.py <market> --pick "Title|Subtitle"`
   writes every number (counts, scores, top 10, top 8 phrases); you delete rejected rows and add the
   notes, glosses and market notes.
8. **Cross-listings:** where a storefront also searches another listing of the app (Canada en-CA +
   fr-CA; vendor-reported US + es-MX, most stores + en-GB), score the candidates with
   `crosslisting.py --rule AB|B` and rank them by its decision score (`method.md` §5); the report and
   every recheck then judge them by gain in taps a day under the same rule. Record it with
   `listings.py cross <workspace> --locale … --with … --market-file … --role … --rule …`; a recheck
   refuses to guess the rule.
9. **Review pass:** parallel reviewers on cached data only (below).
10. **Report and record, by script:** `consolidate.py`, then put each market's recommended set in a
    Markdown table (Listing | Title | Subtitle | Keyword field) and run `listings.py import <workspace>
    --table <file> --app <App>` (no `--decided`: nothing is decided yet). Per listing, `recheck.py
    <market> --set "<label>|…"` with each vetted runner-up, then `report.py <workspace>`: one page with,
    per market, the listing to use, the keywords it covers with popularity, difficulty and our score, the
    contenders for the title and subtitle, and the best combinations. Publish it and bring the owner
    the decisions that are theirs (`references/doc-structure.md`). After the owner picks:
    `listings.py adopt <workspace> --report <recheck .json> --pick <label>`. It writes every decision
    field together: data date and refresh id, score and taps a day at decision, and the runners-up with
    their gain over the pick (`gain_at_decision_pct`), so a runner-up the owner passed over doesn't reopen
    the choice at every recheck. `import`, `cross` and `adopt` show the change first; `--write` after the owner's yes.

## Mode 2: Recheck

**One report per date, each independent.** A recheck judges the listing on that date's data alone and
compares nothing with earlier data; comparison (drift, keywords that jumped from near zero) is
available on request with `recheck.py --compare`.

1. **Read** `listings.json`, the app profile and the last report (`rechecks/`). If `listings.json` is missing,
   copy the doc's final table into a Markdown file and run `listings.py import <workspace> --table
   <file> --decided <date> --data-date <date>`: it lints every row and shows the result; have the
   owner confirm it, then `--write`.
2. **Product changes first.** A feature shipped or dropped since the decision moves tags (a partial
   fit can become exact). Update the app profile and tags and say so.
3. **Refresh the data (Astro, one storefront at a time):**
   `python3 scripts/aso_engine.py serp <workspace>/<locale>.json --fresh --app-id <id>`.
   It first makes one call to prove Astro answers (if not, nothing is touched), re-measures every
   tracked phrase into a staging folder, and only then keeps the old cache as
   `history/<its data date>/<store>/` (never overwritten) and swaps the new one in. The marker
   `cache/<store>/refreshed.json` records the snapshot and says "refreshing" until every top 10 is
   fetched: rerunning `--fresh` then resumes, on any day. A second locale in the same store (fr-CA
   after en-CA) runs `serp` without `--fresh`. Optionally run `expand` + `untagged` once to catch new
   phrases. Every later refresh keeps pointing at the first snapshot since the decision (`baseline`).
   **When a store's refresh completes, the engine rechecks every listing whose market file is for that store, by itself**
   (fetching what its other listings still miss first), writes each dated report, and rebuilds the
   report page for all markets (`rechecks/<date>/report.html`): every snapshot gets its own
   recommendation, made from that data alone.
   Run it with `run_in_background`; `--no-report` skips this.
   **When you can't open Astro or refresh its keyword list yourself** (you never can: it is the
   user's Mac app), send the owner one message: "Please open Astro, enable Settings → MCP Server, and
   open <app>'s keyword list for <stores> so Astro refreshes popularity; tell me when it's done."
   Meanwhile recheck on the cached data and say plainly that it is the earlier data; don't run `--fresh` against a closed Astro (it stops before touching anything anyway).
4. **Recheck (offline)**, by hand only to rerun one (new vetted sets, `--pair-search`, `--compare`):
   `python3 scripts/recheck.py <workspace>/<locale>.json`. Per listing it scores the live set, the
   recorded runners-up and the optimizer's best sets on today's data, each with its taps a day, its
   fixed score and its **gain** vs the live set (percent more taps a day, averaged over the 12
   scenarios), and gives the verdict: **CHANGE only if a set brings 10% or more taps a day than the
   live one; less is a tie and stays with the live listing.** A runner-up the owner already passed
   over needs 10 points more than its recorded gain. A set with the live title and subtitle (only
   the keyword field differs) needs no native-speaker read. A listing rechecked on the very data it
   was decided on is a keep. With a `cross` entry it scores the cross-listing by that entry's rule;
   add `--pair-search` for a rule-B listing. **Only when the owner asks how things moved**, add
   `--compare` (implied by `--snapshot`/`--since-last`): it compares with the data the listing was
   decided on (`listings.json` `data_refresh_ids`/`data_date`, else the marker's `baseline`) and
   adds popularity moves, floor crossings, top-10 entrants and leavers, a note when popularity was
   not actually refreshed, and a **scale check**: when the pattern looks like Astro catching up on
   phrases it hadn't finished measuring (big rises almost all from the floor, high values stable),
   it marks them ⚠, rescores with them held at their old values, and suggests a change only if one
   set reaches the bar both ways ("Keep for now" otherwise). With the
   optimizer it runs 3–4 minutes: **run it (and `optimize`) with `run_in_background` and wait for the
   notification**; the harness backgrounds long commands after ~3 minutes whatever the timeout.
   Reports are never overwritten (a second run the same day gets `-2`); for native-speaker variant
   reruns use `--no-search --out <scratch dir>`.
   Stale popularity: let Astro update, then `aso_engine.py measure <market> --repop`. All flags:
   `references/runbook.md` R4.
5. **After launch**: track the real app (its App Store id is the app id). The refresh runs
   `aso_engine.py real` by itself before each report (or run it by hand). It reads the app's real rank per target phrase
   (with 7/30/60-day history) and its real rating counts from Astro. The recheck then scores at the
   real rating count (horizons projected from the rating growth instead of assumed), shows real
   against estimated rank per phrase and flags where they differ enough to matter: the validation
   of the reach assumption. Before launch those sections say they are empty and why. Optionally run
   `discover` again: after launch it also asks Astro for suggestions for the app itself.
6. **Native-speaker pass** on any CHANGE candidate the optimizer produced (it hasn't been read yet).
   Score your natural variants in the same run with `recheck.py … --set "label|title|subtitle|kw"`,
   so they are compared on the same options and horizons. Only a vetted set can be recommended.
7. **Report:** rebuild the page with `report.py <workspace>` after any rerun, publish it, and add only
   what it can't know (`references/doc-structure.md`). After the owner adopts a change: `listings.py adopt <workspace>
   --report <recheck .json> --pick <label> [--alternatives …]`, then `--write` after their yes. It
   refuses optimizer sets nobody has read, sets that break a store rule, and reports made for another
   live set. A KEEP changes nothing.

## Relevance tags: the one judgement step

| Tag | Weight | Meaning |
|---|---|---|
| H | 1.0 | The app does exactly this. |
| M | 0.5 | A real feature, but the searcher's intent only partly matches (e.g. "plant doctor" for an app with care guides but no diagnosis). |
| L | 0.15 | An intent the app barely serves (generic words like "money", "finance", "habit tracker" for a budgeting app). |
| X | 0 | Wrong intent: never target (another kind of app behind the same words, such as dating apps for a phrase with "couples"; banking, loans, competitor brands, "free" for a paid app). |

- **Tag the searcher's intent in that market, not the words.** When unsure, open the phrase's own
  top 10 (`cache/<store>/serp/<phrase>.json`): if the top 10 is cash-back or relationship apps, the
  intent is not the app's, whatever the words say.
- **Single-word gotcha.** A single word in the keyword field is searched on its own too. One
  budgeting app's single words ("money", "track", "tracking", "invoice", "goals", French "argent") were tagged by the
  phrases they came from, but their own top 10s were survey, parcel-tracking, invoicing and football
  apps. Check every single-word target's own top 10 before trusting its tag: `aso_engine.py singles`.
- **Cross-listing gotcha.** The engine scores each listing alone, but a storefront can search two
  of the app's listings. Scored alone, one app's fr-CA listing claimed 238 taps a day; next to en-CA
  it added 62. Whenever a store searches two listings, score the second by what it adds (`crosslisting.py`).
- **Niche words only where the data supports them.** Audience words (who the app is for) go into
  metadata only if their phrases measure above popularity 5 in that store; otherwise the angle
  belongs in screenshots. Every scored set carries a note when a visible word fails this. (For one app, every phrase naming its audience
  measured 5 in its English and German stores.)
- Be strict and consistent; one wrong tag on a big phrase moves results more than any constant.

## The native-speaker pass

The optimizer knows numbers, not language. For every market you are the native speaker: reject
titles and subtitles that a local wouldn't write, that stack keywords unnaturally, or that promise a
feature the app lacks (the visible fields promise only real features; a known partial fit must be
written down as an exception). Build natural alternatives from the top phrases and score them with
`--set`. Write a short note per option; those notes become the top-10 table.

## The review pass

Before reporting a new strategy, independent reviewers check every pick in parallel: one agent per
language (English stores together), each with `references/review-brief.md` filled in. They run on
cached data only (`--offline --out <their scratch>`), so they can't collide on Astro and can't
change the workspace. They check cross-listings, visible text, keyword-field hygiene and
single-word tags, and return KEEP or CHANGE with numbers. Merge their findings yourself; apply the
10% rule.

## Apple's rules (summary)

Limits 30/30/100; no competitor brands or app names (Guideline 2.3.7); no "free" or prices for a
paid app; keyword field comma-separated without spaces, no stop words, no word already in the
title or subtitle, no repeats, no English singular/plural twins; brand visible in the first ~26
characters; separators count as spaces. Details and sources: `references/apple-rules.md`. `lint`
checks these on every scored set: a breach keeps a set out of top-10 tables and recheck verdicts,
and a scorecard lists it after every clean set, with its lint line; softer points (category words,
non-English plural pairs where one form earns nothing) are notes, never disqualifiers.

## How far to trust the numbers

Good for comparing options on the same data, not for forecasting installs. The traffic and
tap-share curves come from 2018–19 public studies and Apple has added ad slots since; field weights
and rating horizons are assumptions the gain averages over; market size is a proxy; tags are
judgement. The report's score is a fixed scale from taps a day, so it compares across dates and
markets; the optimizer's Robust is relative to one run, so compare it within a table only.
`references/method.md` §8.

## Talking to the owner

- **The report page is what the owner decides from** (`report.py`; `references/doc-structure.md`). Per
  market: the title, subtitle and keywords to use, and why: each keyword's popularity, difficulty and
  our score, the contenders for each field, the best combinations. Tables and bars before sentences;
  text only for the verdict, a decision, or a warning that changes how a number reads.
- **Astro's words and plain ones.** Score, fit, "read by a native speaker", "breaks a store rule",
  "jumped from near zero": never Robust, vetted, lint or catch-up in anything the owner reads (the
  table in `doc-structure.md`).
- **Recommend explicitly** every time you present options, and say why in one line. One decision at
  a time.
- **A ranked list per market** so the owner can apply their own judgement; ★ marks the listing in use;
  an option that brings less than 10% more taps a day than the listing in use is a tie, and ties stay
  with the listing in use.
- **Titles keywords first, brand last** (`Plant Care App - Brand`): the default, configurable in the
  app profile.
- **Visible fields promise only real features.** Niche audience words only where the data supports
  them.
- Chat gets one line and the link to the page. With no artifact tool in the session, give the file
  path and the overview table `report.py` prints.

## Files

| Path | What |
|---|---|
| `scripts/aso_engine.py` | The engine: `ping`, `measure`, `serp`, `expand`, `discover`, `real`, `annotate`, `untagged`, `singles`, `scale`, `optimize`, `score`, and `astro <tool> '<json>'` (one locked call); `--workspace`, `--offline`, `--fresh`/`--force-fresh`, `--app-id`, `--platform`, `--out`, `--horizons`, `--overrides`. |
| `scripts/crosslisting.py` | Scores one listing next to another listing searched in the same storefront (A, B, decision score by `--rule`), optional candidate search. |
| `scripts/recheck.py` | One listing on one date's data: verdict by the 10% rule, the keyword tables, the best combinations, then the details behind them; `--compare` adds the comparison with earlier data. Never calls Astro. |
| `scripts/report.py` | The page the owner decides from: every market's newest recheck in one HTML file (`assets/report-template.html`). |
| `scripts/listings.py` | `init` a workspace, `import` listings.json from a table, record a `cross`-listing, `adopt` the owner's pick from a recheck report. Shows every change; writes with `--write`. |
| `scripts/writeup.py` | The numbers of `results/<locale>.md` from the scorecard; you add the notes. |
| `scripts/consolidate.py` | Rescores every vetted pair of each market on the final engine. |
| `scripts/top10.py` | Top-10 table per market for the doc. |
| `scripts/astro.sh` | Raw Astro call (`astro.sh <tool> '<json>'`), used by the engine; one call at a time. |
| `scripts/model.json` | Model constants with their sources. Copied into each workspace. |
| `assets/app-profile.md`, `assets/market-template.json`, `assets/listings.example.json` | Templates. |
| `references/method.md` | The scoring model, sources, the fixed score, the gain and the 10% rule, Robust, thresholds, trust. |
| `references/runbook.md` | Per-market commands for both modes; the per-market write-up. |
| `references/workspace.md` | Workspace layout, what writes where, `listings.json` schema, old workspaces. |
| `references/apple-rules.md` | Apple's limits and rules with sources; Google Play note. |
| `references/astro.md` | Astro setup, limits, forbidden tools, incidents, freshness. |
| `references/review-brief.md` | Template brief for the parallel reviewers. |
| `references/doc-structure.md` | The report page, how to deliver it, the words to use with the owner. |
| `evals/evals.json` | Two test prompts, both runnable without Astro. |
| `tests/` | Offline tests of the scripts on a synthetic workspace (`python3 -m pytest tests`). |
