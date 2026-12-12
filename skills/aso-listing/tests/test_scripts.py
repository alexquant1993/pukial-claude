"""The deterministic steps the skill hands to code, offline, on the synthetic workspace in conftest.py."""
import argparse
import json
import shutil
import statistics
import subprocess
import sys

import pytest

from fixture import APPS, CARE, LIVE, SCRIPTS

import aso_engine as E  # noqa: E402


def run(script, *args, check=True):
    r = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f"{script} {args} failed:\n{r.stdout}\n{r.stderr}")
    return r


def market(ws, name="en-US.json"):
    E.load_model(E.model_path(str(ws)))
    return E.Market(str(ws / name), str(ws), offline=True)


# ----------------------------------------------------------------------------- engine
def test_fixed_score_doubles_every_10_points():
    assert [E.fixed_score(t) for t in (0.5, 1, 2, 52, 236, 1000, 5000)] == [0, 0, 10, 57, 79, 100, 100]
    assert E.gain_pct([110, 220], [100, 200]) == 10.0
    assert E.gain_pct([1, 5], [0, 0]) is None  # the base earns nothing anywhere: not comparable
    assert E.gain_pct([50, 300], [0, 200]) == 50.0  # a scenario where the base is 0 is skipped


def test_lint_finds_banned_words_inside_the_keyword_field():
    m = {"limits": {"title": 30, "subtitle": 30, "keywords": 100}, "lang": "en", "brand": "Leafkeep",
         "title_visible": 26, "stopwords": [], "banned": ["free", "planta", "plant pal"]}
    issues = E.lint(m, "Plant Care - Leafkeep", "Watering", "light,free,planta,plant pal")
    assert "['free', 'planta', 'plant pal']" in " ".join(issues)
    assert E.lint(m, "Plant Care - Leafkeep", "Watering", "light,carefree,meter") == []
    # whole words only, in the visible fields too
    assert E.lint(m, "Plantas - Leafkeep", "Carefree Freelance", "light") == []
    assert "['free']" in " ".join(E.lint(m, "Plant Care - Leafkeep", "Watering, Free", "light"))
    ja = dict(m, lang="ja", banned=["無料"])
    assert "['無料']" in " ".join(E.lint(ja, "植物ケア無料アプリ - Leafkeep", "水やり", "光"))  # no word spaces: anywhere


def test_floor_word_flagged_only_when_every_relevant_phrase_is_at_the_floor(ws):
    mk = market(ws)
    assert E.floor_words(mk, "Plant Care - Leafkeep", "For Plant Parents") == ["parent (1 phrase measured)"]
    assert E.floor_words(mk, "Plant Care - Leafkeep", "Watering Reminder") == []
    notes = E.advice(mk, "Plant Care - Leafkeep", "For Plant Parents", "light")
    assert any("popularity floor" in n for n in notes)


def test_singles_lists_each_single_word_target_with_its_own_top_10(ws):
    out = run("aso_engine.py", "singles", ws / "en-US.json", "--offline").stdout
    assert "| plant | L | 61 |" in out
    assert "Plant ID Scanner" in out  # the word's own search shows identifier apps, not care apps
    assert "plant care" not in out.split("\n")[2]


def test_scale_is_the_median_ratio_of_apps_in_h_phrase_top_10s(ws):
    out = run("aso_engine.py", "scale", ws / "de.json", "--offline", "--ref", ws / "en-US.json").stdout
    assert "Plant ID Scanner" not in out  # only seen under L/X phrases: not a benchmark
    # the 5 benchmarks: in every H top 10, so the biggest German apps first; US counts are the "now" cache (+5%)
    top = sorted(CARE, key=lambda k: -APPS[k][3])[:5]
    want = round(statistics.median(APPS[k][3] / int(APPS[k][2] * 1.05) for k in top), 3)
    assert f"market_scale = {want} " in out
    assert json.loads((ws / "de.json").read_text())["market_scale"] == 1.0  # nothing written without --write
    run("aso_engine.py", "scale", ws / "de.json", "--offline", "--ref", ws / "en-US.json", "--write")
    assert json.loads((ws / "de.json").read_text())["market_scale"] == want


def test_scale_refuses_with_too_few_benchmarks(ws):
    r = run("aso_engine.py", "scale", ws / "de.json", "--offline", "--ref", ws / "en-US.json", "--apps", "1001,1002",
            check=False)
    assert r.returncode and "too few" in r.stderr


