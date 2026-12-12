# Astro: access, tools, answer shapes and the rules behind them

Astro (tryastro.app) is a Mac app. Its local MCP server is the only data source: Apple's search
popularity and difficulty per phrase, live top 10s, competitor keyword extraction, keyword
suggestions, the store's most-searched list, and, once the app is live, its real ranks and ratings.

## Contents

1. [Access](#1-access)
2. [The tools](#2-the-tools)
3. [Answer shapes (observed 2026-11-12)](#3-answer-shapes-observed-2026-11-12)
4. [Limits and rules](#4-limits-and-rules)
5. [Writing to Astro (only after the user's yes)](#5-writing-to-astro-only-after-the-users-yes)
6. [Incidents](#6-incidents-all-fixed-in-the-engine-dont-undo-the-fixes)
7. [Freshness](#7-freshness)

## 1. Access

1. The user opens Astro and turns on the server: **Astro → Settings → MCP Server → Enable**
   (default port 8089, `http://127.0.0.1:8089/mcp`). It runs only while Astro is open, answers on
   localhost only, and has no CORS.
2. Check it, through the engine's lock:
   `python3 scripts/aso_engine.py ping <workspace>/<locale>.json --app-id <id> [--platform iphone]`.
   It prints the server's own tool list (a missing or renamed tool shows up here first) and how many
   phrases Astro tracks for that app and store. **Trust the server's tool list over Astro's docs**:
   the docs name a `search_rankings` tool the server doesn't have (it has `get_keyword_performance`).
3. Not answering: `lsof -i :8089` shows whether anything listens; ask the user to open Astro and
   enable the server. "App not found": `python3 scripts/aso_engine.py astro list_apps` and use the
   numeric id.
4. One-off lookups: `python3 scripts/aso_engine.py astro <tool> '<json args>'` makes one call
   through the lock and prints the answer (read-only tools; see §5 for writes).
5. Optional, read-only browsing: the user can register the server in Claude Code with
   `claude mcp add --transport http astro http://127.0.0.1:8089/mcp` (check with `claude mcp list`).
   Those native calls **bypass the engine's lock**, so use them only for single read-only lookups
   and never while an engine command runs. Anything that feeds the numbers goes through the engine.

**Platform.** Astro tracks the iPhone and the Mac version of an app separately, with different
ranks. This skill uses `iphone` unless told otherwise: `--platform` (`iphone`, `ipad`, `mac`,
`appletv`, `realityDevice`) or `"platform"` in the market file. Ratings are per store, not per
platform.

**App id.** Before launch, a placeholder "temporary app" (e.g. `"100"`; placeholders get small
numbers) holds the tracked phrases. After launch, the real App Store id (9–10 digits) replaces it;
the engine treats an id of 6+ digits as launched. Record it in `listings.json` (`astro_app_id`,
then `app_store_id`) or pass `--app-id`.

## 2. The tools

The server lists 14 tools. How this skill uses each:

| Tool | Class | Used by | What for |
|---|---|---|---|
| `get_app_keywords` | read | `measure`, `ping` | popularity, difficulty, rank and tags of every phrase tracked for the app in a store |
| `search_app_store` | read | `serp` | live top 10 for a phrase (default 50, max 100 results; the engine keeps 10) |
| `extract_competitors_keywords` | read | `expand` | phrase ideas from apps ranking for a **tracked** phrase; only popularity > 5; ~15 s a call |
| `get_keyword_suggestions` | read | `discover` | suggested phrases for an app id: our app after launch, leading competitors any time |
| `get_most_searched_keywords` | read | `discover` | the store's most searched phrases, by category, 100 per page |
| `get_keyword_performance` | read | `real` | our real rank per phrase, change, history, trend (launched app) |
| `get_app_ratings` | read | `real` | real rating counts per store with history (our app; tracked competitors) |
| `list_apps` | read | `real`, lookups | tracked apps, their ids, stores and keyword counts |
| `add_keywords` | write (routine) | `measure`, `expand`, `discover` | start tracking phrases (100 per call): the normal way phrases get measured |
| `add_app` | write | user's yes only | create the placeholder (`temporary: true`) or add the real app after launch |
| `set_keyword_tag`, `set_keyword_note`, `manage_tag` | write | `annotate`, user's yes only | show the decision inside Astro |
| `remove_keywords` | **forbidden** | never | destructive; the user does it in Astro if ever needed |

`manage_tag` with `"action": "list"` is a read.

## 3. Answer shapes (observed 2026-11-12)

What the engine relies on. If an answer stops matching, the engine's validation rejects it (it never
caches a malformed answer): compare with a one-off `astro` call and update the engine.

- **tools/list** → 14 tool names (`astro.sh --list` prints them as a JSON list).
- **list_apps** → `[{appId, name, developer, platform, keywordCount, stores[], lastUpdate?}]`;
  placeholders have small ids, an empty developer and no `lastUpdate`.
- **get_app_keywords** → `{app, appId, platform, store, total, otherPlatforms[], keywords:
  [{keyword, popularity, difficulty, appsCount, currentRanking, previousRanking, rankingChange,
  lastUpdate, store, tags[]?}]}`. `currentRanking` 1000 = not ranked. `lastUpdate` is the app's last
  rank check, **not** the popularity date: in one app's US data every phrase said the same day
  while 365 of 624 popularity values had changed since the cache two months earlier.
- **get_keyword_performance** → a list, one row per matching keyword × app × platform:
  `{app, keyword, store, platform, popularity, difficulty, currentRanking, previousRanking,
  lastUpdate}` plus, for an app with rank data and `includeHistory`/`includeStatistics`,
  `history: [{date, ranking}]` (oldest first; 1000 = out of the charts), `avgRanking`, `minRanking`,
  `maxRanking`, `trend` (improving/stable/declining), `volatility`. The keyword filter is a
  **partial** match ("budget planner" also returns "[budget planner]" and "monthly budget planner"):
  the engine keeps the exact phrase only. A placeholder's rows have rank 1000 and no history.
- **get_app_ratings** → `[{app, appId, store, country, currentCount, currentRating, lastUpdate,
  history: [{date, ratingCount, averageRating}]}]`, history newest first. `[]` for a placeholder or
  an app Astro doesn't track.
- **get_keyword_suggestions** → `[{text, popularity, difficulty, appsCount, store}]`. `[]` for a
  placeholder: pass a real id (ours after launch, or a competitor's, which works untracked). Brands
  appear (e.g. "toshl"): tag them X or ban them.
- **get_most_searched_keywords** → `{store, page, totalPages, category?, keywords: [{text,
  popularity, genre, store}]}`. `category` takes Apple's genre id (Finance `6015`, as the market
  file's `category_id`); the top of most categories is brand names.
- **search_app_store** → `{keyword, store, platform, totalResults, apps: [{ranking, appStoreId, name,
  subtitle, developer, ratingCount, averageRating, genre, bundleId, iconUrl}]}`. With a placeholder
  `appId` no "our rank" field comes back; real ranks come from `get_keyword_performance`.
- **manage_tag** `{"action": "list"}` → `[{name, color, keywordsCount}]`.
- **Tool errors** come back as an MCP error result; `astro.sh` turns them into
  `{"error": …, "tool_error": true}` and the engine stops at once (no retries) unless it is a rate
  limit (429).

## 4. Limits and rules

- **60 requests a minute per client** (over that, 429). The engine spaces calls at least 1.15 s
  apart and backs off on 429.
- **Never call Astro in parallel**, not even from two agents or two terminals. Always go through the
  engine: it holds a machine-wide lock (`~/.cache/aso-listing/astro.lock`, override with
  `ASO_ASTRO_LOCK`) for the whole call. Parallel work (reviews, native-speaker passes) runs on cached
  data with `--offline`. A registered `astro` MCP in Claude Code bypasses the lock (§1.5).
- **Don't run an older copy of the engine alongside this one.** A copy kept in a workspace may lock a
  different file, and then the two can call Astro at the same time.
- **Competitor extraction takes up to ~15 s a call** and needs the phrase already tracked. `expand`
  runs it only on the most searched targets (`model.json → extract_top`, 15).
- **Every call is logged** to `<workspace>/astro-calls.log` (time, tool, ok / retried / error, how
  long) and each command prints its total on exit, so the 60-a-minute budget can be audited.
  One-off `astro` calls log to `~/.cache/aso-listing/astro-calls.log`.
- A first full market costs a few hundred calls (measure, discover, two expand rounds, top 10s):
  budget 20–40 minutes per market and run markets one after another. `real` costs one call per
  target phrase plus a few.

## 5. Writing to Astro (only after the user's yes)

Writes change the user's Astro data, which other projects share (one Astro
often tracks several apps). Apart from routine `add_keywords` inside `measure`/`expand`/`discover`, every write
needs the user's explicit yes in chat, to that exact action:

- **Create the placeholder** instead of sending the user to Astro's UI: show the call, get a yes,
  then `python3 scripts/aso_engine.py astro add_app '{"temporary": true, "name": "<App> (temp)",
  "platform": "iphone"}' --confirmed`. After launch, the real app:
  `'{"appStoreId": "<id>", "platform": "iphone", "store": "us"}'`. Read the new id from the answer
  (or `list_apps`) and record it in `listings.json`.
- **Show the decision inside Astro** (optional): `aso_engine.py annotate <market>` prints the plan
  (create the tag "<Brand> live" if missing, tag every tracked phrase the live listing matches,
  and with `--notes` write each phrase's relevance tag and field as a note). It makes no write
  until it is rerun with `--confirmed` after the user's yes.
- `astro <write tool>` refuses without `--confirmed`, and never retries a write (a retry could run
  it twice). `remove_keywords` is refused outright.

## 6. Incidents (all fixed in the engine; don't undo the fixes)

1. **Rate-limit answers cached as data.** Early runs cached `{"error": …}` as an empty top 10,
  which made those phrases look easy. Now errors are retried with back-off and never cached; an
  empty cached list is refetched.
2. **Cross-wired answers.** When calls overlapped, Astro's server handed answers to the wrong caller
  (a UK search got a Japanese reply). Now the lock covers the whole call and every answer must echo
  the keyword and store that were asked.
3. **Decomposed Korean and Japanese text.** An accent-stripper decomposed Hangul into jamo and kana
  (プ → フ), so wrong strings were measured and stored at popularity 5. Now only Latin letters lose
  accents. Phrases stored wrongly stay wrong in Astro; correct values go into a store-keyed
  `pop_overrides.json` (`{"kr": {"가계부": [84, 37, "why"]}}`), applied in memory to the current
  data and to snapshots alike. Overridden phrases can't show drift; every recheck lists them.
4. **One word at a time.** The keyword filler added single words, so it missed two-word phrases.
  It now adds whole phrases, then spends leftover characters on relevant unmeasured words.

## 7. Freshness

**Popularity read right after `add_keywords` can be under-read.** Astro finishes measuring new phrases
late: one app's first reads put common phrases at 5–9 that Astro later put at 41–49, while difficulty
never moved (method.md §7). `measure` therefore waits 20 s before reading back, flags new phrases still
at the floor that look common (difficulty 40+: in one app's data those later jumped 52% of the time, against 18% below 40) in
`cache/<store>/suspects.json`, and asks for a later `measure --repop`. A floor value for a common
phrase is a reason to re-measure, not a fact. Unchanged difficulty across a refresh hints that the
refresh was partial.


`get_app_keywords` returns Astro's current popularity, and Astro updates popularity on its own
schedule; its per-phrase `lastUpdate` is the rank check, not the popularity date (§3). So freshness
is judged by comparing with the snapshot: if every shared phrase kept its value, the recheck says
"popularity not refreshed"; let Astro update (open the app's keyword list for that store), then
`aso_engine.py measure <market> --repop`. Top 10s are always fetched live.
