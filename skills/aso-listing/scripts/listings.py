#!/usr/bin/env python3
"""listings.json and the workspace around it, written by code instead of by hand.

    init    create a workspace: app profile, model, one market file per listing, listings.json
    import  build or update listings.json from a Markdown table (Listing | Title | Subtitle | Keyword field)
    cross   record that a storefront also searches another listing of the app (rule A, B or AB)
    adopt   write the owner's pick into listings.json from a recheck report's .json, every decision field together

Every command that changes a file shows the change and writes only with --write, which an agent passes
after the owner said yes to what was shown. Nothing here calls Astro.

Run: python3 listings.py init <workspace> --app NAME --brand BRAND --listing en-US=us [--listing fr-CA=ca ...]
                              [--astro-app-id ID] [--category-id 6015] [--write]
     python3 listings.py import <workspace> --table FILE.md [--decided YYYY-MM-DD] [--data-date YYYY-MM-DD]
                                [--app NAME] [--brand BRAND] [--astro-app-id ID] [--write]
     python3 listings.py cross <workspace> --locale fr-CA --with en-CA --market-file ca.json --role secondary
                               --rule B [--tag "phrase=H" ...] [--write]
     python3 listings.py adopt <workspace> --report rechecks/<date>/recheck_<store>_<locale>.json --pick LABEL
                               [--alternatives v1,v2] [--rebaseline] [--write]
"""
import argparse, datetime, json, os, re, shutil, sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "assets")
sys.path.insert(0, HERE)
import aso_engine as E  # noqa: E402

DECISION_FIELDS = ("title", "subtitle", "keywords", "decided", "data_date", "data_refresh_ids", "data_fingerprint",
                   "scores_at_decision", "alternatives")


def lpath(ws):
    return os.path.join(ws, "listings.json")


def load(ws):
    p = lpath(ws)
    return json.load(open(p)) if os.path.exists(p) else None


def show_change(before, after):
    """Print only the keys that change, as JSON."""
    keys = sorted(set(before) | set(after), key=lambda k: (k not in DECISION_FIELDS, k))
    for k in keys:
        if before.get(k) != after.get(k):
            print(f"  {k}: {json.dumps(before.get(k), ensure_ascii=False)}\n"
                  f"  {' ' * len(k)}→ {json.dumps(after.get(k), ensure_ascii=False)}")


def save(ws, L, write):
    if not write:
        print("\nNothing written. Show this to the owner; rerun with --write after their yes.")
        return
    os.makedirs(ws, exist_ok=True)
    E.write_json(lpath(ws), L, ensure_ascii=False, indent=1)
    print(f"\nwritten: {lpath(ws)}")


def lint_entry(ws, locale, e):
    """Store-rule breaches of a listing, against its market file: listed in market_files, else named after the
    locale, else any market file in the workspace whose "locale" is this one (older workspaces: de.json)."""
    names = list(e.get("market_files") or []) + [f"{locale}.json"]
    names += sorted(f for f in os.listdir(ws) if f.endswith(".json")) if os.path.isdir(ws) else []
    for mf in dict.fromkeys(names):
        p = os.path.join(ws, mf)
        if not os.path.exists(p):
            continue
        try:
            m = json.load(open(p))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(m, dict) and m.get("locale") == locale and {"limits", "brand", "lang"} <= set(m):
            m["stopwords"] = sorted({E.fold(w) for w in m.get("stopwords", [])})
            return E.lint(m, e.get("title", ""), e.get("subtitle", ""), e.get("keywords", "")), mf, m["store"]
    return None, None, None


# ----------------------------------------------------------------------------- init
def cmd_init(a):
    ws = os.path.abspath(a.workspace)
    plan, L = [], load(ws)
    if not os.path.exists(os.path.join(ws, "app-profile.md")):
        plan.append(("copy", os.path.join(ASSETS, "app-profile.md"), "app-profile.md"))
    if not os.path.exists(os.path.join(ws, "model.json")):
        plan.append(("copy", os.path.join(HERE, "model.json"), "model.json"))
    new = L is None
    L = L or {"app": a.app, "brand": a.brand, "platform": "iOS", "astro_app_id": a.astro_app_id, "app_store_id": None,
              "launched": None, "strategy_doc": None, "listings": {}}
    tmpl = json.load(open(os.path.join(ASSETS, "market-template.json")))
    for spec in a.listing:
        if "=" not in spec:
            sys.exit(f"--listing {spec!r}: use LOCALE=STORE[,STORE…], e.g. en-US=us or en-GB=gb,ie")
        locale, stores = spec.split("=", 1)
        stores = [s.strip().lower() for s in stores.split(",") if s.strip()]
        mf = f"{locale}.json"
        if locale not in L["listings"]:
            L["listings"][locale] = {"market_files": [mf], "storefronts": stores}
        if not os.path.exists(os.path.join(ws, mf)):
            m = {k: v for k, v in tmpl.items()}
            m.update(store=stores[0], locale=locale, lang=locale.split("-")[0].lower(), brand=a.brand)
            if a.category_id:
                m["category_id"] = str(a.category_id)
            plan.append(("market", m, mf))
    print(f"Workspace {ws}:")
    for kind, src, dest in plan:
        print(f"  create {dest}" + (" (from the template: fill every <…>)" if kind == "market" else ""))
    print(f"  {'create' if new else 'update'} listings.json: listings {', '.join(L['listings'])}")
    if not a.write:
        print("\nNothing written. Rerun with --write to create these (existing files are never overwritten).")
        return
    os.makedirs(ws, exist_ok=True)
    for kind, src, dest in plan:
        if kind == "copy":
            shutil.copy2(src, os.path.join(ws, dest))
        else:
            E.write_json(os.path.join(ws, dest), src, ensure_ascii=False, indent=1)
    E.write_json(lpath(ws), L, ensure_ascii=False, indent=1)
    print("\nwritten. Next: fill app-profile.md, then each market file (references/runbook.md step 1).")