def test_completed_refresh_rechecks_every_listing_of_the_store(ws, monkeypatch):
    marker = ws / "cache" / "us" / "refreshed.json"
    m = json.loads(marker.read_text())
    m["status"] = "refreshing"
    marker.write_text(json.dumps(m))
    calls = []
    monkeypatch.setattr(E.subprocess, "run", lambda argv, **k: calls.append(argv) or argparse.Namespace(returncode=0))
    monkeypatch.setattr(E.subprocess, "Popen", lambda argv, **k: calls.append(argv) or argparse.Namespace(wait=lambda: 0))
    mk = market(ws)
    a = argparse.Namespace(cmd="serp", no_report=False, model=None, overrides=None, horizons=None, platform=None)
    E.run(mk, a)
    assert json.loads(marker.read_text())["status"] == "done"
    scripts = [(c[1].rsplit("/", 1)[-1], c[2].rsplit("/", 1)[-1]) for c in calls]
    assert scripts == [("aso_engine.py", "serp"), ("aso_engine.py", "real"), ("aso_engine.py", "real"),
                       ("recheck.py", "en-US.json"), ("recheck.py", "es-MX.json"), ("report.py", ws.name)]
    assert calls[0][3].endswith("es-MX.json") and "--no-report" in calls[0]
    assert "--pair-search" not in calls[3] and "--pair-search" not in calls[4]  # neither listing is rule B
    calls.clear()
    E.run(mk, a)  # already done: no second report
    assert calls == []


# ----------------------------------------------------------------------------- listings.py
def test_init_writes_only_with_write_and_never_overwrites(tmp_path):
    w = tmp_path / "new-aso"
    run("listings.py", "init", w, "--app", "Leafkeep", "--brand", "Leafkeep", "--listing", "en-US=us", "--listing", "de-DE=de")
    assert not w.exists()
    run("listings.py", "init", w, "--app", "Leafkeep", "--brand", "Leafkeep", "--listing", "en-US=us", "--listing", "de-DE=de",
        "--category-id", "6012", "--write")
    m = json.loads((w / "de-DE.json").read_text())
    assert (m["store"], m["locale"], m["lang"], m["brand"], m["category_id"]) == ("de", "de-DE", "de", "Leafkeep", "6012")
    assert {"app-profile.md", "model.json", "listings.json"} <= {p.name for p in w.iterdir()}
    (w / "en-US.json").write_text('{"kept": true}')
    run("listings.py", "init", w, "--app", "Leafkeep", "--brand", "Leafkeep", "--listing", "en-US=us", "--write")
    assert json.loads((w / "en-US.json").read_text()) == {"kept": True}


def test_import_reads_the_doc_table_and_lints_each_row(ws, tmp_path):
    t = tmp_path / "table.md"
    t.write_text("Final listings\n\n| Listing | Title | Subtitle | Keyword field |\n|---|---|---|---|\n"
                 f"| en-US | {LIVE[0]} | Light Meter & Journal | `houseplant,log` |\n"
                 "| de-DE | Pflanzenpflege - Leafkeep | Gießen | `free,app` |\n")
    out = run("listings.py", "import", ws, "--table", t).stdout
    assert "de-DE: new" in out and "banned terms" in out and "stop words" in out
    assert json.loads((ws / "listings.json").read_text())["listings"]["en-US"]["subtitle"] == LIVE[1]  # dry run
    run("listings.py", "import", ws, "--table", t, "--write")
    L = json.loads((ws / "listings.json").read_text())["listings"]
    assert L["en-US"]["subtitle"] == "Light Meter & Journal"
    assert "decided" not in L["en-US"] and "data_date" not in L["en-US"]  # another text was never decided
    assert L["es-MX"]["decided"] == "2026-09-01"  # a listing the table doesn't touch keeps its record
    assert L["de-DE"]["keywords"] == "free,app"


def test_import_reads_columns_by_name_and_keeps_spaces_inside_a_keyword(ws, tmp_path):
    t = tmp_path / "table.md"
    t.write_text("| Locale | Subtitle | Title | Keywords |\n|---|---|---|---|\n"
                 "| ko | 물주기 알림 | 식물 관리 - Leafkeep | 화분, 실내 식물 ,log |\n")
    run("listings.py", "import", ws, "--table", t, "--write")
    e = json.loads((ws / "listings.json").read_text())["listings"]["ko"]
    assert (e["title"], e["subtitle"], e["keywords"]) == ("식물 관리 - Leafkeep", "물주기 알림", "화분,실내 식물,log")


def test_cross_records_the_rule(ws):
    run("listings.py", "cross", ws, "--locale", "es-MX", "--with", "en-US", "--market-file", "en-US.json",
        "--role", "secondary", "--rule", "B", "--tag", "plant care=H", "--write")
    c = json.loads((ws / "listings.json").read_text())["listings"]["es-MX"]["cross"]
    assert c == {"with": "en-US", "market_file": "en-US.json", "role": "secondary", "rule": "B", "tags": {"plant care": "H"}}
    r = run("listings.py", "cross", ws, "--locale", "es-MX", "--with", "fr-FR", "--market-file", "en-US.json",
            "--role", "secondary", "--rule", "B", check=False)
    assert r.returncode and "fr-FR" in r.stderr


