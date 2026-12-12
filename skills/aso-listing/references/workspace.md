# The workspace

One folder per app (e.g. `~/Documents/marketing/<app>-aso/`) holds everything behind its listings,
so any market can be rerun, audited or rechecked months later. The engine resolves every path from
the workspace (`--workspace`, default: the market file's folder), never from the skill.

## Layout

```
<app>-aso/
  app-profile.md                 what the app does and doesn't do (assets/app-profile.md)
  listings.json                  the live listing per locale: the source of truth for rechecks
  model.json                     the model constants the decisions used (copied from the skill once)
  <locale>.json                  one market file per listing x storefront (assets/market-template.json)
  scorecard_<store>_<locale>.md|json   optimizer output
  results/<locale>.md            native-speaker write-ups (top-10 notes feed top10.py)
  consolidated/<locale>.json     every vetted pair rescored on one engine
  crosslisting/                  cross-listing scorecards
  cache/<store>/pops.json        Astro popularity + difficulty, every tracked phrase
  cache/<store>/serp/*.json      live top 10 per phrase
  cache/<store>/refreshed.json   written by --fresh: {date, id, status refreshing|done, snapshot, baseline}
  cache/<store>/real/            from `real`: competitors.json (leaders' rating history); after launch
                                 ratings.json (ours) and perf.json (our real rank per phrase)
  discover/<store>_<locale>.json phrases `discover` found, with their source and flags
  cache/<store>/suspects.json    new phrases read at the floor that look common: re-measure before trusting
  astro-calls.log                every Astro call: time, tool, outcome
  cache/<store>.refresh/         staging while --fresh measures (removed or swapped in)
  history/<data date>/<store>/   earlier caches, kept by --fresh (never overwritten)
  rechecks/<date>/               recheck reports per listing (.md + .json, never overwritten) and
                                 report.html, the page for all markets (rebuilt by report.py)
  pop_overrides.json             optional: {"<store>": {"<phrase>": [pop, diff, "why"]}} (see astro.md)
  reports/                       Markdown reports, only when no Claude Docs tool is available
```

What writes where: `measure`, `serp`, `expand` and `--fresh` write `cache/` and `history/` (all JSON
written via a temp file and a rename, so an interrupted run never leaves half a file);
`optimize` writes scorecards (or `--out`); `consolidate.py` writes `consolidated/`; `recheck.py` and `report.py`
write `rechecks/<date>/` (or `--out`); `listings.py` writes `listings.json` (and, for `init`, the
workspace's first files), only with `--write`; `score`, `untagged` and anything run with `--offline` and
`--out` elsewhere write nothing in the workspace. Review agents always run `--offline` with `--out`
pointing at their own scratch folder.

## listings.json

```json
{
 "app": "Leafkeep", "brand": "Leafkeep", "platform": "iOS",
 "astro_app_id": "100",            // placeholder app in Astro before launch
 "app_store_id": null,             // the real App Store ID after launch (then used as the Astro id)
 "launched": null,                 // yyyy-mm-dd after launch
 "strategy_doc": "<link>",
 "listings": {
  "<locale>": {
   "market_files": ["us.json"],    // market files scored for this listing (one per storefront with data)
   "storefronts": ["us"],          // every storefront it serves, data or not
   "title": "…", "subtitle": "…", "keywords": "a,b,c",
   "decided": "2026-09-28",
   "data_date": "2026-09-28",      // date of the data it was decided on (refreshed.json date, or file date)
   "data_refresh_ids": {"us": "2026-11-12T14:03:22"},  // refreshed.json `id` per store, when the cache has one
   "data_fingerprint": "9f2c41d07ab3e658",            // hash of the tags and popularity the decision was scored on
   "scores_at_decision": {"date": "…", "score": 76,       // fixed score of the primary-horizon taps
                          "taps_per_day": {"launch": 153, "6 months": 197, "12 months": 337}},
   "alternatives": [{"label": "v1", "title": "…", "subtitle": "…", "keywords": "…",
                     "gain_at_decision_pct": -1.2}],       // vetted runners-up and their gain over the pick then
   "cross": {"with": "fr-CA", "market_file": "fr-CA.json", "role": "primary|secondary",
             "rule": "AB|B", "tags": {"phrase": "H"}},   // only when the store searches another listing
   "notes": "one line on why"
  }
 },
 "rating_horizons": {"us": {"now": 140, "6 months": 600, "12 months": 2000}}  // after launch only
}
```

(Comments are for this page only; the file is plain JSON. `assets/listings.example.json` is a
valid copy.)

Every recheck stands on its own date's data. By default it reads `listings.json` for the live
listing, its rule, the runners-up the owner passed over, and whether today's cache is the data the
listing was decided on (a keep); it opens no earlier snapshot (at most the `refreshed.json` markers under
`history/`, to find which data the decision was made on, never the data itself). `recheck.py --compare` (on request)
also compares with the data the listing was decided on, found through the fields below.

Which fields a recheck needs:

| Field | Needed | If missing |
|---|---|---|
| listing key (locale), `title`, `subtitle`, `keywords` | required | the recheck stops (or pass `--live`) |
| `cross.with`, `cross.market_file`, `cross.rule` | required when `cross` is present | the recheck stops rather than guess the rule |
| `decided`, `data_date`, `data_refresh_ids` | recommended | no "decided on this same data" keep; with `--compare`, the comparison falls back to the marker's `baseline`, then to no snapshot |
| `storefronts`, `market_files` | recommended | used by people and reports; the recheck reads the market file you pass |
| `scores_at_decision` | optional | the "at decision" line (`--compare` only) is left out; an old one with `robust` / `decision` is shown as on the old relative scale |
| `alternatives` | optional | only the live set and optimizer sets are compared |
| `gain_at_decision_pct` (per alternative) | optional | the alternative needs the plain 10% |
| `margin_at_decision` (per alternative, old) | ignored | relative points from the old rule: the alternative needs the plain 10%, and the Details ask to re-record it with `adopt` |
| `astro_app_id`, `app_store_id`, `launched`, `rating_horizons`, `strategy_doc`, `notes` | optional | pass `--app-id` / `--horizons`; nothing else depends on them |

- `cross.role`: `primary` when this listing's market file is the storefront's own (en-CA in
  Canada), `secondary` when the other one is (fr-CA in Canada: its `market_file` is `ca.json`).
- `cross.rule` (required): `AB` = mean of alone and together; `B` = together only (use when the
  pairing is well supported and this listing never stands alone in that store). A recheck stops if
  it is missing rather than guess: the two rules can give opposite verdicts.
- `data_date` and `data_refresh_ids`: set both with every decision, from `cache/<store>/refreshed.json`
  (`date`, `id`) of the data the set was chosen on. After the next `--fresh` that data moves to
  `history/…/<store>/` with its `refreshed.json`, and every recheck finds it by `id`, however many
  refreshes follow (two refreshes on one day make `data_date` alone ambiguous). A cache from before
  the skill has no marker: then `data_date` alone. Without either, a `--compare` recheck uses
  the marker's `baseline` (the first snapshot since the decision).
- `data_fingerprint`: written by `listings.py adopt` from the recheck report, never by hand: a short hash of every
  tagged phrase with its tag, popularity and difficulty (for a paired listing, the pair's tags too). The refresh id
  survives `measure --repop`, a retag and new phrases; with a fingerprint the "decided on this same data" keep also
  needs the hash to match, so those get a real verdict. An entry without it keeps the id-or-date check alone.
- `scores_at_decision`: `{date, score, taps_per_day}` (plus `taps_per_day_basis` for a listing judged
  with the other listing searched). `score` is the fixed score (every 10 points is twice the taps a
  day) of the primary-horizon taps, so it compares with any later report.
- `gain_at_decision_pct`: how many percent more (or fewer, negative) taps a day the runner-up brought
  than the pick when it was decided. If it was 10% or more and the owner kept the pick on judgement, a
  recheck asks for that gain plus 10 before it suggests a change. The gain is matched by title +
  subtitle, so the same visible text with another keyword field can't bypass it (by all three fields
  when the title and subtitle are the live ones). `margin_at_decision`, from the old relative-points
  rule, is no longer written or used.
- `alternatives`: only sets a native speaker has read. The recheck rescores them next to the
  optimizer's sets, so a vetted runner-up can win a recheck without a new language pass. A set also
  counts as read when `results/<locale>.md` holds a note for its title and subtitle, whoever
  proposed it; the note shows next to it on the report page.
- Update `listings.json` only after the owner decides, in the same step as the report, and update
  every decision field together, or the next recheck measures from the old decision. Never by hand:
  `listings.py import` (titles from a table), `listings.py cross` (cross-listings), `listings.py adopt`
  (every decision field from a recheck report; runbook R6).

## A workspace from before the skill

A folder built by an earlier copy of the engine works as a workspace if it holds market files,
`model.json` and `cache/<store>/` where the engine expects them (scorecards, `results/` and
`consolidated/` too, if any). Point `--workspace` at it. Offline commands with `--out` elsewhere read
it without writing anything. What a real recheck there changes, and nothing else:

- `--fresh` moves `cache/<store>/` to `history/<data date>/<store>/` and puts a fresh cache (with
  `refreshed.json`) in its place. That is a move inside the workspace, not an edit of the old data.
- `recheck.py` writes `rechecks/<date>/`. It reads the data in `history/` only with `--compare`; a default run may
  open the `refreshed.json` markers there to find the decision's data, never the data itself.
- A new `listings.json`, which such a folder lacks. Build it with `listings.py import` from the table
  of final listings in the app's strategy doc (the doc is the source of truth, not older notes), with
  `--decided` and `--data-date` set to the decision day; record cross-listings with `listings.py
  cross`, using the rule and pair tags chosen at that review. Have the owner check it before the first
  recheck. Then record what the owner passed over: run `recheck.py` once per listing on the decision
  data and `listings.py adopt … --pick live --rebaseline`. It stores every read option that brought
  10%+ more taps a day than the chosen listing with its gain, so a later recheck suggests it only if
  it gains another 10 points, instead of reopening a settled choice at the first refresh.

The app profile may live elsewhere in such a folder (e.g. a section of an old runbook): read it there.
Market files from before `discover` need two keys: `"category_id"` (Apple genre id, for Astro's
most-searched list) and `"platform": "iphone"`. Adding them is an edit to the owner's files: ask first,
or run `discover --no-most-searched` (and rely on the iPhone default) until then.

Hand-corrected popularity (phrases Astro stored wrongly) baked into an old cache comes back as Astro's
own value after a refresh, which shows up as a fake drop. Keep the corrections in a store-keyed
`pop_overrides.json` (`{"<store>": {"<phrase>": [pop, diff, "why"]}}`) and pass it with `--overrides`:
those phrases are then listed as held at override values and show no drift either way.
