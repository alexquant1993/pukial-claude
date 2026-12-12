# Harvest: real phrases with real sources

The writers compose from a **phrase bank**: everyday expressions people really use for the
job's moments (praise, a gentle nudge, saying no, a welcome, an apology for an error...), each
with evidence that real people say it. This is the step that most improves naturalness, because
the model stops inventing combinations and starts recombining real speech.

## Who and how much

- **Harvesters: Sonnet agents**, one per family of moments (for example praise and wins; habit and
  routine; deciding not to buy; nudges and invitations; errors and apologies), with web access and
  these scripts. Quick depth: one harvester per language, about 40 expressions. Deep: one per
  family, about 60 raw expressions each, merged to 100-200.
- Give each harvester the brief **in the target language**, the market card, the starter bank,
  and this file. Ask for its full report in its reply plus a JSONL file.
- The orchestrator merges duplicates, keeps the strongest evidence per expression, and checks reach.

## The bank format (one JSON object per line)

```
{"expr":"se nota","lang":"es","meaning":"it shows","fits":["praise","habit"],"levels":["gentle","honest"],
 "evidence":[{"source":"opensubtitles","count":595},{"source":"tweet","url":"https://x.com/i/status/...","quote":"..."}],
 "reach":"all|LatAm|MX|...","confidence":"sure|check","note":""}
```

Every expression must carry `evidence`. An entry with no evidence, only zero counts, or only a
template or demo site is not offered to writers (`writer_pack.py` drops it) and a line built on it
is flagged `no_source:` or `demo_source:` for the owner. Quote tweets and forum posts in `quote`:
writers see those real messages before any film line.

`sure` means strong evidence from at least two kinds of source (for example a subtitle count of
hundreds and several tweets); everything else is `check`. An expression whose only evidence is thin
stays `check` even when the harvester is personally certain.

## Sources that worked (first run, 2026-12)

| Source | How | Good for | Caveat |
|---|---|---|---|
| **Shared corpora cache** (`scripts/corpus_fetch.py`) | `attest.py --phrases FILE --lang es` gives counts; `exemplars.py --lang es --phrase "..."` gives real sentences | Counts and real example sentences, offline, seconds | Subtitles are film dialogue, much of it dubbed or translated |
| **orgtre top subtitle sentences** (in the cache) | grep `top_sentences.csv` | Very common short replies ("Así se hace", "Good for you") | Only the 10k most common sentences |
| **TUBELEX** (YouTube; word list and KenLM index in the cache) | via `attest.py` | A second, independent spoken register | es, en, id, ja, zh only |
| **Public tweet datasets on Hugging Face** | `https://datasets-server.huggingface.co/filter?dataset=pysentimiento/spanish-tweets&config=default&split=train&where="text" ILIKE '%te luciste%'` (URL-encode it; the first call may answer "index is loading": wait a minute) | Real casual writing with a status link per quote; `JorgeLoera/spanish-dialect-tweets` gives a country spread | Filter quotes for profanity, politics and hard topics before showing them |
| **Hacker News comments** (English) | `https://hn.algolia.com/api/v1/search?query="good for you"&tags=comment` | Mid-sentence idioms with links | A technical crowd: nerdier than a phone user |
| **Tatoeba** (in the cache as `tatoeba.txt`) | grep | Idioms and fixed phrases | Contributor-written, partly translated: never the only evidence |

For other languages, look for the same kinds: a subtitle list (orgtre covers 60+ languages), a
public social-post dataset on Hugging Face searched through the datasets server, a forum with an
open API.

## Sources that never count

**Template, demo and site-builder pages**: `*.vercel.app`, `*.netlify.app`, `*.github.io`,
`*.pages.dev`, Wix, Webflow, Framer, Squarespace and Shopify demo stores, theme marketplaces
(ThemeForest, TemplateMonster), Dribbble and Behance shots, anything with "demo", "template" or
lorem ipsum in it. They are written by designers filling a layout, often with AI, so a phrase seen
there says nothing about how a shop really writes. In testing, several English bakery "sources"
were one demo site. Use real businesses' own sites, reviews and posts instead. `vwlib.DEMO_SITE`
holds the list the scripts check.

## Sources that did not work

- **Reddit** (reddit.com, old.reddit.com, the JSON search): blocked for automated reading; the
  Arctic Shift and PullPush mirrors time out or return nothing on text search.
- **Web search tools** return titles and links, not the quoted sentence: useless for attestation.
- **Corpus del Español** needs a login for anything useful; **CORPES XXI** has no API.
- **Bluesky, Reverso, Genius**: login or 403. Bing and DuckDuckGo: captcha.
- **wordfreq** is frozen at 2021 (single words only): a clean pre-AI baseline for word frequency,
  nothing more.

Do not spend time working around a block: move to the next source and say what was missing.

## Privacy

Every search is a public GET for a common phrase. Never put the product's name, the owner's name
or anything private into a query. Quote real posts only as evidence in the bank; do not show a
stranger's post to anyone outside the review page.

## Reach

Tag each expression with where it is said: `all`, a region (`LatAm`), or countries. For a
pan-regional language the keep rule is usually "said in most big markets and understood in the
rest; country-only slang out", but the market card decides. In deep runs, a reach check by Sonnet
persona agents (one per big market) asks only "is any word here regional, unclear or odd in your
country?", backed by the corpus counts. Never ask a persona whether a line "sounds native".