@pytest.fixture
def report(ws):
    """A recheck of the live US listing compared with the September snapshot, with one vetted alternative."""
    run("recheck.py", ws / "en-US.json", "--offline", "--no-search", "--compare", "--out", ws / "out",
        "--set", "v1|Plant Tracker - Leafkeep|Plant Care & Watering Schedule|houseplant,light,meter,log,journal,reminder",
        "--set", "bad|Plant Care - Leafkeep|Planta Alternative|free")
    return ws / "out" / "recheck_us_en-US.json"


def test_recheck_compares_with_the_decision_snapshot(report):
    d = json.loads(report.read_text())
    assert d["data_then"] == "2026-09-01" and d["drift"]["pops_changed"] > 0
    assert d["scale"]["catchup"] and len(d["scale"]["jumped"]) == 6  # the floor phrases that rose
    assert {r["label"] for r in d["sets"]} == {"live", "v1", "bad"}


def test_adopt_refuses_what_cannot_ship(ws, report):
    for pick, why in (("bad", "store rule"), ("live", "KEEP changes nothing"), ("nope", "not in the report")):
        r = run("listings.py", "adopt", ws, "--report", report, "--pick", pick, check=False)
        assert r.returncode and why in r.stderr, (pick, r.stderr)
    d = json.loads(report.read_text())
    d["sets"].append(dict(d["sets"][1], label="opt1", vetted=False))
    report.write_text(json.dumps(d))
    r = run("listings.py", "adopt", ws, "--report", report, "--pick", "opt1", check=False)
    assert r.returncode and "native-speaker" in r.stderr


def test_adopt_writes_every_decision_field_together(ws, report):
    run("listings.py", "adopt", ws, "--report", report, "--pick", "v1")
    assert json.loads((ws / "listings.json").read_text())["listings"]["en-US"]["title"] == LIVE[0]  # dry run
    run("listings.py", "adopt", ws, "--report", report, "--pick", "v1", "--write")
    e = json.loads((ws / "listings.json").read_text())["listings"]["en-US"]
    d = json.loads(report.read_text())
    v1 = next(r for r in d["sets"] if r["label"] == "v1")
    live = next(r for r in d["sets"] if r["label"] == "live")
    assert e["title"] == "Plant Tracker - Leafkeep" and e["data_date"] == "2026-11-01"
    assert e["data_refresh_ids"] == {"us": "2026-11-01T10:00:00"}
    z = e["scores_at_decision"]
    assert set(z) == {"date", "score", "taps_per_day"} and z["score"] == v1["score_now"] == E.fixed_score(z["taps_per_day"]["6 months"])
    assert e["alternatives"] == [{"label": "previous live", "title": LIVE[0], "subtitle": LIVE[1], "keywords": LIVE[2],
                                  "gain_at_decision_pct": E.gain_pct(live["scenario_taps"], v1["scenario_taps"])}]
    assert e["alternatives"][0]["gain_at_decision_pct"] > 0  # the live listing brought more than the pick
    assert "margin_at_decision" not in json.dumps(e)
    r = run("listings.py", "adopt", ws, "--report", report, "--pick", "v1", check=False)
    assert r.returncode and "another live set" in r.stderr  # the report no longer matches listings.json


# ----------------------------------------------------------------------------- writeup.py
def test_writeup_fills_the_numbers_and_keeps_notes_safe(ws):
    run("aso_engine.py", "optimize", ws / "en-US.json", "--offline", "--set", f"live|{LIVE[0]}|{LIVE[1]}|{LIVE[2]}")
    out = run("writeup.py", ws / "en-US.json", "--pick", f"{LIVE[0]}|{LIVE[1]}", "--offline").stdout
    md = (ws / "results" / "en-US.md").read_text()
    assert md in out
    assert f"| Title | {LIVE[0]} | {len(LIVE[0])}/30 |" in md and "| 1 ★ |" in md or " ★ |" in md
    assert "## Top 8 phrases behind the pick" in md and "| plant care |" in md
    r = run("writeup.py", ws / "en-US.json", "--pick", f"{LIVE[0]}|{LIVE[1]}", "--offline", check=False)
    assert r.returncode and "--force" in r.stderr


