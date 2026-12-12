#!/usr/bin/env python3
"""One report page for every market: the listing to use, the verdict, and the numbers behind each keyword.

Reads the newest recheck report (.json written by recheck.py) of every listing in the workspace and
writes a single self-contained HTML page with a market selector: what to put in the store, the keywords
the listing covers (popularity, difficulty, taps a day and our score on the fixed scale), the contenders for the title and the subtitle,
the keywords left out, and the best title and subtitle combinations. It adds no number of its own: it
only lays out what the rechecks computed, markets that need action first.

Run: python3 report.py <workspace> [--out FILE] [--reports a.json b.json ...]
Writes <workspace>/rechecks/<today>/report.html (rebuilt on every run: the recheck files it reads are
the record and are never overwritten) and prints a one-line-per-market overview.
"""
import argparse, datetime, glob, json, os, sys
from html import escape

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import aso_engine as E  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(HERE), "assets", "report-template.html")
STORES = {"us": "United States", "gb": "United Kingdom", "ca": "Canada", "au": "Australia", "ie": "Ireland",
          "nz": "New Zealand", "de": "Germany", "at": "Austria", "ch": "Switzerland", "fr": "France", "be": "Belgium",
          "nl": "Netherlands", "es": "Spain", "mx": "Mexico", "ar": "Argentina", "co": "Colombia", "cl": "Chile",
          "it": "Italy", "pt": "Portugal", "br": "Brazil", "jp": "Japan", "kr": "South Korea", "cn": "China",
          "tw": "Taiwan", "hk": "Hong Kong", "in": "India", "se": "Sweden", "no": "Norway", "dk": "Denmark",
          "fi": "Finland", "pl": "Poland", "tr": "Türkiye", "sa": "Saudi Arabia", "ae": "United Arab Emirates"}
ORDER = {"change": 0, "check": 1, "remeasure": 2, "keep": 3}
VERDICT = {"keep": "Keep", "change": "Change suggested", "check": "Possible change", "remeasure": "Keep for now"}


def latest(ws):
    """Newest recheck .json per listing and storefront (a listing can be scored in several stores), by report
    date then file time."""
    best = {}
    for p in glob.glob(os.path.join(ws, "rechecks", "*", "recheck_*.json")):
        try:
            d = json.load(open(p))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if "report" not in d:
            continue  # written before the report tables existed: rerun that recheck
        key = (d.get("date", ""), os.path.getmtime(p))
        k = (d["locale"], d["store"])
        if k not in best or key > best[k][0]:
            best[k] = (key, p, d)
    return {k: (p, d) for k, (_, p, d) in best.items()}


def upgrade(R):
    """A report written before the fixed score: its keyword values were already taps a day, so they get their fixed
    score; its combination scores were relative to that run, so they are replaced and the gain is left blank."""
    if "scale" not in R:
        return R
    R = dict(R)
    rows = lambda rs: [dict(r, taps=round(r["value"], 1), score=E.fixed_score(round(r["value"], 1))) for r in rs]
    for k in ("covered", "title_c", "sub_c", "missed"):
        R[k] = rows(R.get(k) or [])
    if R.get("suggested"):
        R["suggested"] = dict(R["suggested"], covered=rows(R["suggested"].get("covered") or []),
                              score=E.fixed_score(R["suggested"].get("taps")))
    R["combos"] = [dict(c, score=E.fixed_score(c.get("taps")), gain=0.0 if c.get("live") else None, gain_held=None)
                   for c in R.get("combos") or []]
    R["score"] = E.fixed_score(R.get("taps"))
    R.pop("scale")
    return R


def slim(d, stores_seen):
    """What the page shows for one listing, straight from the recheck."""
    name = STORES.get(d["store"], d["store"].upper())
    if stores_seen.get(d["store"], 0) > 1 or stores_seen.get(d["locale"], 0) > 1:
        name += f" ({d['locale']})"  # two listings in one store (Canada, fr-CA) or one listing in two stores
    return dict(market=name, locale=d["locale"], store=d["store"], date=d["date"], data_now=d["data_now"][0],
                data_then=d.get("data_then"), has_then=d.get("drift") is not None, state=d["state"], headline=d["headline"],
                next_step=d["next_step"], live=d["live"], limits=d["limits"], primary_ratings=d["primary_ratings"],
                primary_horizon=d["primary_horizon"], launched=d["context"]["launched"],
                ratings_real=(d["context"].get("horizons_source") or "").startswith("real"), report=upgrade(d["report"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workspace")
    ap.add_argument("--reports", nargs="+", help="recheck .json files to use (default: the newest per listing)")
    ap.add_argument("--out", help="output file (default: <workspace>/rechecks/<today>/report.html)")
    a = ap.parse_args()
    ws = os.path.abspath(a.workspace)
    if a.reports:
        found = {}
        for p in a.reports:
            d = json.load(open(p))
            if "report" not in d:
                sys.exit(f"{p} has no report tables: it was written by an older recheck.py. Rerun that recheck.")
            found[(d["locale"], d["store"])] = (p, d)
    else:
        found = latest(ws)
    if not found:
        sys.exit(f"No recheck reports with report tables under {ws}/rechecks. Run recheck.py (or a --fresh refresh) first.")
    L = E.find_listings(ws)
    order = list((L.get("listings") or {}))
    missing = [loc for loc in order if loc not in {k[0] for k in found}]
    rows = sorted(found.values(), key=lambda pd: (ORDER.get(pd[1]["state"], 9), order.index(pd[1]["locale"])
                                                  if pd[1]["locale"] in order else 99, pd[1]["locale"]))
    stores = {}
    for _, d in rows:
        stores[d["store"]] = stores.get(d["store"], 0) + 1
        stores[d["locale"]] = stores.get(d["locale"], 0) + 1  # locales and store codes never collide (en-US vs us)
    app = L.get("app") or rows[0][1].get("app") or "App"
    data = dict(app=app, built=datetime.date.today().isoformat(), listings=[slim(d, stores) for _, d in rows])
    html = open(TEMPLATE).read().replace("__TITLE__", escape(f"{app} listing report"))
    html = html.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    out = a.out or os.path.join(ws, "rechecks", data["built"], "report.html")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    E.write_text(out, html)
    print(f"| Market | Verdict | Title | Subtitle | Score | Taps a day | Data |\n|---|---|---|---|---|---|---|")
    for x in data["listings"]:
        # A listing judged with another one the store searches: its score and taps count both listings.
        both = f" (with {x['report']['cross_with']})" if x["report"].get("cross_with") else ""
        print(f"| {x['market']} | {VERDICT[x['state']]} | {x['live']['title']} | {x['live']['subtitle']} | "
              f"{x['report']['score']}{both} | {x['report']['taps']}{both} | {x['data_now']} |")
    if any(x["report"].get("cross_with") for x in data["listings"]):
        print("\n\"with <listing>\": the store also searches that listing, and the figure counts both.")
    if missing:
        print(f"\nNo recheck report yet for: {', '.join(missing)} (not on the page).")
    print(f"\nwritten: {out}")


if __name__ == "__main__":
    main()
