#!/usr/bin/env python3
"""Render a market's top 10 options (from consolidated/<locale>.json) as a Markdown table.

Native-speaker notes are carried over from results/<locale>.md where a row there names the same
title + subtitle; when that file has a top-10 section, only the sets it vetted are shown. The
recommended set (--pick "title|subtitle") is starred. Sets that break a store rule are left out.

Run: python3 top10.py <locale> "<Market name>" [--pick "Title|Subtitle"] [--workspace DIR]
"""
import argparse, json, math, os, re


def notes_for(ws, locale, brand):
    path = os.path.join(ws, "results", f"{locale}.md")
    out = {}
    if not os.path.exists(path):
        return out
    in_top = False
    for line in open(path):
        if line.startswith("#"):
            in_top = "top 10" in line.lower() or "top-10" in line.lower()
            continue
        if not in_top:
            continue
        cells = [c.strip().strip("*`").strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        titles = [i for i, c in enumerate(cells) if brand in c]
        if not titles:
            continue
        i = titles[0]
        note = cells[-1]
        if i + 1 < len(cells) and re.search(r"[A-Za-z]{3}", note):
            out[(cells[i], cells[i + 1])] = note
    return out


def fixed_score(taps):
    """aso_engine.fixed_score, kept here so this script stays importable without the engine."""
    return 0 if taps < 1 else min(100, round(10 * math.log2(taps)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("locale")
    ap.add_argument("market")
    ap.add_argument("--pick", default="")
    ap.add_argument("--workspace", default=".", help="workspace folder (holds consolidated/ and results/)")
    ap.add_argument("--brand", help="brand in the titles (default: from consolidated/<locale>.json)")
    a = ap.parse_args()
    d = json.load(open(os.path.join(a.workspace, "consolidated", f"{a.locale}.json")))
    brand = a.brand or d.get("brand") or ""
    if not brand:
        raise SystemExit("pass --brand (this consolidated file predates the brand field)")
    ph = d.get("primary_horizon", "6 months")
    notes = notes_for(a.workspace, a.locale, brand)
    pick = tuple(a.pick.split("|")) if a.pick else None
    L = [f"### {a.market} ({a.locale})", "",
         f"Scored at {d['horizons'][ph]} ratings ({ph}) against {d['targets']} target phrases.", "",
         f"| # | Title | Subtitle | Keyword field | Robust | Overall | Score | Taps/day ({ph}) | Note |",
         "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    sets = [x for x in d["sets"] if not x.get("lint")]  # a set that breaks a store rule can't ship
    if notes:  # the market's native-speaker pass published a vetted top 10: show only those sets
        sets = [s for s in sets if (s["title"], s["subtitle"]) in notes]
    for i, s in enumerate(sets[:10], 1):
        star = " ★" if pick and (s["title"], s["subtitle"]) == pick else ""
        kw = s["keywords"]
        if s.get("unscored"):
            kw += f" (unscored: {', '.join(s['unscored'])})"
        note = notes.get((s["title"], s["subtitle"]), "")
        note = re.sub(r"\s+", " ", note).replace("|", "/").replace("**", "")
        L.append(f"| {i}{star} | {s['title']} | {s['subtitle']} | {kw} | {s['scores']['robust']} | "
                 f"{s['scores']['overall']} | {fixed_score(s['horizon_taps'][ph])} | {s['horizon_taps'][ph]:.0f} | {note} |")
    print("\n".join(L))


if __name__ == "__main__":
    main()