def test_first_decision_is_recorded_by_import_recheck_adopt(ws, tmp_path):
    L = json.loads((ws / "listings.json").read_text())
    del L["listings"]["en-US"]
    (ws / "listings.json").write_text(json.dumps(L))
    t = tmp_path / "picks.md"
    t.write_text(f"| Listing | Title | Subtitle | Keyword field |\n|---|---|---|---|\n| en-US | {LIVE[0]} | {LIVE[1]} | {LIVE[2]} |\n")
    run("listings.py", "import", ws, "--table", t, "--write")
    run("recheck.py", ws / "en-US.json", "--offline", "--no-search", "--out", ws / "out",
        "--set", "v1|Plant Tracker - Leafkeep|Plant Care & Watering Schedule|houseplant,light,meter,log,journal,reminder")
    run("listings.py", "adopt", ws, "--report", ws / "out" / "recheck_us_en-US.json", "--pick", "live", "--write")
    e = json.loads((ws / "listings.json").read_text())["listings"]["en-US"]
    assert e["title"] == LIVE[0] and e["decided"] and e["data_refresh_ids"] == {"us": "2026-11-01T10:00:00"}
    assert [x["label"] for x in e["alternatives"]] == ["v1"] and "gain_at_decision_pct" in e["alternatives"][0]


# ----------------------------------------------------------------------------- the report
def test_recheck_report_is_plain_and_flags_late_keywords(report):
    d = json.loads(report.read_text())
    R = d["report"]
    assert d["state"] in ("keep", "change", "check", "remeasure") and d["headline"]
    assert not any(w in d["headline"] for w in ("Robust", "vetted", "lint", "catch-up", "KEEP", "CHANGE"))
    late = {r["phrase"] for r in R["title_c"] + R["sub_c"] + R["covered"] + R["missed"] if r["late"]}
    assert "plant tracker" in late and "plant care" not in late and R["late_n"] == 6
    assert [c for c in R["combos"] if c["live"]][0]["title"] == LIVE[0]
    assert all(c["gain_held"] is not None for c in R["combos"])  # both readings for every combination
    assert "bad" not in [c["label"] for c in R["combos"]]  # a set that breaks a store rule is never offered
    assert "scale" not in R  # no relative scale: every row carries its taps and its fixed score
    for r in R["title_c"] + R["sub_c"] + R["covered"] + R["missed"]:
        assert r["score"] == E.fixed_score(r["taps"])
    for c in R["combos"]:
        assert c["score"] == E.fixed_score(c["taps"])
    assert [c["gain"] for c in R["combos"]] == sorted((c["gain"] for c in R["combos"]), reverse=True)
    md = report.with_suffix(".md").read_text()
    owner, details = md.split("## Details: how the verdict was reached")
    for h in ("## What to put in the store", "## Keywords this listing covers", "## Contenders for the title",
              "## Contenders for the subtitle", "## Best combinations", "Gain without the ⚠ jumps", "| Taps a day | Our score |",
              "| Score | Taps a day | Gain vs in use |"):
        assert h in owner
    for w in ("Robust", "None", "decision score", "vetted", "lint", "catch-up", "3 points"):
        assert w not in owner, w
    assert "decision score" not in details.lower() and "3-point" not in details


PAGE_JS = r"""
const html = require('fs').readFileSync(process.argv[1], 'utf8');
const src = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).find(s => s.includes('const D='));
const els = {}, on = {};
global.document = {getElementById: id => els[id] || (els[id] = {innerHTML: '', textContent: '', hidden: false, children: [],
  dataset: {}, addEventListener: (t, f) => { on[id + ':' + t] = f }, setAttribute() {}, scrollIntoView() {}})};
new Function(src)();
const n = JSON.parse(src.split('const D=')[1].split(';\nconst esc=')[0]).listings.length, bad = [];
for (let i = 0; i < n; i++) {
  on['mk:click']({target: {closest: () => ({dataset: {i: String(i)}})}});
  for (const [k, v] of Object.entries(els)) if (/undefined|NaN|\[object/.test(v.innerHTML + v.textContent)) bad.push(i + ':' + k);
}
console.log(JSON.stringify({shown: n, bad}));
"""