# ----------------------------------------------------------------------------- import
HEAD = {"listing": ("listing", "locale"), "title": ("title",), "subtitle": ("subtitle",), "keywords": ("keyword",)}


def parse_table(text):
    """Rows of the first Markdown table whose header names a listing, title, subtitle and keyword column."""
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if not ln.startswith("|"):
            continue
        cells = [c.strip().lower() for c in ln.strip("|").split("|")]
        cols = {}
        for key, names in HEAD.items():
            hit = [j for j, c in enumerate(cells) if any(n in c for n in names) and not (key == "title" and "subtitle" in c)]
            if hit:
                cols[key] = hit[0]
        if len(cols) < 4:
            continue
        rows = []
        for row in lines[i + 1:]:
            if not row.startswith("|"):
                break
            c = [x.strip().strip("`").strip("*").strip() for x in row.strip("|").split("|")]
            if set("".join(c)) <= set("-: "):
                continue  # the |---|---| line
            rows.append({k: c[j] if j < len(c) else "" for k, j in cols.items()})
        return rows
    sys.exit("No table with Listing, Title, Subtitle and Keyword columns found.")


def cmd_import(a):
    ws = os.path.abspath(a.workspace)
    rows = parse_table(open(a.table).read())
    L = load(ws) or {"app": None, "brand": None, "platform": "iOS", "astro_app_id": None, "app_store_id": None,
                     "launched": None, "strategy_doc": None, "listings": {}}
    for key, val in (("app", a.app), ("brand", a.brand or a.app), ("astro_app_id", a.astro_app_id)):
        if val:
            L[key] = val
    bad = 0
    print(f"{len(rows)} listing(s) read from {a.table}:\n")
    for r in rows:
        loc = r["listing"].split()[0]
        before = dict(L["listings"].get(loc, {}))
        kw = ",".join(w.strip() for w in r["keywords"].split(",") if w.strip())  # "a, b" -> "a,b"; "a b" stays
        after = dict(before, title=r["title"], subtitle=r["subtitle"], keywords=kw)
        changed = bool(before) and any(before.get(k) != after[k] for k in ("title", "subtitle", "keywords"))
        if changed:  # another text was never decided: its decision record must not carry over
            for k in ("decided", "data_date", "data_refresh_ids", "data_fingerprint", "scores_at_decision", "alternatives"):
                after.pop(k, None)
        if a.decided:
            after["decided"] = a.decided
        if a.data_date:
            after["data_date"] = a.data_date
            after.pop("data_refresh_ids", None)  # a date given by hand replaces any recorded refresh id
            after.pop("data_fingerprint", None)  # and the fingerprint of the data that id named
        issues, mf, store = lint_entry(ws, loc, after)
        if mf and not after.get("market_files"):  # the refresh rechecks a listing through its market file
            after["market_files"] = [mf]
            after.setdefault("storefronts", [store])
        L["listings"][loc] = after
        lens = f"{len(after['title'])}/{len(after['subtitle'])}/{len(after['keywords'])} chars"
        print(f"{loc}: {'new' if not before else 'text changed, decision record cleared' if changed else 'unchanged text'}, {lens}"
              + (f"; lint ({mf}): {'; '.join(issues)}" if issues else (" ; lint ok" if mf else "; no market file to lint against")))
        show_change(before, after)
        bad += bool(issues)
    if bad:
        print(f"\n{bad} listing(s) break a store rule as written: check them against the source before writing.")
    save(ws, L, a.write)


