# The review page and folding answers back

## proposals.json

`scripts/review_page.py <run-dir>` reads `<run-dir>/proposals.json`:

```
{
 "run": "2026-12-08-write-milestones",          // shown on the page and in the answers header
 "title": "Milestone lines: proposals to check",
 "job": "write",                                 // write | inspect | setup
 "depth": "deep",
 "lede": "One paragraph: what this is and what to do.",
 "judge": {"engine": "codex", "model": "gpt-6.2-sol", "warning": ""},   // warning shown in a banner when set
 "calls": [{"chose": "...", "why": "...", "reversible": "yes, ..."}],
 "method": ["Harvest: 167 phrases ...", "Gates: 461 of 486 survive ..."],   // short lines, shown collapsed
 "languages": [{"code": "es", "name": "Español", "note": "..."}],
 "groups": [
  {"id": "m7-gentle", "lang": "es", "label": "Milestone 7, Gentle", "note": "Needed: 2",
   "kind": "",                                   // "ruling" (setup decisions) or "phrase" (bank review): not lines
   "context": "",                                // inspect: the key, the issue and reason
   "fixed": [],                                  // lines already approved in this group, not for review
   "items": [
    {"id": "es-m7g-004", "text": "...", "rank": 1, "source": "new",        // new | incumbent | original | alternative | bank
     "kind": "personality",                      // interface | personality | brand | ruling | phrase
     "basis": "qué tal tu día", "evidence": "subtitles 41 · tweets",
     "tags": ["loud"], "notes": ["rare word pair: vas tomando el", "weakest part: ..."]}
   ]}
 ],
 "appendix": [{"title": "The phrase bank", "rows": ["se nota: it shows (all)", "..."]}],
 "passed": [{"id": "settingsTitle", "text": "Ajustes"}]   // inspect: texts that passed, collapsed
}
```

Group ids are unique per language; item ids are unique per run. `scripts/build_proposals.py`
writes this file from the run's `work/` (jobs `write`, `inspect`, `bank`); write it by hand only
for a setup page of rulings. The page shows the depth and the judge at the top, always.

## The page

A calm working sheet: each line set large, ranked, with ✓ and ✗ buttons; after a mark, a reason
box (one word is enough: robotic, nobody says it, translated, cold, wrong moment) and a "my
version" box for an edit. Sticky navigation by language and group, a progress count, marks kept
in the browser (localStorage, guarded), a warning when two ticked lines in a group share a bank
phrase or an opener, and a **Copy my answers** button.

Publishing: when the claude-artifacts server is connected, read its `pages` guide, then publish
`<run-dir>/page/index.html` with `publish_files` (title from `proposals.json`; the page is private
to the owner). Otherwise give the local path; it is self-contained and works offline (web fonts
are optional). To check it renders in a browser tool that refuses `file://` pages, serve the folder:
`python3 -m http.server -d <run-dir>/page`. Open it before sending the link.

## The answer format

```
voicewright answers 2026-12-08-write-milestones (5)
es-m7g-004 ✓
es-m7g-009 ✗ nobody says it
es-r1h-002 ✗ cold
es-rcg-001 ✎ too long => ¿Qué tal tu día? Cuéntame.
en-m30s-003 ✓ love it
```

`✓` approve as written, `✗` reject (reason optional), `✎` edit (reason optional, then `=>` and his
version). Unmarked items are `not_struck`. He may also paste free comments below the list: read
them, they often carry the most useful taste.

## Folding back

```
python3 -I scripts/fold_answers.py voice/runs/<run> answers.txt
```

It saves `answers.txt` and `answers.json` in the run, then appends:

- to `voice/taste/calibration.jsonl`: every marked item (an edit gives two rows: the original as
  `edited`, his version as `approved`), and unmarked shown items as `not_struck`;
- to `voice/taste/verdicts.<lang>.md`: a dated section with the counts and every ✗ and ✎ with its
  reason;
- to `~/.config/voicewright/verdicts.jsonl`: every marked item, tagged with the product;
- rulings (`"kind": "ruling"`) only to `voice/taste/rulings.md`, never to the two files above;
- crossed bank phrases (`"kind": "phrase"`) only to `voice/taste/banlist.<lang>.txt`.

It prints the rejected and edited lines with reasons. **Then your part, which no script can do:**

1. For each reason, ask "is this about this product, or about how he hears language?" Product:
   a principle or contrast pair in `voice/taste/taste.md`. Any product: `owner-taste.md`.
2. A wording he rejected that writers will reach for again goes on a ban list: the product's
   `taste/banlist.<lang>.txt`, or the owner layer's if it would be wrong anywhere.
3. Tag each rejected line with its shape codes in `taste.md` §3-style tables.
4. Approved rulings lose their `provisional` mark in the market card or `voice.md`.
5. Report what you added, in a few lines, so he can veto a generalisation he did not mean.

A group he crossed out entirely goes back to the writers with his reasons (never the lines), and
the next round's page shows only that group.