def test_report_page_holds_every_market(ws, report):
    run("recheck.py", ws / "es-MX.json", "--locale", "es-MX", "--offline", "--no-search", "--out", ws / "out")
    out = run("report.py", ws, "--reports", report, ws / "out" / "recheck_us_es-MX.json", "--out", ws / "page.html").stdout
    assert "| United States (en-US) |" in out and "| United States (es-MX) |" in out  # two listings, one store
    html = (ws / "page.html").read_text()
    assert "__DATA__" not in html and "__TITLE__" not in html and "<title>Leafkeep listing report</title>" in html
    data = json.loads(html.split("const D=", 1)[1].split(";\nconst esc=", 1)[0])
    assert [x["locale"] for x in data["listings"]] == sorted(["en-US", "es-MX"], key=lambda l: (
        {"change": 0, "check": 1, "remeasure": 2, "keep": 3}[next(x["state"] for x in data["listings"] if x["locale"] == l)], l))
    assert data["listings"][0]["report"]["combos"]
    assert all("score" in x["report"] and all("score" in c for c in x["report"]["combos"]) for x in data["listings"])
    assert "| Score | Taps a day |" in out
    if shutil.which("node"):  # the page's script runs for every market, against a stub document
        r = subprocess.run(["node", "-e", PAGE_JS, str(ws / "page.html")], capture_output=True, text=True)
        assert r.returncode == 0 and json.loads(r.stdout) == {"shown": 2, "bad": []}, r.stderr + r.stdout


def test_a_listing_rechecked_on_its_decision_data_is_a_keep(ws):
    L = json.loads((ws / "listings.json").read_text())
    L["listings"]["en-US"].update(data_date="2026-11-01", data_refresh_ids={"us": "2026-11-01T10:00:00"})
    (ws / "listings.json").write_text(json.dumps(L))
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "out")
    d = json.loads((ws / "out" / "recheck_us_en-US.json").read_text())
    assert d["state"] == "keep" and "decided on 2026-09-01 with this same data" in d["headline"]
    assert d["margin"] > 0  # the optimizer does find higher-scoring sets: they were on the table at the decision


def test_a_set_with_a_native_speaker_note_counts_as_read(ws):
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "first")
    d = json.loads((ws / "first" / "recheck_us_en-US.json").read_text())
    opt = next(r for r in d["sets"] if r["label"].startswith("opt"))
    assert not opt["vetted"]
    (ws / "results").mkdir()
    (ws / "results" / "en-US.md").write_text(f"## Top 10\n\n| # | Title | Subtitle | Note |\n|---|---|---|---|\n"
                                             f"| 1 | {opt['title']} | {opt['subtitle']} | Reads naturally. |\n")
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "second")
    d = json.loads((ws / "second" / "recheck_us_en-US.json").read_text())
    again = next(r for r in d["sets"] if (r["title"], r["subtitle"]) == (opt["title"], opt["subtitle"]))
    assert again["vetted"]
    assert next(c for c in d["report"]["combos"] if c["title"] == opt["title"] and c["subtitle"] == opt["subtitle"])["note"] == "Reads naturally."


def test_a_recorded_alternative_never_shares_a_label_with_an_optimizer_set(ws):
    L = json.loads((ws / "listings.json").read_text())
    L["listings"]["en-US"]["alternatives"] = [{"label": "opt1", "title": "Plant Journal - Leafkeep",
                                              "subtitle": "Watering Reminder", "keywords": "light,meter", "gain_at_decision_pct": 14}]
    (ws / "listings.json").write_text(json.dumps(L))
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "out")
    d = json.loads((ws / "out" / "recheck_us_en-US.json").read_text())
    labels = [r["label"] for r in d["sets"]]
    assert len(labels) == len(set(labels))
    alt = next(r for r in d["sets"] if r["label"] == "opt1")
    assert alt["title"] == "Plant Journal - Leafkeep" and alt["vetted"] and alt["needs"] == 24.0  # passed over at 14%
    new = next(r for r in d["sets"] if r["label"] == "opt1-2")  # this run's first optimizer set
    assert new["title"] != alt["title"] and not new["vetted"] and new["needs"] == 10.0
    r = run("recheck.py", ws / "en-US.json", "--offline", "--no-search", "--out", ws / "out", "--set", "opt1|A - Leafkeep|B|c",
            check=False)
    assert r.returncode and "already used" in r.stderr


def test_adopt_renames_optimizer_labels_and_keeps_the_decision_date_on_rebaseline(ws):
    (ws / "results").mkdir()
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "first")
    d = json.loads((ws / "first" / "recheck_us_en-US.json").read_text())
    opt = next(r for r in d["sets"] if r["label"].startswith("opt"))
    (ws / "results" / "en-US.md").write_text(f"## Top 10\n\n| # | Title | Subtitle | Note |\n|---|---|---|---|\n"
                                             f"| 1 | {opt['title']} | {opt['subtitle']} | Reads naturally. |\n")
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "second")
    run("listings.py", "adopt", ws, "--report", ws / "second" / "recheck_us_en-US.json", "--pick", "live", "--rebaseline", "--write")
    e = json.loads((ws / "listings.json").read_text())["listings"]["en-US"]
    assert e["decided"] == "2026-09-01" and e["data_date"] == "2026-11-01"
    assert [x["label"] for x in e["alternatives"]] == ["alt1"] and e["alternatives"][0]["title"] == opt["title"]


