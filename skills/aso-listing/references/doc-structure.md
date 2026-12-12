# The report

The owner decides from one page, built by code: `python3 $S/report.py $W` writes
`$W/rechecks/<date>/report.html` from the newest recheck of every listing. A completed refresh builds it
by itself. The page is the deliverable for both modes; you add judgement around it, never a rewrite of it.

## Contents

- [What the page shows](#what-the-page-shows)
- [Delivering it](#delivering-it)
- [The words to use](#the-words-to-use)
- [New strategy](#new-strategy)
- [Recheck](#recheck)

## What the page shows

A market selector, then for the chosen market:

1. **Verdict**, one line, and the next step: Keep ("the best other option would bring 4.2% more taps a
   day; a change needs 10% or more") · Change suggested ("… would bring 37.4% more taps a day (236 to
   443; score 79 to 88)"; for a keyword-field-only change: "keep the title and subtitle and update the
   keyword field (+a, +b; −c): …") · Possible change (an optimizer set nobody has read yet) · Keep for
   now (only with `--compare`: the lead rests on keywords Astro was probably still measuring).
2. **What to put in the store**: title, subtitle and keyword field in use, with character counts, and
   the suggested set beside it when there is one. Estimated taps a day and the score.
3. **Keywords this listing covers**: keyword, where it sits (title, subtitle, keyword field),
   popularity and difficulty as Astro's bars, fit, our rank, taps a day, our score. ◇ marks an open
   keyword: its top 10 holds almost no rated apps, a sign that few people download from this search,
   so its demand is unproven. Its taps a day and score already count it at 10% of its estimate
   (`method.md` §2). With `--compare`, ⚠ marks a keyword that jumped from near zero since the
   earlier data (probably measured late). With a suggested set, the same table for that set follows.
4. **Contenders for the title** and **for the subtitle**: the best keywords for each field scored
   alone ("Taps in title" / "Taps it adds", then Score), ★ on the ones in use. They explain the
   choice; they don't make it.
5. **Left out, and why**: the best keywords the listing doesn't cover, with their taps in the title,
   score and reason.
6. **Best combinations**: title and subtitle pairs scored together: ★ in use, → suggested | Title |
   Subtitle | Score | Taps a day | Gain vs in use | (Gain without the ⚠ jumps, `--compare` only) |
   (Taps a day at full estimate, when a ◇ keyword changes a combination's taps) | Note, the native-speaker note from `results/<locale>.md`, or "Same title
   and subtitle. Keyword field: +a, +b; −c" for a keyword-field-only change. Sorted by gain. This
   table decides, because a title and subtitle share words and space. It holds the listing in use,
   every set someone has read, and the best optimizer sets (at most two per title). Score, taps a day
   and gain count ◇ keywords at 10%, so the top row is the one to pick. "Taps a day at full estimate"
   shows the same with ◇ keywords counted in full: a lead that shows only there is a bet on unproven
   demand. If half or more of a suggested set's gain still rests on ◇ keywords, the verdict line says so.

**Score** is one fixed scale from taps a day: every 10 points is twice the taps, 100 is about 1,000 or
more (`method.md` §4). It never depends on what else is in the report, so a keyword's or a listing's
score compares across dates and markets. **Gain vs in use** is how many percent more (or fewer) taps a
day an option brings than the listing in use, averaged over the model's assumptions; a change needs
**10% or more**, and anything less stays with the listing in use.

With several markets, an "All markets" table comes first (Market, Verdict, Title, Subtitle, Score,
Taps a day, Data), markets that need action on top.

**One report per date, each independent.** It says what to use on that date's data and compares
nothing with earlier data or earlier reports: the default recheck opens no snapshot. Comparison is
available on request (`recheck.py --compare`); it adds the drift sections to the details, the ⚠ marks,
the "Gain without the ⚠ jumps" column and the "Keep for now" verdict.

Every number comes from the recheck `.json`. A recheck's `.md` holds the same tables as plain Markdown,
then "Details: how the verdict was reached" (data checks, real ranks, ratings, competitors, new keyword
ideas, every set compared with its gain, the bar it needs and its score; drift and the scale check only
with `--compare`): that part is for you, not for the owner.

## Delivering it

- **With an artifact tool in the session**: publish `report.html` as it is (it is one self-contained
  page; it starts private to the owner) and give the link. Republish to the same artifact after each
  snapshot.
- **Without one**: give the file path, and paste the overview table `report.py` prints.
- **The strategy doc** (a Claude Doc named "<App> ASO Strategy"), when the owner keeps one: add a dated
  tab holding the link to the page, the overview table, and only what the page can't know (below).
  Never copy the page's tables into prose, and never rewrite earlier tabs: they are the record.
- Chat gets one line and the link.

What you add, each only when there is something to say:

- **Decisions for the owner**, one at a time, with a recommendation and its reason in one line.
- **For a suggested change**: how the new title and subtitle read to a native speaker, and the cost of
  changing (a release; ranking history restarts for the changed words). Label it as judgement.
- **Product changes since the last report**: features shipped or dropped and the tags they moved.
- **Anything the recheck could not measure**, in one line (a refresh not finished; with `--compare`,
  popularity not refreshed or no earlier data).

## The words to use

The owner reads Astro every day: use its words, and the page's. In anything the owner reads:

| Say | Not |
|---|---|
| Score, our score (fixed scale) | Robust, decision score |
| Gain vs in use; "X% more taps a day"; a change needs 10% or more | margin, points, decision points |
| Fit: High, Medium, Low | relevance tag H / M / L |
| read by a native speaker; made by the optimizer | vetted; unvetted |
| breaks a store rule | lint |
| jumped from near zero; probably measured late | catch-up, scale check, sensitivity |
| Keep, Change suggested, Possible change, Keep for now | KEEP (safe), CHANGE candidate, verdict_held |
| best combinations | sets, options (current data) |
| top 10 (of a search) | SERP |

Tables and bars before sentences. A sentence is for the verdict, a decision, or a warning that changes
how a number should be read. No paragraph that repeats a table.

## New strategy

The same page presents a new strategy. Once every market has a native-speaker-vetted recommendation:

1. `listings.py import` the recommended set per listing (no `--decided` yet: nothing is decided).
2. `recheck.py <market> --set "<label>|…"` per listing, with each vetted runner-up as `--set`, so "Best
   combinations" holds the ranked options and their notes.
3. `report.py`, publish, and bring the owner the link with the decisions that are theirs (a
   partial-fit keyword that needs a feature, a niche word with no search volume, a trademark question).

After the owner picks, `listings.py adopt` records it (runbook R6). If the owner keeps a strategy doc,
its first tab holds: the link, the picks table, the decisions, half a page on how the scoring works
(`method.md`: the unit, the four factors, the fixed score, the gain and the 10% rule, cross-listing), how far to
trust the numbers (`method.md` §8), and where things are (workspace path, `listings.json`).

## Recheck

A completed refresh already rechecked every listing of its store and rebuilt the page. Then:

1. Read each `.md`'s Details: act on what they flag before the owner sees the page (an unfinished
   refresh → rerun `serp`; a runner-up recorded on the old scale → re-record it with `adopt`). Only
   when the owner asks how things moved: rerun with `--compare` (popularity not refreshed → have Astro
   update and `measure --repop`).
2. For every "Possible change": read the set as a native speaker, write natural variants, rerun
   `recheck.py … --set`, rebuild with `report.py`. Only a set someone has read can be suggested.
3. Publish the page and add the dated tab or message as above.
4. After the owner decides: `listings.py adopt`, all decision fields together (runbook R6).
