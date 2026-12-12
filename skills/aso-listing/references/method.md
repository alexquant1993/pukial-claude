# The scoring method

How the engine turns Astro data into one comparable number per listing option, where each constant
comes from, and how far to trust the result.

## Contents

1. [The unit: estimated search taps a day](#1-the-unit-estimated-search-taps-a-day)
2. [The four factors and their sources](#2-the-four-factors-and-their-sources)
3. [Where a phrase matches](#3-where-a-phrase-matches)
4. [The score, the gain and Robust: averaging over what we had to assume](#4-the-score-the-gain-and-robust-averaging-over-what-we-had-to-assume)
5. [Cross-listing and the decision score](#5-cross-listing-and-the-decision-score)
6. [The 10% rule](#6-the-10-rule)
7. [Recheck thresholds](#7-recheck-thresholds)
8. [How far to trust the numbers](#8-how-far-to-trust-the-numbers)
9. [After launch](#9-after-launch)

## 1. The unit: estimated search taps a day

Every option (title + subtitle + keyword field) is scored as the number of App Store search taps a
day it should win, summed over every relevant phrase it can rank for:

```
value(phrase) = searches(popularity) × tap share at our reachable rank × relevance × field weight
                × 0.1 if the phrase is an open keyword (◇, §2)
```

Taps a day is a model unit, not a forecast. It is good for **comparing options on the same data**
("this subtitle wins about 16% more"), not for predicting installs.

## 2. The four factors and their sources

All constants live in `model.json` (copied into each workspace, so a later recheck uses the same
model the decision used).

| Factor | What it is | Source | Confidence |
|---|---|---|---|
| Searches | `254.44 × (e^(0.0615·pop) − e^(0.0615·5))` daily impressions from Apple's popularity score (5–100). Popularity 5 is Apple's "too small to measure" floor and is worth 0. | SplitMetrics × Phiture 2019 regression on 30,805 US Search Ads terms | Medium: real measured data, US-only, 2019. The exponential shape is the reliable part. |
| Tap share | Share of a phrase's taps by **predicted** rank: 6.5% (#1 to #3), 3.5% (#4, #5), 1.4% (#6 to #10), then 0.2% | Backtest of the reachable-rank rule, 2026-12-12: 675 top 10s in 11 storefronts, 9,755 app × phrase pairs (apps with the phrase in their name or subtitle). Each app's real rank was read on the SplitMetrics 2018 curve (28.4% at #1, 6.2%, 2.7%, 1.4%, then about 1%) and averaged by the rank the rule predicted. | Medium: measured, and stable across the 11 storefronts (#1 to #3 between 5.1% and 9.7%). An upper bound for a new app: every app tested had reached at least one top 10. The 2018 curve under it is one vendor's; the same source gives a median of 7.1% at #1 against its 28.4% average. |
| Open keyword (◇) | A phrase whose top 10's median app holds under 100 ratings counts at 10% of its value, whatever rank we would reach there | Judgement, the cautious end of a 10% to 50% range. Evidence: the apps ranking for such phrases gather ratings at 6% to 15% of the rate the modelled taps would produce. | Low: the right share is unknown until demand is measured (§8). |
| Reachable rank | We slot above every app in the phrase's live top 10 that has fewer ratings than we expect to hold | Judgement anchored on Incipia's top-10 study (ratings are the strongest public predictor; no hard minimum) | Low–medium: the main assumption, so the gain averages over it. |
| Relevance | H 1.0 · M 0.5 · L 0.15 · X 0 — how well the app serves the searcher's intent | The relevance tags in the market file (the only human judgement) | Judgement; kept strict by the tag rules in SKILL.md. |
| Field weight | Title 1.0 · subtitle 0.6 · assembled from several fields 0.3 | Assumption: no published numbers; title > subtitle > keyword field is the consensus ordering | Low, so the gain averages over four weightings. |

Rating horizons: the ratings the app is expected to hold at launch (20), 6 months (300) and 12 months
(2000) in the US, scaled per storefront by `market_scale` (median ratio of benchmark apps' ratings in
that country vs the US). The primary horizon (single-number scores) is 6 months.

## 3. Where a phrase matches

- **Title** or **subtitle**: the phrase's words sit next to each other in that field, in order
  ("plant app" is not in the title "Plant Care App": it counts as assembled).
- **Assembled (cross)**: every word appears somewhere across title, subtitle, keyword field and the
  category name (Apple indexes the primary category). Stop words in a phrase must be visible in the
  title or subtitle: Apple drops them from the keyword field.
- English plurals fold to the singular (Apple matches them). Japanese and Chinese have no word
  spaces, so phrases match as substrings.
- Separators (`-` `:` `&` `,`) count as spaces, never as double characters (RadASO experiment).

A phrase counts once, at the best field it reaches.

## 4. The score, the gain and Robust: averaging over what we had to assume

**The score the owner reads** is one fixed 0–100 scale from taps a day (`aso_engine.fixed_score`):
`0` below 1 tap a day, else `min(100, round(10 × log2(taps)))`. Every 10 points is twice the taps:
2 → 10, 32 → 50, 236 → 79, about 1,000 or more → 100. It never depends on the other options or
keywords in a report, so a keyword's score moves only when its own taps do, and scores compare across
dates and markets. Keywords are scored from their own taps a day at the primary horizon; a whole
listing from its total.

**The gain** decides between listings. Two inputs are assumptions: how many ratings the app will
hold, and how much Apple weights each field. So every option is scored under 12 scenarios (3 rating
horizons × 4 field weightings: 1/0.6/0.3, 1/0.8/0.5, 1/0.4/0.2, 1/1/1), and its gain vs the listing in
use is the geometric mean over those scenarios of its taps a day ÷ the live listing's, minus 1, in
percent. An option that wins only under one assumption gains little; one that leads everywhere gains
in every scenario. A scenario where the live listing earns 0 is skipped; if it earns 0 in all of
them, the option is not comparable (the recheck says so).

**Robust** is the optimizer's ranking within one run: each scenario normalised to the best option in
the run, then the mean (0–100). The scorecard (`optimize`), `consolidate.py`, `top10.py`,
`writeup.py` and `crosslisting.py` use it to rank candidates. It is relative to the options in that
run, so compare it within one table only, never across runs or markets, and never as the reason to
change a live listing: the recheck decides by gain, and the report shows the fixed score.

## 5. Cross-listing and the decision score

A storefront can search more than one of the app's localisations. Canada's pair (en-CA + fr-CA) is
the best supported; vendors also report the US indexing es-MX and most non-English stores indexing
en-GB (MobileAction; not Apple-documented). Scored alone, a second listing double-counts the
searches the first already wins: in one app's review, fr-CA scored alone claimed 238 taps a day but
added only 62 next to en-CA.

`crosslisting.py` scores an option two ways:

- **A**: the store searches only this listing (the plain engine view).
- **B**: it also searches the other, fixed listing; each phrase counts once, at the best field
  either listing gives it.

The listing's **rule** must be recorded per listing (`listings.json →
cross.rule`, `crosslisting.py --rule`), because the two rules can give opposite verdicts:

- `AB` = both views (24 scenarios: the gain averages over A's 12 and B's 12; `crosslisting.py`'s
  decision score is the mean of Robust under A and under B): the default for vendor-reported
  pairings, where it is unsure whether the store searches both listings.
- `B` = B only: for a listing that never stands alone in that store. A fr-CA
  listing is the usual case: judged by what it adds to en-CA, because Canada searches both. In one
  app's review, rule AB would have ranked the fr-CA pick it replaced 14 points higher.

A recheck applies the rule to the gain (A: totals of this listing alone; B: totals with the other
listing searched too; AB: both sets of scenarios); `crosslisting.py` applies it to Robust to rank
candidates within one run.

Tags: when both market files belong to the same store, both tag sets count and the storefront's own
listing wins on overlap. Otherwise only the storefront's own tags count, because the other file's
tags describe searchers in another country.

## 6. The 10% rule

Keep the current listing unless another option brings **10% or more** taps a day than it (its gain,
§4). Anything less is a tie, and ties stay with the current listing. A runner-up that the owner passed
over is recorded with its gain over the pick then (`gain_at_decision_pct`); if that was 10% or more,
it must reach that gain plus 10 before a recheck suggests it again. (An alternative recorded under the
old relative-points rule, `margin_at_decision`, can't be converted: it is ignored, needs the plain
10%, and the recheck asks to re-record it.) Reasons: the constants carry far more uncertainty than a
few percent, every change resets the ranking history Apple has built for the live metadata, and a
change costs a release. A change that only touches the hidden keyword field needs no native-speaker
read, but still needs the 10%.

## 7. Recheck thresholds

**One report per date, each independent.** By default a recheck judges the listing on that date's
data alone: the gain vs the listing in use against the 10% bar, the native-speaker requirement, the
open-keyword warning (below) and the runners-up the owner already passed over (their recorded gain is
the owner's decision, not a data comparison). It opens no earlier snapshot. The only look back it
makes is whether today's cache *is* the data the listing was decided on (`data_refresh_ids` /
`data_date` against the cache marker, and the recorded `data_fingerprint` of tags and popularity when the
entry has one): then it is a keep, because the owner chose with these numbers.
A refresh still in progress (top 10s incomplete) is noted in both modes.

- **Open keywords (◇).** A top 10 of apps with 0 to 80 ratings is evidence that the search sends few
  downloads (or is very new), wherever we would land in it: at #1 above the small apps, or at #5
  below a few large apps that rank there on general strength. The engine marks a keyword ◇
  when the median top-10 app has under 100 ratings, and counts it at 10%
  of its value everywhere: keyword tables, scores, gains, the optimizer and the verdict
  (`model.json → open_keyword`). The combinations table shows "Taps a day at full estimate" beside it,
  and the verdict line warns when half or more of a suggested set's gain still rests on ◇ keywords.
  A workspace `model.json` without `open_keyword` counts them in full, as before.

**With `--compare` (on request; `--snapshot` and `--since-last` imply it)** the recheck also compares
with earlier data, and these apply:

- **Popularity noise: 5 points** (the skill's default, `--noise`). A 5-point move changes estimated searches by about 36%
  (e^(0.0615·5) = 1.36). Smaller moves change totals too little to reorder options, and Apple's
  score is known to wobble by a few points between refreshes (judgement; Astro publishes no error
  bar). `--noise` changes it.
- **Floor crossings** are always reported: a phrase leaving popularity 5 becomes a target (it needs
  a tag check and a top 10); one falling to 5 stops counting.
- **Baseline**: drift is measured against the data the listing was decided on (`data_date` in
  `listings.json`, else the first snapshot since the decision, carried through later refreshes), not
  against the previous refresh, so many small refreshes can't hide a slow shift.
- **Stale popularity**: when every phrase both snapshots share has the same popularity, Astro's
  values were not refreshed; the recheck says so instead of reporting "no moves".
- **A floor value for a common phrase is suspect.** Astro finishes measuring newly added phrases
  late. In one budgeting app's US data, phrases read right after `add_keywords` sat at 5–9 and two months later
  jumped ("budget tracker" 7→41, "spending tracker" 9→49, "monthly budget" 9→44): 115 of the 327
  phrases at 9 or lower rose 5+, and 66 of the 69 rises of 20+ started there, while 169 of 219
  phrases at 31+ stayed within ±5 and difficulty changed on none of 624 (a hint the refresh itself
  was partial). So: `measure` waits after `add_keywords` and flags new phrases still at the floor
  that look common (difficulty 40+) in `suspects.json`; re-measure them
  (`measure --repop` later) before trusting them. With `--compare`, the recheck's **scale check** shows change by old
  value, the rank correlation and the floor jumps; when they look like catch-up it rescores with the
  jumped phrases held at their old values and reports both verdicts (in the live test the best option
  led live by +66% as measured but by +9% held). It calls a pattern catch-up only when 5+ phrases
  rose 20+ from 9 or lower, they are 10%+ of that band and 80%+ of all such rises, and 70%+ of the 31+
  band stayed within ±5; even then it says the rise may include real change. The headline gives one
  safe verdict: a change only when one set reaches the 10% bar under both readings;
  if they disagree, keep the live listing until a re-measure settles it.
- **Not in snapshot**: a target the snapshot never fetched a top 10 for (retagged, or tagged after
  `expand`) is scored 0 on the snapshot side and listed.
- **Top-10 movers** are reported for the live listing's best phrases and the store's best phrases:
  entrants, leavers, and competitors whose rating count crossed the count we expect to hold (that is
  what moves our reachable rank).

## 8. How far to trust the numbers

- Good for **ranking options on the same data**. Not a traffic or revenue forecast. The fixed score
  compares across dates and markets only as far as the model's taps a day do.
- **The reachable-rank rule is weak**: on apps already in a top 10 it names the exact rank 14% of the
  time (a random guess: 10%) and misses by 2.6 places on average. The tap share by predicted rank
  (§2) absorbs that error on average; it cannot say where one app will land on one phrase.
- **The searches curve is a ceiling.** The 2019 study fitted the highest impressions seen at each
  popularity, not a typical term, and Apple rescaled popularity in October 2025. The shape is what the
  model relies on; the level is unproven, most of all below popularity 35.
- **The title is scored only as a place for keywords.** Every searcher reads it, so a niche title can
  lower taps from every other search. The model cannot see that: weigh it before any retitle.
- **Nothing here is checked against a real tap before release.** Demand can be measured: Apple Ads on
  a pre-order (impressions ÷ impression share per exact-match phrase), or the same on the live app.
  A measured phrase should replace the 10% for open keywords.
- The 2018 tap-share study predates the ad slots Apple has added above organic results.
- Field weights and rating horizons are assumptions; the gain (and the optimizer's Robust) average over them.
- Market size is a proxy (benchmark apps' rating ratios), and is weakest where incumbents hold
  hundreds of thousands of ratings (Japan and Korea, for one budgeting app).
- Relevance tags are judgement. A wrong tag on a big phrase moves results more than any constant,
  which is why the tag rules and the review pass exist.
- Reports must say which numbers are engine output and which statements are judgement.

## 9. After launch

- Track the real app in Astro (the user adds it, or the skill does with `add_app` after their yes)
  and use its App Store ID as the app id. The placeholder app stops being needed.
- `aso_engine.py real` reads the real rating counts per storefront (`get_app_ratings`). They replace
  the assumed horizons: `now` = today's count (the primary horizon), 6 and 12 months projected from
  the growth over the last 14–90 days of history (model horizons, never below today's count, when
  there is less history). Precedence, in code and here: explicit `--horizons` (or `rating_horizons` in the
  market file) > real ratings from `real` > `listings.json → rating_horizons` > the model's assumption.
- It also reads the app's real rank per target phrase with history (`get_keyword_performance`). The
  recheck shows real against estimated rank, with the rank 7, 30 and 60 days ago, and flags phrases
  where the two differ enough to change the tap share 3-fold or more (read on the model's curve,
  which is by predicted rank: a coarse reading once the real rank is known). That is the first real
  evidence on the reach assumption; a pattern across many phrases (e.g. real ranks consistently
  worse than estimated) is a reason to revisit the model, not one phrase.