def test_report_page_keeps_one_listing_scored_in_two_stores(ws, report):
    d = json.loads(report.read_text())
    other = ws / "out" / "recheck_de_en-US.json"
    other.write_text(json.dumps(dict(d, store="de")))
    out = run("report.py", ws, "--reports", report, other, "--out", ws / "page.html").stdout
    assert "| United States (en-US) |" in out and "| Germany (en-US) |" in out


def test_writeup_takes_an_optimizer_row_by_its_number(ws):
    run("aso_engine.py", "optimize", ws / "en-US.json", "--offline")
    card = json.loads((ws / "scorecard_us_en-US.json").read_text())
    n = next(i for i, s in enumerate(card, 1) if not s.get("lint"))
    run("writeup.py", ws / "en-US.json", "--pick", str(n), "--offline")
    assert f"| Title | {card[n - 1]['title']} |" in (ws / "results" / "en-US.md").read_text()


def test_a_second_listing_in_a_store_is_scored_by_what_it_adds(ws):
    """Rule B: a keyword the store's other listing already holds in an equal or better field is worth nothing here."""
    L = json.loads((ws / "listings.json").read_text())
    L["listings"]["es-MX"].update(title="Plant Care - Leafkeep", subtitle="Riego", keywords="planta",
                                  cross={"with": "en-US", "market_file": "en-US.json", "role": "secondary", "rule": "B"})
    (ws / "listings.json").write_text(json.dumps(L))
    run("recheck.py", ws / "es-MX.json", "--locale", "es-MX", "--offline", "--no-search", "--out", ws / "out")
    d = json.loads((ws / "out" / "recheck_us_es-MX.json").read_text())
    R = d["report"]
    assert R["cross_with"] == "en-US" and R["cross_rule"] == "B"
    care = next(r for r in R["covered"] if r["phrase"] == "plant care")
    assert care["value"] == 0  # en-US has "plant care" in its title too
    live = next(r for r in d["sets"] if r["label"] == "live")
    assert round(sum(r["value"] for r in R["covered"]), 1) == round(live["added_now"], 1) == 0.0
    assert all(r["why"] == "other" for r in R["missed"] if r["phrase"] in ("watering reminder", "plant journal"))


THIN = [{"ratingCount": n} for n in (79, 42, 4, 1, 0, 0, 0, 0, 0, None)]
BUSY = [{"ratingCount": n} for n in (140000, 52000, 15000, 9000, 2500, 700, 300, 120, 90, 40)]


def bundled_model():
    return E.load_model(str(SCRIPTS / "model.json"))


def test_open_keyword_is_a_top_10_with_few_ratings_at_any_rank():
    bundled_model()
    assert E.is_open(THIN) and not E.is_open(BUSY)
    mixed = [{"ratingCount": n} for n in (900, 4000, 20, 5000, 12000, 1, 3, 2, 0, 2)]  # a few large apps, the rest tiny
    assert E.is_open(mixed)
    share, rank = E.reach(mixed, 300)
    assert rank == 5 and share == pytest.approx(0.1 * E.tap_share(5))  # #5 behind the large apps: still unproven


def test_tap_share_is_the_calibrated_curve_with_no_jackpot_at_rank_1():
    """What apps predicted at a rank really earn (backtest, model.json _sources): flat over the top 3, never rising."""
    bundled_model()
    shares = [E.tap_share(r) for r in range(1, 12)]
    assert shares[0] == shares[1] == shares[2] == 0.065 and shares[3] == 0.035 and shares[9] == 0.014 and shares[10] == 0.002
    assert shares == sorted(shares, reverse=True)


def test_an_open_keyword_counts_at_a_tenth_of_its_tap_share():
    bundled_model()
    assert E.open_value() == 0.1
    share, rank = E.reach(THIN, 300)
    assert rank == 1 and share == pytest.approx(0.1 * E.tap_share(1))
    assert E.reach(THIN, 2) == (pytest.approx(0.1 * E.tap_share(4)), 4)  # lower in the same top 10: reduced too
    assert E.reach(BUSY, 10 ** 6) == (E.tap_share(1), 1)  # #1 among heavily rated apps: demand is proven
    with E.open_value_as(1.0):                            # the full estimate, and back
        assert E.reach(THIN, 300)[0] == E.tap_share(1)
    assert E.open_value() == 0.1


def test_a_model_without_open_keyword_counts_open_keywords_in_full():
    """A workspace model.json frozen before the rule keeps its old scores."""
    bundled_model()
    saved = E.MODEL.pop("open_keyword")
    try:
        assert E.open_value() == 1.0 and E.is_open(THIN)
        assert E.reach(THIN, 300)[0] == E.tap_share(1)
        with E.open_value_as(0.0):
            assert E.reach(THIN, 300)[0] == 0
        assert E.open_value() == 1.0
    finally:
        E.MODEL["open_keyword"] = saved


