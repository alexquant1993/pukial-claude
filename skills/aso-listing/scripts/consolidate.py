#!/usr/bin/env python3
"""Final pass: rescore every market on the same engine so all numbers are comparable.

For each market file: take every title/subtitle pair its scorecard holds (the pairs the market's
native-speaker pass reviewed), refill each keyword field with the engine's filler (scored words, then
unscored floor words), keep the better of that and the market's own field, lint, compute the Robust
score across the 12 scenarios, and write consolidated/<locale>.json.

Run: python3 consolidate.py <market.json> [<market.json> ...] [--workspace DIR] [--offline] [--out DIR]

Reads scorecard_<store>_<locale>.json from the workspace (or --scorecards DIR); writes
<out>/consolidated/<locale>.json (out defaults to the workspace).
"""
import argparse, json, os, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aso_engine as e  # noqa: E402


def run(path, a):
    mk = e.open_market(path, a)
    loc = mk.m.get("locale", mk.m["lang"])
    card = os.path.join(a.scorecards or mk.ws, f"scorecard_{mk.m['store']}_{loc}.json")
    prior = json.load(open(card)) if os.path.exists(card) else []
    lim = mk.m["limits"]["keywords"]
    pairs, sets = set(), []
    for s in prior:
        key = (s["title"], s["subtitle"])
        if key in pairs:
            continue
        pairs.add(key)
        own = s["keywords"]
        filled, pad = e.pad_kw(mk, s["title"], s["subtitle"], e.greedy_kw(mk, s["title"], s["subtitle"], lim), lim)
        # Keep the market's own (native-vetted) field unless the engine's fill is clearly better (>2%).
        own_ok = own and not e.lint(mk.m, s["title"], s["subtitle"], own)
        better = mk.score(s["title"], s["subtitle"], filled)[0] > 1.02 * mk.score(s["title"], s["subtitle"], own)[0]
        pick, unscored, src = (own, [], "market pass") if own_ok and not better else (filled, pad, "engine")
        total, f = mk.score(s["title"], s["subtitle"], pick)
        label = s.get("label")
        sets.append(dict(label=label if isinstance(label, str) else None, title=s["title"], subtitle=s["subtitle"],
                         keywords=pick, unscored=unscored, kw_source=src, total=total, fields=f,
                         lint=e.lint(mk.m, s["title"], s["subtitle"], pick)))
    if not sets:
        print(f"{loc}: no scorecard yet ({card})")
        return
    sets = e.normalise(sets, mk.ideal())
    for x in sets:
        x["horizon_taps"] = {h: mk.score(x["title"], x["subtitle"], x["keywords"], ratings=r)[0] for h, r in e.horizons(mk).items()}
    e.robustness(mk, sets)
    sets.sort(key=lambda s: (-s["scores"]["robust"], -s["total"]))
    out = os.path.join(a.out or mk.ws, "consolidated")
    os.makedirs(out, exist_ok=True)
    e.write_json(os.path.join(out, f"{loc}.json"),
                 dict(store=mk.m["store"], locale=loc, brand=mk.m["brand"], horizons=e.horizons(mk),
                      primary_horizon=e.primary_horizon(mk), targets=len(mk.targets()), sets=sets),
                 ensure_ascii=False, indent=1)
    b = sets[0]
    ph = e.primary_horizon(mk)
    print(f"{loc}: {len(sets)} sets | #1 {b['title']} / {b['subtitle']} | robust {b['scores']['robust']} | "
          f"score {e.fixed_score(b['horizon_taps'][ph])}, {b['horizon_taps'][ph]:.0f} taps/day | kw {len(b['keywords'])} chars | lint {b['lint']}")


def main():
    ap = argparse.ArgumentParser(description="Rescore every market's scorecard pairs on one engine.")
    ap.add_argument("markets", nargs="+")
    ap.add_argument("--scorecards", help="folder holding scorecard_<store>_<locale>.json (default: workspace)")
    ap.add_argument("--out", help="folder that gets consolidated/ (default: workspace)")
    e.add_common_args(ap)
    a = ap.parse_args()
    for p in a.markets:
        try:
            d = json.load(open(p))
        except (json.JSONDecodeError, UnicodeDecodeError):
            d = None
        if not isinstance(d, dict) or not {"store", "relevance", "lang"} <= set(d):
            print(f"skipped {os.path.basename(p)}: not a market file")  # listings.json, model.json, scorecards…
            continue
        try:
            run(p, a)
        except (e.CacheMiss, e.NoTargets) as x:
            sys.exit(str(x))


if __name__ == "__main__":
    main()