# ----------------------------------------------------------------------------- cross
def cmd_cross(a):
    ws = os.path.abspath(a.workspace)
    L = load(ws)
    if not L or a.locale not in L.get("listings", {}):
        sys.exit(f"{a.locale} is not in {lpath(ws)}: import or init it first.")
    if a.with_ not in L["listings"]:
        sys.exit(f"{a.with_} is not in listings.json: the other listing must be recorded too.")
    if not os.path.exists(os.path.join(ws, a.market_file)):
        sys.exit(f"{a.market_file} not found in {ws}.")
    tags = {}
    for t in a.tag:
        p, r = t.rsplit("=", 1)
        if r not in E.REL:
            sys.exit(f"--tag {t!r}: tag must be one of {', '.join(E.REL)}")
        tags[p.strip()] = r
    e = L["listings"][a.locale]
    before = dict(e)
    e["cross"] = {"with": a.with_, "market_file": a.market_file, "role": a.role, "rule": a.rule, **({"tags": tags} if tags else {})}
    print(f"{a.locale}:")
    show_change(before, e)
    save(ws, L, a.write)


# ----------------------------------------------------------------------------- adopt
def alt_label(label, i):
    """A stable label for a recorded runner-up: the optimizer's run-local names (opt3, x2) become alt<i>."""
    if label == "live":
        return "previous live"
    return f"alt{i}" if re.fullmatch(r"(opt|x)\d+(-\d+)?", label) else label


RULE_GAIN_PCT = 10  # recheck.py's rule: a change needs 10% more taps a day


def gain_vs(r, pick):
    """A set's gain vs the pick in percent, over the same scenarios the recheck averaged (exact when the report
    carries each set's scenario taps; else from both gains vs the live set, which is exact when the pick is live)."""
    if r.get("scenario_taps") and pick.get("scenario_taps"):
        return E.gain_pct(r["scenario_taps"], pick["scenario_taps"])
    if r.get("gain_pct") is None or pick.get("gain_pct") is None:
        return None
    return round(100 * ((1 + r["gain_pct"] / 100) / (1 + pick["gain_pct"] / 100) - 1), 1)