def thin_top_10(ws, phrase):
    """Rewrite one phrase's cached top 10 as apps with almost no ratings."""
    rows = [{"appStoreId": str(2000 + i), "name": f"Tiny {i}", "subtitle": "", "ratingCount": n}
            for i, n in enumerate((79, 42, 4, 1, 0, 0, 0, 0, 0, 0))]
    (ws / "cache" / "us" / "serp" / E.serp_file(phrase)).write_text(json.dumps(rows))


def test_open_keywords_count_reduced_with_the_full_estimate_beside(ws):
    thin_top_10(ws, "plant journal")
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "out", "--horizons", "now=300",
        "--set", "mine|Plant Journal - Leafkeep|Watering Reminder|light,meter,log")
    d = json.loads((ws / "out" / "recheck_us_en-US.json").read_text())
    R = d["report"]
    assert R["open_value"] == 0.1
    mine = next(c for c in R["combos"] if c["label"] == "mine")
    live = next(c for c in R["combos"] if c["live"])
    assert mine["taps_sure"] <= mine["taps"] < mine["taps_full"]  # ◇ in its title: counted, but at a tenth
    assert all(c["taps_sure"] <= c["taps"] <= c["taps_full"] for c in R["combos"])
    m = market(ws)
    m.m["horizon_ratings"] = 300
    full = m.phrase_value("plant journal", 300)[0] / 0.1          # relevance M, in the title
    assert mine["taps_full"] - mine["taps_sure"] == pytest.approx(full, abs=1.5)
    md = (ws / "out" / "recheck_us_en-US.md").read_text()
    assert "plant journal ◇" in md and "Taps a day at full estimate" in md and "counts at 10% of its estimate" in md
    assert "Taps a day without ◇" not in md
    assert live["taps_full"] >= live["taps"]


def test_open_keywords_are_split_for_a_listing_scored_with_another(ws):
    """Paired scoring (the store also searches another listing) reduces open keywords and shows the full estimate too."""
    thin_top_10(ws, "plant journal")
    L = json.loads((ws / "listings.json").read_text())
    L["listings"]["es-MX"].update(title="Plant Journal - Leafkeep", subtitle="Riego", keywords="planta", cross={
        "with": "en-US", "market_file": "en-US.json", "role": "secondary", "rule": "B", "tags": {"plant journal": "H"}})
    (ws / "listings.json").write_text(json.dumps(L))
    run("recheck.py", ws / "es-MX.json", "--locale", "es-MX", "--offline", "--no-search", "--out", ws / "out",
        "--horizons", "now=300")
    R = json.loads((ws / "out" / "recheck_us_es-MX.json").read_text())["report"]
    live = next(c for c in R["combos"] if c["live"])
    assert R["both_listings"] and live["taps_sure"] <= live["taps"] < live["taps_full"]
    assert any(r["open"] and r["phrase"] == "plant journal" for r in R["covered"])
    assert "Taps a day at full estimate" in (ws / "out" / "recheck_us_es-MX.md").read_text()


def test_without_open_keywords_the_report_has_no_full_estimate_column(ws):
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "out")
    d = json.loads((ws / "out" / "recheck_us_en-US.json").read_text())
    assert all(c["taps_full"] == c["taps"] == c["taps_sure"] for c in d["report"]["combos"])
    assert "Taps a day at full estimate" not in (ws / "out" / "recheck_us_en-US.md").read_text()


def test_combinations_show_read_sets_and_at_most_two_optimizer_sets_per_title(ws):
    run("recheck.py", ws / "en-US.json", "--offline", "--out", ws / "out",
        "--set", "mine|Plant Journal - Leafkeep|Watering Reminder|light,meter,log")
    d = json.loads((ws / "out" / "recheck_us_en-US.json").read_text())
    combos = d["report"]["combos"]
    assert {"live", "mine"} <= {c["label"] for c in combos} and len(combos) <= 12
    unread = [c["title"] for c in combos if c["note"].startswith("Made by the optimizer") and not c["suggested"]]
    assert all(unread.count(t) <= 2 for t in unread)
    assert all(c["taps_sure"] <= c["taps"] <= c["taps_full"] for c in combos)


# ----------------------------------------------------------------------------- fixed score, the 10% rule, one report per date
def recheck_json(ws, out, *args):
    run("recheck.py", ws / "en-US.json", "--offline", "--no-search", "--out", ws / out, *args)
    return json.loads((ws / out / "recheck_us_en-US.json").read_text())


