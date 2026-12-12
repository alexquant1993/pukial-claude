"""A small synthetic workspace for an invented plant-care app (Leafkeep).

No real app's data: this repository is public. Two snapshots of the US store (then = 2026-09-01, now =
2026-11-01, where six near-zero keywords jumped as if Astro had still been measuring them), a German
store for the market-scale check, and listings.json with the live US listing plus a second listing the
US store searches (es-MX).

Run: python3 fixture.py <folder>     builds <folder>/leafkeep-aso and prints its path (used by evals).
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import aso_engine as E  # noqa: E402

BRAND = "Leafkeep"
LIVE = ("Plant Care App - Leafkeep", "Watering Reminder & Journal", "houseplant,light,meter,log,photo,guide,schedule")

# phrase: (tag, popularity then, popularity now, difficulty)
PHRASES = {
    "plant care": ("H", 55, 56, 50),
    "plant care app": ("H", 40, 41, 45),
    "watering reminder": ("H", 35, 33, 40),
    "plant watering": ("H", 30, 31, 42),
    "houseplant care": ("H", 28, 29, 38),
    "plant journal": ("M", 20, 21, 30),
    "plant light meter": ("M", 18, 18, 25),
    "plant tracker": ("H", 6, 38, 55),     # floor then, high now: catch-up
    "plant schedule": ("H", 7, 30, 48),    # floor then, high now: catch-up
    "plant reminder": ("H", 5, 33, 50),
    "watering tracker": ("H", 6, 29, 47),
    "plant diary": ("M", 7, 31, 44),
    "plant routine": ("H", 5, 27, 41),
    "plant parents": ("H", 5, 5, 20),      # niche word: always at the floor
    "plant": ("L", 60, 61, 70),            # single word whose top 10 is plant identifiers
    "plant identifier": ("X", 65, 65, 72),
}

# app id: (name, subtitle, ratings us, ratings de)
APPS = {
    "1001": ("Greenly: Plant Care", "Watering reminders", 52000, 9000),
    "1002": ("Planta - Care for your plants", "Plant care & watering", 140000, 30000),
    "1003": ("Waterbot", "Plant watering schedule", 9000, 1500),
    "1004": ("Leafy Log", "Plant journal", 700, 90),
    "1005": ("Sprout Diary", "Houseplant tracker", 300, 40),
    "1006": ("Plant ID Scanner", "Identify any plant", 400000, 80000),
    "1007": ("Flora Lens", "Plant identifier by photo", 90000, 20000),
    "1008": ("Lux Meter Pro", "Light meter for plants", 2500, 600),
    "1009": ("Garden Grid", "Garden planner", 15000, 4000),
    "1010": ("Pot Pal", "Plant care tracker", 120, 10),
}
CARE = ["1001", "1002", "1003", "1004", "1005", "1008", "1009", "1010"]
IDENT = ["1006", "1007", "1002", "1001", "1009", "1008", "1003", "1004", "1005", "1010"]


def market(store="us", locale="en-US", lang="en"):
    return {
        "store": store, "locale": locale, "lang": lang, "brand": BRAND, "market_scale": 1.0, "horizon_ratings": 0,
        "title_visible": 26, "limits": {"title": 30, "subtitle": 30, "keywords": 100}, "min_popularity": 5,
        "title_templates": ["{A} - {B}", "{A} App - {B}"], "subtitle_separators": [", ", " & "],
        "category_id": "6012", "platform": "iphone", "category_words": ["Lifestyle"],
        "stopwords": ["the", "and", "for", "app", "apps", "a", "my"], "banned": ["free", "planta"],
        "seeds": {"care": ["plant care"]}, "relevance": {p: v[0] for p, v in PHRASES.items()},
    }


def write_cache(d, store, when, ratings_bump=1.0):
    os.makedirs(d / "serp", exist_ok=True)
    pops = {p: [v[1] if when == "then" else v[2], v[3]] for p, v in PHRASES.items()}
    (d / "pops.json").write_text(json.dumps(pops))
    col = 2 if store == "us" else 3
    for p in PHRASES:
        order = IDENT if p in ("plant", "plant identifier") else CARE
        rows = [{"appStoreId": k, "name": APPS[k][0], "subtitle": APPS[k][1],
                 "ratingCount": int(APPS[k][col] * ratings_bump)} for k in order]
        (d / "serp" / E.serp_file(p)).write_text(json.dumps(rows))




def build(parent):
    """The workspace: US then/now, German now, listings.json. Returns its Path."""
    w = Path(parent) / "leafkeep-aso"
    w.mkdir(parents=True)
    (w / "en-US.json").write_text(json.dumps(market()))
    (w / "es-MX.json").write_text(json.dumps(dict(market(locale="es-MX", lang="es"), relevance={"plant care": "H"})))
    (w / "de.json").write_text(json.dumps(market("de", "de-DE", "de")))
    write_cache(w / "history" / "2026-09-01" / "us", "us", "then")
    write_cache(w / "cache" / "us", "us", "now", ratings_bump=1.05)
    write_cache(w / "cache" / "de", "de", "now")
    (w / "cache" / "us" / "refreshed.json").write_text(json.dumps(
        {"date": "2026-11-01", "id": "2026-11-01T10:00:00", "status": "done", "completed": "2026-11-01",
         "previous_data_date": "2026-09-01", "snapshot": "history/2026-09-01/us", "baseline": "history/2026-09-01/us"}))
    listings = {"app": BRAND, "brand": BRAND, "platform": "iOS", "astro_app_id": "100", "listings": {
        "en-US": {"market_files": ["en-US.json"], "storefronts": ["us"], "title": LIVE[0], "subtitle": LIVE[1],
                  "keywords": LIVE[2], "decided": "2026-09-01", "data_date": "2026-09-01"},
        "es-MX": {"market_files": ["es-MX.json"], "storefronts": ["mx", "us"], "title": "Cuidado de Plantas - Leafkeep",
                  "subtitle": "Riego y diario", "keywords": "planta,riego", "decided": "2026-09-01",
                  "data_date": "2026-09-01"}}}
    (w / "listings.json").write_text(json.dumps(listings, indent=1))
    return w


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(build(sys.argv[1]))