def cmd_adopt(a):
    rep = json.load(open(a.report))
    if "sets" not in rep or "verdict" not in rep:
        sys.exit(f"{a.report} is not a recheck report (.json written by recheck.py).")
    ws = os.path.abspath(a.workspace)
    L = load(ws)
    loc = rep["locale"]
    if not L or loc not in L.get("listings", {}):
        sys.exit(f"{loc} is not in {lpath(ws)}.")
    e = L["listings"][loc]
    rows = {r["label"]: r for r in rep["sets"]}
    if a.pick not in rows:
        sys.exit(f"--pick {a.pick!r} is not in the report; labels: {', '.join(rows)}")
    pick = rows[a.pick]
    if pick["lint"]:
        sys.exit(f"{a.pick} breaks a store rule ({'; '.join(pick['lint'])}): it can't ship.")
    if not pick["vetted"]:
        sys.exit(f"{a.pick} came from the optimizer and has not had the native-speaker read. Read it, rerun the recheck "
                 f"with it as --set \"label|title|subtitle|keywords\", then adopt that label.")
    if a.pick == "live" and e.get("decided") and not a.rebaseline:
        sys.exit("The pick is the live listing, which already has a decision: a KEEP changes nothing in listings.json. "
                 "Pass --rebaseline only if the owner wants this report's data to become the new reference point.")
    live = rows["live"]
    if (live["title"], live["subtitle"], live["keywords"]) != (e.get("title"), e.get("subtitle"), e.get("keywords")):
        sys.exit("The report's live listing differs from listings.json: this report was made for another live set. "
                 "Rerun the recheck on the current listings.json.")
    if "gain_pct" not in pick:
        sys.exit(f"{a.report} was written by an older recheck.py (relative scores, no gain in taps a day). Rerun the "
                 "recheck, then adopt from the new report.")
    cross_both = rep.get("cross") and rep.get("rule") != "A"
    taps = pick["taps_B_now"] if cross_both else pick["taps_now"]
    ph = rep.get("primary_horizon")
    scores = {"date": rep["date"], "score": pick.get("score_now", E.fixed_score(round(taps.get(ph, next(iter(taps.values())))))),
              "taps_per_day": {h: round(v) for h, v in taps.items()}}
    if cross_both:
        scores["taps_per_day_basis"] = "both listings searched"
    vs_pick = {r["label"]: gain_vs(r, pick) for r in rep["sets"]}
    if a.alternatives is None:
        # Default: every read, rule-clean set that brings 10%+ more taps a day than the pick (the owner is passing it
        # over, so it must gain more before a recheck reopens the choice), and the best others up to 3 in all.
        alts = sorted([r for r in rep["sets"] if r["label"] != a.pick and r["vetted"] and not r["lint"]
                       and vs_pick[r["label"]] is not None], key=lambda r: -vs_pick[r["label"]])
        lead = [r for r in alts if vs_pick[r["label"]] >= RULE_GAIN_PCT]
        alts = lead + [r for r in alts if r not in lead][:max(0, 3 - len(lead))]
    else:
        alts = []
        for lab in [x for x in a.alternatives.split(",") if x]:
            r = rows.get(lab)
            if not r:
                sys.exit(f"--alternatives: {lab!r} is not in the report.")
            if not r["vetted"] or r["lint"]:
                sys.exit(f"--alternatives: {lab} is {'not vetted' if not r['vetted'] else 'breaking a store rule'}: only "
                         "native-speaker-read, rule-clean sets can be recorded.")
            alts.append(r)
    ref = rep.get("refresh") or {}
    data_date = ref.get("date") or (rep.get("data_now") or [None])[0]
    after = dict(e, title=pick["title"], subtitle=pick["subtitle"], keywords=pick["keywords"],
                 decided=e["decided"] if a.pick == "live" and e.get("decided") else datetime.date.today().isoformat(),
                 data_date=data_date, scores_at_decision=scores,
                 alternatives=[{"label": alt_label(r["label"], i), "title": r["title"],
                                "subtitle": r["subtitle"], "keywords": r["keywords"],
                                "gain_at_decision_pct": vs_pick[r["label"]]}
                               for i, r in enumerate(alts, 1)])
    if ref.get("id"):
        after["data_refresh_ids"] = dict(e.get("data_refresh_ids") or {}, **{rep["store"]: ref["id"]})
    else:
        after.pop("data_refresh_ids", None)  # the data has no refresh id (a cache from before the skill)
    # What the report scored (tags, popularity, difficulty): the refresh id alone survives `measure --repop` and a retag.
    if rep.get("data_fingerprint"):
        after["data_fingerprint"] = rep["data_fingerprint"]
    else:
        after.pop("data_fingerprint", None)  # a report from before the fingerprint: the id or date decides alone
    if a.pick != "live" and rep.get("verdict_safe", rep["verdict"]) != "CHANGE":
        print(f"! The report's safe verdict is {rep.get('verdict_safe', rep['verdict'])}: adopting {a.pick} is the "
              "owner's call against it. Record why in notes.")
    print(f"{loc}: adopt {a.pick} from {os.path.relpath(a.report, ws)} (data {data_date})")
    show_change(e, after)
    L["listings"][loc] = after
    save(ws, L, a.write)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="create a workspace")
    p.add_argument("workspace")
    p.add_argument("--app", required=True)
    p.add_argument("--brand", required=True, help="brand exactly as it appears in the title")
    p.add_argument("--listing", action="append", required=True, help="LOCALE=STORE[,STORE…], e.g. en-US=us")
    p.add_argument("--astro-app-id")
    p.add_argument("--category-id", help="Apple genre id, e.g. 6015 Finance")
    p.add_argument("--write", action="store_true")
    p = sub.add_parser("import", help="listings.json from a Markdown table")
    p.add_argument("workspace")
    p.add_argument("--table", required=True, help="Markdown file holding the table")
    p.add_argument("--app", help="app name (when listings.json is new)")
    p.add_argument("--brand", help="brand as in the titles (default: the app name)")
    p.add_argument("--astro-app-id", help="the app's id in Astro (placeholder before launch)")
    p.add_argument("--decided")
    p.add_argument("--data-date")
    p.add_argument("--write", action="store_true")
    p = sub.add_parser("cross", help="record a cross-listing")
    p.add_argument("workspace")
    p.add_argument("--locale", required=True)
    p.add_argument("--with", dest="with_", required=True)
    p.add_argument("--market-file", required=True, help="the other listing's market file (secondary: the storefront's own)")
    p.add_argument("--role", choices=["primary", "secondary"], required=True)
    p.add_argument("--rule", choices=["A", "B", "AB"], required=True)
    p.add_argument("--tag", action="append", default=[], help="phrase=H|M|L|X used only for this pair")
    p.add_argument("--write", action="store_true")
    p = sub.add_parser("adopt", help="write the owner's pick from a recheck report")
    p.add_argument("workspace")
    p.add_argument("--report", required=True, help="recheck_<store>_<locale>.json")
    p.add_argument("--pick", required=True, help="label of the chosen set in the report (vetted, rule-clean)")
    p.add_argument("--alternatives", help="comma-separated labels of read runners-up (default: all that bring 10%% more "
                   "taps a day than the pick, and the best others up to 3)")
    p.add_argument("--rebaseline", action="store_true",
                   help="record the live set again on this report's data and options (the decision date stays)")
    p.add_argument("--write", action="store_true")
    a = ap.parse_args()
    {"init": cmd_init, "import": cmd_import, "cross": cmd_cross, "adopt": cmd_adopt}[a.cmd](a)


if __name__ == "__main__":
    main()