def test_a_keywords_score_does_not_move_when_another_keyword_spikes(ws):
    before = {r["phrase"]: r for r in recheck_json(ws, "a")["report"]["title_c"]}
    pops = ws / "cache" / "us" / "pops.json"
    p = json.loads(pops.read_text())
    p["plant tracker"][0] = 90  # another keyword's popularity spikes
    pops.write_text(json.dumps(p))
    after = {r["phrase"]: r for r in recheck_json(ws, "b")["report"]["title_c"]}
    assert after["plant tracker"]["taps"] > 10 * before["plant tracker"]["taps"]
    for k in ("plant care", "plant care app"):
        assert (after[k]["taps"], after[k]["score"]) == (before[k]["taps"], before[k]["score"]) and after[k]["score"] > 0


KW_ONLY = "kw|" + LIVE[0] + "|" + LIVE[1] + "|"


def test_a_change_needs_10_percent_more_taps_a_day(ws):
    d = recheck_json(ws, "nine", "--set", KW_ONLY + "houseplant,light,meter,log,photo,guide,tracker,diary")
    kw = next(r for r in d["sets"] if r["label"] == "kw")
    assert 5 <= kw["gain_pct"] < 10 and d["margin"] == kw["gain_pct"]
    assert d["state"] == "keep" and f"would bring {kw['gain_pct']:.1f}% more taps a day; a change needs 10% or more" in d["headline"]
    d = recheck_json(ws, "ten", "--set", KW_ONLY + "houseplant,light,meter,log,photo,guide,schedule,tracker")
    kw = next(r for r in d["sets"] if r["label"] == "kw")
    assert kw["gain_pct"] >= 10 and d["state"] == "change" and d["best"] == "kw"
    live = next(r for r in d["sets"] if r["label"] == "live")
    assert d["headline"].startswith("Change suggested: keep the title and subtitle and update the keyword field (+tracker): "
                                    f"{kw['gain_pct']:.1f}% more taps a day") and f"score {live['score_now']} to {kw['score_now']}" in d["headline"]


def test_a_keyword_field_only_change_counts_as_read_and_shows_the_diff(ws):
    d = recheck_json(ws, "out", "--set", KW_ONLY + "houseplant,light,meter,log,schedule,tracker,routine")
    assert next(r for r in d["sets"] if r["label"] == "kw")["vetted"]
    c = next(c for c in d["report"]["combos"] if c["label"] == "kw")
    assert c["note"] == "Same title and subtitle. Keyword field: +tracker, +routine; −photo, −guide"


def test_an_old_margin_is_ignored_and_reported_and_a_recorded_gain_raises_the_bar(ws):
    L = json.loads((ws / "listings.json").read_text())
    L["listings"]["en-US"]["alternatives"] = [
        {"label": "old", "title": "Plant Journal - Leafkeep", "subtitle": "Watering Reminder", "keywords": "light,meter",
         "margin_at_decision": 9.0},
        {"label": "new", "title": "Plant Tracker - Leafkeep", "subtitle": "Watering Reminder", "keywords": "light,meter",
         "gain_at_decision_pct": 14}]
    L["listings"]["en-US"]["scores_at_decision"] = {"date": "2026-09-01", "robust": 99, "decision": 99.0,
                                                    "taps_per_day": {"6 months": 144}}  # written before the fixed score
    (ws / "listings.json").write_text(json.dumps(L))
    assert "old relative scale (robust 99, decision 99.0)" in run(
        "recheck.py", ws / "en-US.json", "--offline", "--no-search", "--compare", "--out", ws / "cmp").stdout
    d = recheck_json(ws, "out")
    needs = {r["label"]: r["needs"] for r in d["sets"]}
    assert needs["old"] == 10.0 and needs["new"] == 24.0
    assert d["old_scale_alternatives"] == ["old"]
    assert "Recorded on the old relative scale" in (ws / "out" / "recheck_us_en-US.md").read_text()


def test_by_default_a_report_compares_nothing(ws):
    d = recheck_json(ws, "out")
    R = d["report"]
    assert d["drift"] is None and d["scale"] is None and d["sensitivity"] is None and d["data_then"] is None
    assert R["late_n"] == 0 and d["state"] != "remeasure"
    assert not any(r["late"] or r["pop_then"] is not None for r in R["title_c"] + R["sub_c"] + R["covered"] + R["missed"])
    assert all(c["gain_held"] is None for c in R["combos"]) and not any("gain_held_pct" in r for r in d["sets"])
    owner, details = (ws / "out" / "recheck_us_en-US.md").read_text().split("## Details: how the verdict was reached")
    assert "⚠" not in owner and "This report compares nothing" in details
    assert recheck_json(ws, "cmp", "--compare")["drift"] is not None
