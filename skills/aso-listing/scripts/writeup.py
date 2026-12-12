#!/usr/bin/env python3
"""Write the numbers of results/<locale>.md, so the native-speaker pass only adds judgement.

From the market's scorecard (scorecard_<store>_<locale>.json, written by `optimize`): the recommended set
with character counts against the limits and its scores, the top-10 table of rule-clean sets with an
empty Note column (top10.py reads those notes), and the top 8 phrases behind the pick from the cache.
You then delete the rows a native speaker rejects, write one note per kept row, fill the English gloss
(non-English markets) and the market notes. Never overwrites an existing write-up without --force.

Run: python3 writeup.py <market.json> --pick "Title|Subtitle" [--workspace DIR] [--out DIR] [--force] [--offline]
"""
import argparse, json, os, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aso_engine as E  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("market")
    ap.add_argument("--pick", required=True, help='"Title|Subtitle" of the recommended set, or its scorecard label')
    ap.add_argument("--out", help="folder for <locale>.md (default: <workspace>/results)")
    ap.add_argument("--force", action="store_true", help="replace an existing write-up")
    E.add_common_args(ap)
    a = ap.parse_args()
    mk = E.open_market(a.market, a)
    m, loc = mk.m, mk.m.get("locale", mk.m["lang"])
    card = os.path.join(mk.ws, f"scorecard_{m['store']}_{loc}.json")
    if not os.path.exists(card):
        sys.exit(f"No scorecard at {card}: run `aso_engine.py optimize` first.")
    sets = json.load(open(card))
    key = tuple(a.pick.split("|", 1)) if "|" in a.pick else None
    # A label is the set's own (given with --set) or, for optimizer rows, its row number in the scorecard.
    pick = next((s for i, s in enumerate(sets, 1) if ((s["title"], s["subtitle"]) == key if key
                                                      else str(s.get("label", i)) == a.pick)), None)
    if not pick:
        sys.exit(f"--pick {a.pick!r} is not in {os.path.basename(card)}.")
    if pick.get("lint"):
        sys.exit(f"The pick breaks a store rule: {'; '.join(pick['lint'])}")
    out_dir = a.out or os.path.join(mk.ws, "results")
    path = os.path.join(out_dir, f"{loc}.md")
    if os.path.exists(path) and not a.force:
        sys.exit(f"{path} exists: pass --force to replace it (the notes in it would be lost).")

    H = list(pick["horizon_taps"])
    lim = m["limits"]
    sc = pick["scores"]
    L = [f"# {m['brand']} — {loc} ({m['store'].upper()})", "", "## Recommended set", "",
         "| Field | Text | Characters |", "|---|---|---|",
         f"| Title | {pick['title']} | {len(pick['title'])}/{lim['title']} |",
         f"| Subtitle | {pick['subtitle']} | {len(pick['subtitle'])}/{lim['subtitle']} |",
         f"| Keyword field | `{pick['keywords']}` | {len(pick['keywords'])}/{lim['keywords']} |", "",
         "| Robust | Overall | Coverage | Score | " + " | ".join(f"Taps/day {h}" for h in H) + " |",
         "|---|---|---|---|" + "---|" * len(H),
         f"| {sc['robust']} | {sc['overall']} | {sc['coverage_pct']}% | {E.fixed_score(pick['horizon_taps'][E.primary_horizon(mk)])} | "
         + " | ".join(f"{pick['horizon_taps'][h]:.0f}" for h in H) + " |", ""]
    if pick.get("advice"):
        L += [f"Note: {'; '.join(pick['advice'])}", ""]
    ph = E.primary_horizon(mk)
    L += ["## Top 10", "", "Delete the rows a native speaker rejects; write one plain note per kept row (top10.py reads it).", "",
          f"| # | Title | Subtitle | Robust | Score | Taps/day {ph} | Note |", "|---|---|---|---|---|---|---|"]
    clean = [s for s in sets if not s.get("lint")][:10]
    for i, s in enumerate(clean, 1):
        star = " ★" if s is pick else ""
        L.append(f"| {i}{star} | {s['title']} | {s['subtitle']} | {s['scores']['robust']} | {E.fixed_score(s['horizon_taps'][ph])} | {s['horizon_taps'][ph]:.0f} |  |")
    _, _, rows = mk.score(pick["title"], pick["subtitle"], pick["keywords"], detail=True)
    gloss = m["lang"] != "en"
    L += ["", "## Top 8 phrases behind the pick", "",
          "| Phrase |" + (" English |" if gloss else "") + " Popularity | Difficulty | Top-10 median ratings | Apps <1k | Tag | Field |",
          "|---|" + ("---|" if gloss else "") + "---|---|---|---|---|---|"]
    for r in rows[:8]:
        L.append(f"| {r['phrase']} |" + ("  |" if gloss else "") + f" {r['pop']} | {r['diff']} | {r['median']:,} | {r['weak']} | "
                 f"{r['rel']} | {r['field']} |")
    L += ["", "## Market notes", "", "- (at most 5: local incumbents, intent traps, anything the owner must decide)", ""]
    os.makedirs(out_dir, exist_ok=True)
    E.write_text(path, "\n".join(L))
    print("\n".join(L))
    print(f"\nwritten: {path}")


if __name__ == "__main__":
    main()
