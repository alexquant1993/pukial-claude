#!/usr/bin/env python3
"""Recheck a live listing on one date's data: KEEP or CHANGE. One report per date, each independent.

Never calls Astro. Refresh the data first (Astro open):
    python3 aso_engine.py serp <market.json> --fresh --app-id <id>
which keeps the old cache as <workspace>/history/<date>/<store>/ and re-measures everything.

Run: python3 recheck.py <market.json> [--workspace DIR] [--listings PATH] [--locale en-US]
         [--live "title|subtitle|keywords"] [--compare] [--snapshot DIR] [--since-last] [--noise 5]
         [--out DIR] [--no-search]

Reports, for the live listing in listings.json, on today's data alone:
  - the live set, the recorded runners-up and the optimizer's best sets, each with its taps a day, its fixed
    score (aso_engine.fixed_score: every 10 points is twice the taps) and its gain: how many percent more (or
    fewer) taps a day it brings than the live set, averaged (geometric mean) over the model's assumption scenarios
  - the verdict by the 10% rule: CHANGE only if another set brings at least 10% more taps a day than the live one
  - a keep when today's data is the data the listing was decided on
With --compare (implied by --snapshot / --since-last) it also compares with earlier data (default: the data the
listing was decided on): popularity moves and floor crossings, top-10 entrants / leavers, the live set then vs now,
and the scale check, which holds keywords that jumped from near zero at their old values and keeps the listing
unless a set reaches the bar both ways.
Writes <workspace>/rechecks/<today>/recheck_<store>_<locale>.md/.json (or --out).
"""
import argparse, copy, datetime, glob, hashlib, json, os, statistics, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aso_engine as E  # noqa: E402
import crosslisting as C  # noqa: E402
import top10 as T  # noqa: E402

FILE_DATES = "; copying a cache resets file dates, so treat it as approximate"
RULE_GAIN_PCT = 10  # owner's rule: a change needs at least 10% more taps a day than the live listing; ties stay live


def recorded_snapshot(ws, mk, entry, since_last=False):
    """What to compare with, never just the newest folder (an extra or half-refreshed one must not win).

    Default: the data the listing was decided on. `data_refresh_ids[store]` in listings.json (the `id`
    of the refreshed.json the decision was made on) finds it exactly, wherever it was moved;
    `data_date` finds history/<data_date>/<store> (if a day has several snapshots, the last one);
    otherwise the marker's `baseline`, which every refresh carries forward.
    --since-last compares with the snapshot the last refresh took instead.
    Returns (path or None, marker, how it was chosen).
    """
    m = mk.astro.marker() or {}
    store = mk.m["store"]
    if not since_last:
        rid = (entry.get("data_refresh_ids") or {}).get(store)
        if rid:
            if m.get("id") == rid:
                return None, m, "decided on the current data"
            for mf in sorted(glob.glob(os.path.join(ws, "history", "*", store, "refreshed.json"))):
                if json.load(open(mf)).get("id") == rid:
                    return os.path.dirname(mf), m, "decision-time data (listings.json data_refresh_ids)"
        dd = entry.get("data_date")
        if dd:
            same_day = sorted(glob.glob(os.path.join(ws, "history", dd, store)) + glob.glob(os.path.join(ws, "history", f"{dd}-*", store)),
                              key=lambda x: (len(x), x))
            if m.get("date") == dd or (not m and mk.astro.data_date()[0] == dd):
                how = "decided on the current data"
                if same_day:
                    how += (f" (by data_date alone; {len(same_day)} snapshot(s) from that day exist too, so this is a guess: "
                            "record data_refresh_ids)")
                return None, m, how
            if same_day:
                how = "decision-time data (listings.json data_date)"
                if len(same_day) > 1:
                    how += f"; {len(same_day)} snapshots that day, took the last: record data_refresh_ids to remove the doubt"
                return same_day[-1], m, how
    key = "snapshot" if since_last else "baseline"
    for k, how in ((key, "since the last refresh" if since_last else "first snapshot since the decision (baseline)"),
                   ("snapshot", "the last refresh's snapshot")):
        if m.get(k) and os.path.isdir(os.path.join(ws, m[k])):
            return os.path.join(ws, m[k]), m, how
    return None, m, None


def data_fingerprint(now, pair=None):
    """Short hash of what the verdict stands on: every tagged phrase of the market file (folded) with its tag and its
    popularity and difficulty in the current cache, and for a paired listing the pair's tags the same way.
    listings.py adopt records it with the decision; the refresh id alone doesn't change after `measure --repop`,
    a retag or new phrases."""
    row = lambda p, r, pops: [p, r] + list(pops.get(p, [None, None])[:2])
    rows = [sorted(row(E.fold(p), r, now.pops) for p, r in now.m["relevance"].items())]
    if pair:
        rows.append(sorted(row(p, r, pair.P.pops) for p, r in pair.rel.items()))
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()[:16]


SAME_DATA = "decided on the current data"  # how recorded_snapshot words it
DATA_CHANGED = ("the decision's refresh, but its tags or popularity changed since (measure --repop, a retag or new "
                "phrases): judged as new data")


def load_entry(ws, listings_path, locale):
    path = listings_path or os.path.join(ws, "listings.json")
    if not os.path.exists(path):
        return None, {}
    L = json.load(open(path))
    return L, L.get("listings", {}).get(locale, {})


def open_at(path, ws, a, cache_dir=None, H=None, listings_dir=None):
    """H given: score at exactly those horizons (snapshots and pairs use the current market's, so then
    and now are comparable). Otherwise resolve them like the engine: --horizons, real ratings, listings."""
    mk = E.Market(path, ws, offline=True, cache_dir=cache_dir, overrides=a.overrides, allow_missing=cache_dir is not None,
                  platform=a.platform)
    if H:
        mk.m["rating_horizons"] = dict(H)
        mk.m["horizon_ratings"] = E.horizons(mk)[E.primary_horizon(mk)]
    else:
        E.apply_horizons(mk, ws, a.horizons, listings_dir)
    return mk


# ----------------------------------------------------------------------------- real data and context
def rank_label(r):
    return "out of top 100" if r is None or r >= 1000 else f"#{r}"


def history_at(hist, days):
    """Ranking about `days` ago from Astro's history (oldest first), or None."""
    if not hist:
        return None
    end = datetime.datetime.fromisoformat(hist[-1]["date"].replace("Z", "+00:00"))
    past = [h for h in hist if (end - datetime.datetime.fromisoformat(h["date"].replace("Z", "+00:00"))).days >= days]
    return past[-1]["ranking"] if past else None


def real_ranks(now, live, r0):
    """Real rank (Astro's tracking of the launched app) against the model's estimate, per live phrase."""
    perf = (E.load_real(now, "perf.json") or {}).get("rows")
    if not perf:
        return None
    _, _, rows = now.score(live["title"], live["subtitle"], live["keywords"], detail=True)
    out = []
    for r in rows:
        row = perf.get(E.fold(r["phrase"]))
        if not row:
            continue
        real = row.get("currentRanking")
        est = r["rank"]
        a = E.tap_share(est)
        b = E.tap_share(min(real, 11)) if real and real < 1000 else E.MODEL["tap_share_beyond"]
        hist = sorted(row.get("history") or [], key=lambda h: h["date"])
        out.append(dict(phrase=r["phrase"], field=r["field"], est=est, real=real, prev=row.get("previousRanking"),
                        d7=history_at(hist, 7), d30=history_at(hist, 30), d60=history_at(hist, 60),
                        trend=row.get("trend"), flag=max(a, b) / max(min(a, b), 1e-9) >= 3))
    return out


def rating_trend(now):
    row = (E.load_real(now, "ratings.json") or {}).get("app")
    if not row:
        return None
    hist = sorted(row.get("history") or [], key=lambda h: h["date"])
    at = lambda d: next((h["ratingCount"] for h in reversed(hist)
                         if (datetime.datetime.fromisoformat(hist[-1]["date"].replace("Z", "+00:00")) -
                             datetime.datetime.fromisoformat(h["date"].replace("Z", "+00:00"))).days >= d), None)
    return dict(count=row.get("currentCount"), rating=row.get("currentRating"), d7=at(7), d30=at(30), d90=at(90))


def leaders_view(now, then, live, r0):
    """Who holds #1 on the live listing's best phrases, their ratings now (and then), and 30-day growth
    for competitors Astro tracks."""
    comp = (E.load_real(now, "competitors.json") or {}).get("apps", {})
    _, _, rows = now.score(live["title"], live["subtitle"], live["keywords"], detail=True)
    out = []
    for r in rows[:10]:
        serp = now.astro.serp(r["phrase"])
        if not serp:
            continue
        top = serp[0]
        before = None
        if then and then.astro.has_serp(r["phrase"]):
            prev = {str(x.get("appStoreId")): x for x in then.astro.serp(r["phrase"])}
            before = prev.get(str(top.get("appStoreId")), {}).get("ratingCount")
        c = comp.get(str(top.get("appStoreId"))) or {}
        hist = sorted(c.get("history") or [], key=lambda h: h["date"])
        g30 = None
        if len(hist) >= 2:
            end = datetime.datetime.fromisoformat(hist[-1]["date"].replace("Z", "+00:00"))
            old = [h for h in hist if (end - datetime.datetime.fromisoformat(h["date"].replace("Z", "+00:00"))).days >= 30]
            if old:
                g30 = hist[-1]["ratingCount"] - old[-1]["ratingCount"]
        out.append(dict(phrase=r["phrase"], leader=top.get("name"), ratings=top.get("ratingCount") or 0, then=before,
                        growth30=g30, below_us=sum(1 for x in serp if (x.get("ratingCount") or 0) < max(r0, 1))))
    return out


def phrase_ideas(now, n=10):
    """Untagged, measured, above the floor, ranked by evidence of relevance (not popularity):
    found by discover, a tagged H/M phrase inside it (or it inside one) as a whole phrase, and its own
    cached top 10 sharing apps with our targets' top 10s. A shared word alone is not evidence."""
    bar = now.m.get("min_popularity", E.MODEL["min_popularity"])
    lang = now.m["lang"]
    known = {E.fold(p) for p in now.m["relevance"]}
    src = (E.load_discover(now) or {}).get("phrases", {})
    hm = [E.tokens(p, lang) for p, r in now.m["relevance"].items() if r in ("H", "M")]
    comp = {str(x.get("appStoreId")) for p in now.targets() for x in now.astro.serp(p)}
    out = []
    for k, v in now.pops.items():
        if v[0] <= bar or k in known or not E.related(now, k):
            continue
        ev, kt = [], E.tokens(k, lang)
        if k in src:
            ev.append(src[k]["source"] + (f" [{'; '.join(src[k]['flags'])}]" if src[k].get("flags") else ""))
        if any(len(h) > 1 and E.contains(kt, h) or len(kt) > 1 and E.contains(h, kt) for h in hm):
            ev.append("contains or is part of a tagged phrase")
        if now.astro.has_serp(k):
            shared = len({str(x.get("appStoreId")) for x in now.astro.serp(k)} & comp)
            if shared >= 3:
                ev.append(f"{shared} of its top 10 also rank for our phrases")
        if ev and not (src.get(k, {}).get("flags") and len(ev) == 1):
            out.append(dict(phrase=k, popularity=v[0], evidence=ev))
    out.sort(key=lambda r: (-len(r["evidence"]), -r["popularity"]))
    return out[:n]


# ----------------------------------------------------------------------------- drift
def pop_moves(then, now, noise):
    rel = now.m["relevance"]
    bar = now.m.get("min_popularity", E.MODEL["min_popularity"])
    rows, crossed = [], []
    for p, r in rel.items():
        if E.REL.get(r, 0) == 0:
            continue
        a = then.pops.get(E.fold(p), [5, 0])[0]
        b = now.pops.get(E.fold(p), [5, 0])[0]
        if (a > bar) != (b > bar):
            crossed.append(dict(phrase=p, rel=r, then=a, now=b))
        elif a > bar and abs(b - a) >= noise:
            rows.append(dict(phrase=p, rel=r, then=a, now=b, delta=b - a,
                             searches_x=round(E.traffic(b) / E.traffic(a), 2) if E.traffic(a) else None))
    rows.sort(key=lambda x: -abs(x["delta"]) * E.REL[x["rel"]])
    return rows, crossed


def serp_moves(then, now, phrases, ratings):
    out = []
    for p in phrases:
        try:
            a, b = then.astro.serp(p), now.astro.serp(p)
        except E.CacheMiss:
            continue
        ia = {x.get("appStoreId"): x for x in a}
        ib = {x.get("appStoreId"): x for x in b}
        new = [dict(name=x.get("name"), ratings=(x.get("ratingCount") or 0)) for k, x in ib.items() if k not in ia]
        gone = [dict(name=x.get("name"), ratings=(x.get("ratingCount") or 0)) for k, x in ia.items() if k not in ib]
        jumps = []
        for k in set(ia) & set(ib):
            ra, rb = (ia[k].get("ratingCount") or 0), (ib[k].get("ratingCount") or 0)
            if (ra < ratings) != (rb < ratings):  # crossed the count we expect to hold: our rank moves
                jumps.append(dict(name=ib[k].get("name"), then=ra, now=rb))
        rank_a, rank_b = E.reach(a, ratings)[1], E.reach(b, ratings)[1]
        if new or gone or jumps or rank_a != rank_b:
            out.append(dict(phrase=p, entered=new, left=gone, crossed_our_ratings=jumps, our_rank_then=rank_a, our_rank_now=rank_b))
    return out


def pops_unchanged(then, now):
    """Popularity equal on every shared phrase (overrides excluded) = Astro's popularity wasn't refreshed.

    Top 10s are always refetched by --fresh, so they differ even when popularity is stale; the two are
    checked separately. Returns (stale, phrases changed, phrases compared)."""
    shared = (set(then.pops) & set(now.pops)) - set(now.overridden)
    changed = sum(then.pops[p][0] != now.pops[p][0] for p in shared)
    return bool(shared) and changed == 0, changed, len(shared)


def serps_unchanged(then, now):
    for p in now.targets():
        if not then.astro.has_serp(p) or then.astro.serp(p) != now.astro.serp(p):
            return False
    return True


# ----------------------------------------------------------------------------- scoring
def as_sets(rows):
    return [dict(label=r["label"], title=r["title"], subtitle=r["subtitle"], keywords=r["keywords"]) for r in rows]


def engine_scores(mk, sets):
    """Robust (A) for the same sets on one snapshot, as the scorecard computes it."""
    given = []
    for s in copy.deepcopy(sets):
        total, f = mk.score(s["title"], s["subtitle"], s["keywords"])
        s.update(total=total, fields=f, lint=E.lint(mk.m, s["title"], s["subtitle"], s["keywords"]),
                 advice=E.advice(mk, s["title"], s["subtitle"], s["keywords"]))
        given.append(s)
    out = E.scored_sets(mk, given)
    return {s["label"]: s for s in out}


def pair_scores(pair, sets, rule):
    rows = pair.rank([(s["label"], s["title"], s["subtitle"], s["keywords"]) for s in sets], rule)
    return {r["label"]: r for r in rows}


def set_totals(mk, pair, rule, sets):
    """Each set's taps a day under every scenario its gain averages over, in one fixed order. Alone: the engine's
    12 (every rating horizon x every field weighting in E.ALT_WEIGHTS). Cross-listed, by the listing's rule:
    A = this listing alone, B = with the other listing searched too, AB = both sets of scenarios (24)."""
    out = {}
    for x in sets:
        tsk = (x["title"], x["subtitle"], x["keywords"])
        if pair is None:
            out[x["label"]] = E.scenario_totals(mk, *tsk)
        else:
            sides = {"A": (False,), "B": (True,), "AB": (False, True)}[rule]
            out[x["label"]] = [pair.total(tsk, r, fw, b) for b in sides for fw in E.ALT_WEIGHTS for r in pair.H.values()]
    return out


def gains_of(totals):
    """Gain vs the live set in percent (geometric mean over the scenarios); None = not comparable (live earns 0)."""
    return {lab: (0.0 if lab == "live" else E.gain_pct(v, totals["live"])) for lab, v in totals.items()}


def decide(sets, eng, gain, held):
    """The best eligible alternative and the verdict by the 10% rule: a change only if a set brings at least 10%
    more taps a day than the live listing (more for a runner-up the owner already passed over); ties stay live."""
    clean = [x for x in sets if x["label"] != "live" and not eng[x["label"]]["lint"]]
    comp = [x for x in clean if gain[x["label"]] is not None]
    need = {x["label"]: needed(held.get(x["label"])) for x in clean}
    winners = [x for x in comp if gain[x["label"]] >= need[x["label"]]]
    key = lambda x: (gain[x["label"]], eng[x["label"]]["total"])
    best = max(winners, key=key) if winners else max(comp, key=key, default=None)
    held_back = [dict(label=x["label"], title=x["title"], subtitle=x["subtitle"], gain=gain[x["label"]],
                      at_decision=held[x["label"]], needed=need[x["label"]])
                 for x in comp if need[x["label"]] > RULE_GAIN_PCT and gain[x["label"]] >= RULE_GAIN_PCT and x not in winners]
    return dict(gain=gain, need=need, best=best, margin=gain[best["label"]] if best else 0.0,
                verdict="CHANGE" if winners else "KEEP", held_back=held_back,
                not_comparable=[x["label"] for x in clean if gain[x["label"]] is None])


def kw_diff(live_kw, kw):
    """Words added to and removed from the live keyword field, in their order."""
    a = [w.strip() for w in live_kw.split(",") if w.strip()]
    b = [w.strip() for w in kw.split(",") if w.strip()]
    la, lb = {w.lower() for w in a}, {w.lower() for w in b}
    added, removed = [w for w in b if w.lower() not in la], [w for w in a if w.lower() not in lb]
    if not added and not removed:
        return "same words, another order"
    return ", ".join("+" + w for w in added) + ("; " if added and removed else "") + ", ".join("−" + w for w in removed)


def kw_words(kw):
    """The keyword field as its set of words: the order of the words changes nothing in the store."""
    return frozenset(w.strip().lower() for w in kw.split(",") if w.strip())


def same_text(x, live):
    """Only the hidden keyword field differs from the live listing: nothing visible for a native speaker to read."""
    return x["label"] != "live" and (x["title"], x["subtitle"]) == (live["title"], live["subtitle"])


def spearman(xs, ys):
    """Rank correlation (ties get average ranks)."""
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r
    rx, ry = ranks(xs), ranks(ys)
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx, vy = sum((a - mx) ** 2 for a in rx) ** 0.5, sum((b - my) ** 2 for b in ry) ** 0.5
    return round(cov / (vx * vy), 2) if vx and vy else None


def scale_check(then, now):
    """How popularity changed by its old value. Catch-up pattern (seen in one budgeting app's US data): high values stable,
    big jumps almost all from at or near the floor, difficulty unchanged: Astro had not finished
    measuring those phrases at snapshot time, so the 'drift' is partly a re-estimate."""
    shared = sorted((set(then.pops) & set(now.pops)) - set(now.overridden))
    if not shared:
        return None
    old = lambda k: then.pops[k][0]
    ch = lambda k: now.pops[k][0] - then.pops[k][0]
    bands = []
    for name, lo, hi in (("at or near the floor (9 or lower)", 0, 9), ("10 to 30", 10, 30), ("31 or higher", 31, 1000)):
        ks = [k for k in shared if lo <= old(k) <= hi]
        if ks:
            bands.append(dict(band=name, n=len(ks), within5=sum(abs(ch(k)) <= 5 for k in ks), up20=sum(ch(k) >= 20 for k in ks),
                              median=statistics.median([ch(k) for k in ks])))
    big = [k for k in shared if ch(k) >= 20]
    big_floor = [k for k in big if old(k) <= 9]
    high = [k for k in shared if old(k) >= 31]
    high_stable = sum(abs(ch(k)) <= 5 for k in high) / len(high) if high else 1.0
    floor = [k for k in shared if old(k) <= 9]
    # Catch-up needs a pattern, not a handful: 5+ big floor jumps that are 10%+ of the floor band and 80%+ of all
    # big jumps, with high values stable. Difficulty is per-phrase evidence: in that data, floor phrases with
    # difficulty 40+ jumped 52% of the time, against 18% below 40.
    catchup = (len(big_floor) >= 5 and len(big_floor) >= 0.1 * len(floor) and len(big_floor) >= 0.8 * len(big)
               and high_stable >= 0.7)
    rate = lambda ks: (sum(ch(k) > 5 for k in ks), len(ks))
    by_diff = dict(hi=rate([k for k in floor if then.pops[k][1] >= 40]), lo=rate([k for k in floor if then.pops[k][1] < 40]))
    jumped = sorted(k for k in shared if old(k) <= 9 and ch(k) > 5)
    return dict(bands=bands, rho=spearman([old(k) for k in shared], [now.pops[k][0] for k in shared]),
                big=len(big), big_floor=len(big_floor), high_stable=round(high_stable, 2),
                diff_changed=sum(then.pops[k][1] != now.pops[k][1] for k in shared), shared=len(shared),
                catchup=catchup, jumped=jumped if catchup else [], by_diff=by_diff, floor_n=len(floor), examples=sorted(big_floor, key=lambda k: -ch(k))[:6],
                example_vals={k: [old(k), now.pops[k][0]] for k in sorted(big_floor, key=lambda k: -ch(k))[:6]})


# ----------------------------------------------------------------------------- the report's tables
FEW_SEARCHES = 20  # a left-out keyword below this popularity is "few searches"


def taps_with_open(share, mk, pair, r, ph, both=True):
    """A set's taps a day at the primary horizon with open keywords (E.is_open, ◇) at `share` of their estimate:
    1.0 = the full estimate, 0 = without them. `pair` given: scored in the pair's view, with the other listing
    searched too (`both`) or this listing alone on the storefront's tags and horizons (rule A)."""
    tsk = (r["title"], r["subtitle"], r["keywords"])
    with E.open_value_as(share):
        if pair:
            d = {h: pair.total(tsk, rr, E.MODEL["field_weight"], both) for h, rr in pair.H.items()}
        else:
            d = {h: mk.score(*tsk, ratings=rr)[0] for h, rr in E.horizons(mk).items()}
    return round(d[ph] if ph in d else next(iter(d.values())))


def keyword_tables(mk, then, t, s, k, real=None, late=(), pair=None, rule="A"):
    """What the owner reads for one set on one market: the keywords it covers, the contenders for the
    title and for the subtitle, and the best keywords it leaves out. Every row carries its estimated taps a day
    at the primary horizon (`taps`, 1 decimal) and `score` = E.fixed_score(taps): one fixed scale, so a keyword's
    score never moves because another keyword's popularity did.

    Contenders are scored alone: a keyword as if it sat in the title, and what it would add in the
    subtitle next to this title. The combination table decides; these explain it. `late` = keywords that
    jumped from near zero in a catch-up pattern (probably measured late): flagged, never hidden.

    With `pair` (the storefront also searches another listing of the app) the values follow the pair's
    rule, like the combinations do: under B a keyword is worth only what this listing adds to the other
    one (nothing, if the other already holds it in an equal or better field), under AB the mean of that
    and its value alone. Keywords, tags, popularity and ranks are then the storefront's.
    """
    W = E.MODEL["field_weight"]
    if pair:
        m, r0, phrases, pops, fit = pair.dm, pair.r0, pair.tg, pair.P.pops, pair.rel
        value = lambda p: pair.pv(p, r0)
        rank_of = lambda p: E.reach(pair.P.astro.serp(p), r0)[1]
        serp_of = lambda p: pair.P.astro.serp(p)
        other = lambda p: W[x] if (x := E.where(*pair.fixed, p, pair.fm)) else 0.0
        alone_share = {"A": 1.0, "AB": 0.5, "B": 0.0}[rule]
    else:
        m, r0, phrases, pops, fit = mk.m, mk.m["horizon_ratings"], mk.targets(), mk.pops, mk.m["relevance"]
        value = lambda p: mk.phrase_value(p, r0)[0]
        rank_of = lambda p: mk.phrase_value(p, r0)[3]
        serp_of = lambda p: mk.astro.serp(p)
        other, alone_share = (lambda p: 0.0), 1.0
    # What a field weight is worth for a keyword: alone, and beyond what the other listing already gives it.
    worth = lambda w, base: alone_share * w + (1 - alone_share) * (max(w, base) - base)
    room = m["limits"]["title"] - len(f" - {m['brand']}")
    real = {r["phrase"]: r["real"] for r in real or []}
    covered, title_c, sub_c, missed = [], [], [], []
    def row(b, taps, **kw):
        taps = round(taps, 2)
        return dict(b, value=taps, taps=round(taps, 1), score=E.fixed_score(round(taps, 1)), **kw)
    for p in phrases:
        v, base = value(p), other(p)
        pop, diff = pops.get(E.fold(p), [5, 0])[:2]
        b = dict(phrase=p, pop=pop, pop_then=then.pops.get(E.fold(p), [None])[0] if then else None, diff=diff,
                 fit=fit[p], rank=rank_of(p), late=E.fold(p) in late)
        b["open"] = E.is_open(serp_of(p))
        if p in real:
            b["real_rank"] = real[p] or 1000  # tracked but unranked
        here = E.where(t, s, k, p, m)
        if here:
            covered.append(row(b, v * worth(W[here], base), where=here))
        else:
            missed.append(row(b, v * worth(W["title"], base),
                              why="other" if base and not worth(W["title"], base) else "fit" if b["fit"] == "L"
                              else "few" if pop < FEW_SEARCHES else "room"))
        if len(p) <= room:
            title_c.append(row(b, v * worth(W["title"], base), chosen=here == "title"))
        alone = E.where(t, "", "", p, m)  # what the title alone already gives this keyword
        if alone != "title" and len(p) <= m["limits"]["subtitle"]:
            had = worth(W[alone], base) if alone else 0.0
            sub_c.append(row(b, v * (worth(W["subtitle"], base) - had), chosen=here == "subtitle"))
    top = lambda rows, n: sorted(rows, key=lambda r: -r["value"])[:n]
    return dict(covered=top(covered, 14), covered_n=len(covered), title_c=top(title_c, 8), sub_c=top(sub_c, 8),
                missed=top(missed, 5), targets=len(phrases))


def more(g):
    """A gain in plain words: '4.2% more' / '3.0% fewer'."""
    return f"{g:.1f}% more" if g >= 0 else f"{-g:.1f}% fewer"


def plain_verdict(verdict_measured, sens, best, margin, live_taps, best_taps, scale, drift, data_then,
                  decided_on_this_data=None, note=None, live=None, not_comparable=0):
    """(state, headline, next step) in plain words. States: keep, change (a set a native speaker has read
    wins by the rule under every reading), check (the winner is an optimizer set nobody has read),
    remeasure (the readings disagree: the lead rests on keywords Astro was probably still measuring).
    A listing rechecked on the very data it was decided on is a keep: the owner chose with these numbers.
    `margin` is the best alternative's gain vs the live listing in percent; `best` its row (with `needs`)."""
    if decided_on_this_data:
        return ("keep", f"Keep the current listing. It was decided on {decided_on_this_data} with this same data, so "
                "there is nothing new to weigh" + ("; an option with more taps a day needs new data to reopen the choice."
                                                   if margin > 0 else "."),
                "Refresh the data in Astro (serp --fresh) for a real recheck.")
    if sens:
        if verdict_measured == "KEEP" and sens["verdict"] == "KEEP":
            state = "keep"
        elif sens.get("both_pick"):
            state = "change" if best["vetted"] else "check"
        else:
            state = "remeasure"
    else:
        state = "keep" if verdict_measured == "KEEP" else ("change" if best["vetted"] else "check")
    name = f"{best['title']} / {best['subtitle']}" if best else ""
    scores = (f"{live_taps:.0f} to {best_taps:.0f}; score {E.fixed_score(live_taps)} to "
              f"{E.fixed_score(best_taps)}") if best else ""
    if state == "keep":
        need = best.get("needs", RULE_GAIN_PCT) if best else RULE_GAIN_PCT
        if not best:
            head = "Keep the current listing. " + (
                "No other option could be compared with it: it earns no estimated taps from search, so a gain can't "
                "be measured." if not_comparable else "No other option was compared.")
        elif margin > 0:
            head = (f"Keep the current listing. The best other option would bring {more(margin)} taps a day; a change "
                    f"needs {need:g}% or more" + (f" (the owner already passed it over when it brought "
                                                  f"{best['at_decision']:g}% more)" if need > RULE_GAIN_PCT and
                                                  best.get("at_decision") is not None else "") + ".")
        elif margin < 0:
            head = f"Keep the current listing. The best other option would bring {more(margin)} taps a day."
        else:
            head = "Keep the current listing. The best other option would bring the same taps a day."
        nxt = ""
    elif state == "change":
        if live and same_text(best, live):
            head = (f"Change suggested: keep the title and subtitle and update the keyword field "
                    f"({kw_diff(live['keywords'], best['keywords'])}): {margin:.1f}% more taps a day ({scores}).")
        else:
            head = (f"Change suggested: {name} would bring {margin:.1f}% more taps a day ({scores})."
                    + (f' Native-speaker note: "{note}"' if note else ""))
        nxt = "Approve it, then record it with listings.py adopt."
    elif state == "check":
        head = (f"Possible change: {name}, made by the optimizer, would bring {margin:.1f}% more taps a day. "
                "Nobody has read it as a native speaker yet.")
        nxt = "Read it as a native speaker, then rerun the recheck with it as --set."
    else:
        n = len(scale["jumped"]) if scale else 0
        head = (f"Keep for now. {n} keywords jumped from near zero since {data_then}: Astro was probably still "
                "measuring them then, and whether a change wins depends on counting them.")
        nxt = "Let Astro refresh, run measure --repop, and recheck."
    if drift and drift.get("pops_stale"):
        head += " Astro's popularity numbers were not refreshed: these are the earlier ones."
    return state, head, nxt


def needed(gain_at_decision_pct):
    """Percent more taps a day an alternative must bring. A runner-up the owner already passed over while it
    brought 10%+ more must gain another 10 points on top of that, or every recheck would reopen a settled choice."""
    if gain_at_decision_pct is None or gain_at_decision_pct < RULE_GAIN_PCT:
        return float(RULE_GAIN_PCT)
    return round(gain_at_decision_pct + RULE_GAIN_PCT, 1)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Recheck a live App Store listing against fresh data (no Astro calls).")
    ap.add_argument("market")
    ap.add_argument("--listings", help="listings.json (default: <workspace>/listings.json)")
    ap.add_argument("--locale", help="listing to recheck (default: the market file's locale)")
    ap.add_argument("--live", help="title|subtitle|keywords, when listings.json has no entry yet")
    ap.add_argument("--compare", action="store_true",
                    help="also compare with earlier data (default: the data the listing was decided on): drift, the check "
                         "for keywords that jumped from near zero, and the verdict with them held. Without it the report "
                         "stands on today's data alone")
    ap.add_argument("--snapshot", help="earlier cache folder to compare with (implies --compare)")
    ap.add_argument("--since-last", action="store_true",
                    help="compare with the last refresh's snapshot, not decision time (implies --compare)")
    ap.add_argument("--set", action="append", default=[],
                    help="label|title|subtitle|keywords: a set you read as a native speaker (vetting a CHANGE candidate)")
    ap.add_argument("--noise", type=int, default=5,
                    help="smallest popularity move reported (default 5 points); only matters with --compare")
    ap.add_argument("--out", help="output folder (default: <workspace>/rechecks/<today>/)")
    ap.add_argument("--no-search", action="store_true", help="skip the optimizer (rescore live + vetted sets only)")
    ap.add_argument("--pair-search", action="store_true", help="also search sets for the cross-listing (slow)")
    E.add_common_args(ap)
    a = ap.parse_args()
    compare = bool(a.compare or a.snapshot or a.since_last)

    ws = os.path.abspath(a.workspace or os.path.dirname(os.path.abspath(a.market)))
    E.load_model(E.model_path(ws, a.model))
    raw = json.load(open(a.market))
    locale = a.locale or raw.get("locale", raw["lang"])
    store = raw["store"]
    L, entry = load_entry(ws, a.listings, locale)
    if a.live:
        t, s, k = a.live.split("|")
        entry = dict(entry, title=t, subtitle=s, keywords=k)
    if not entry.get("title"):
        sys.exit(f"No live listing for {locale}: add it to listings.json (see references/workspace.md) or pass --live.")
    live = dict(label="live", title=entry["title"], subtitle=entry["subtitle"], keywords=entry["keywords"])
    # After launch: real rating counts per storefront (one app, one count per store) replace the assumption.
    ldir = os.path.dirname(os.path.abspath(a.listings)) if a.listings else ws

    try:
        now = open_at(a.market, ws, a, listings_dir=ldir)
        # The snapshot is always scored at the current market's horizons (never its own moved real/ data),
        # so then and now are comparable.
        H = E.horizons(now)
        if a.snapshot:
            snap, marker, snap_how = os.path.abspath(a.snapshot), now.astro.marker() or {}, "--snapshot"
        else:
            snap, marker, snap_how = recorded_snapshot(ws, now, entry, a.since_last)
        if not compare:  # one report per date, standing alone: only "is this the decision's own data?" is kept
            snap = None
        then = open_at(a.market, ws, a, cache_dir=snap, H=H) if snap else None
        r0 = now.m["horizon_ratings"]

        # Candidate sets: live, vetted alternatives from listings.json, optimizer (current data).
        # Every set is keyed by its label from here on, so labels must be unique: a recorded alternative may
        # carry an optimizer-style label ("opt1") that this run's optimizer would otherwise reuse.
        used = {"live"}

        def label(want):
            lab, n = want, 2
            while lab in used:
                lab, n = f"{want}-{n}", n + 1
            used.add(lab)
            return lab
        alts = entry.get("alternatives", [])
        sets = [live] + [dict(label=label(x.get("label") or f"v{i}"), title=x["title"], subtitle=x["subtitle"], keywords=x["keywords"])
                         for i, x in enumerate(alts, 1)]
        for lb, t, st, k in map(E.parse_set, a.set):
            if lb in used:
                sys.exit(f"--set label {lb!r} is already used by the live set or a recorded alternative: pick another label.")
            sets.append(dict(label=label(lb), title=t, subtitle=st, keywords=k))
        vetted = {x["label"] for x in sets}
        # A recorded lead belongs to the visible text the owner turned down, so it is matched by title +
        # subtitle: an optimizer set with the same visible text and another keyword field inherits it.
        # With the live title and subtitle, only the keyword field tells sets apart: those match on its words too
        # (as a set: the same words in another order are the same option).
        text = lambda x: (x["title"], x["subtitle"]) + ((kw_words(x["keywords"]),) if same_text(dict(x, label=""), live) else ())
        held_text = {text(x): x["gain_at_decision_pct"] for x in alts if x.get("gain_at_decision_pct") is not None}
        # margin_at_decision was recorded in relative points (the old rule): it can't be turned into a gain, so it is
        # ignored (plain 10% bar) and listed in the details for re-recording with listings.py adopt.
        old_scale = [sets[i]["label"] for i, x in enumerate(alts, 1)
                     if x.get("gain_at_decision_pct") is None and x.get("margin_at_decision") is not None]
        if not a.no_search:
            found, _, _ = E.optimize(now)
            have = {(x["title"], x["subtitle"], x["keywords"]) for x in sets}
            for i, x in enumerate(found[:12], 1):
                if (x["title"], x["subtitle"], x["keywords"]) not in have:  # the optimizer often rediscovers live/vetted sets
                    sets.append(dict(label=label(f"opt{i}"), title=x["title"], subtitle=x["subtitle"], keywords=x["keywords"]))

        # Cross-listing (optional): the storefront also searches another listing of the app.
        cross, pair_now, pair_then, rule, pair_build = entry.get("cross"), None, None, "A", None
        if cross:
            rule = cross.get("rule")
            if rule not in ("A", "B", "AB"):
                sys.exit(f"listings.json → {locale} → cross needs \"rule\": \"AB\" or \"B\" (or \"A\"); see references/method.md §5.")
            other = (L or {}).get("listings", {}).get(cross["with"], {})
            other_mf = os.path.join(ws, cross["market_file"])
            if not other.get("title") or not os.path.exists(other_mf):
                print(f"cross-listing with {cross['with']} skipped: listing or {other_mf} missing", file=sys.stderr)
                cross, rule = None, "A"
            else:
                fixed = (other["title"], other["subtitle"], other["keywords"])
                tags = cross.get("tags", {})

                # The pair is scored at the storefront's horizons, from current data: this market's when it is the
                # storefront's own listing, else the other market's (e.g. en-CA's for fr-CA in Canada).
                H_pair = H if cross.get("role", "primary") == "primary" else E.horizons(open_at(other_mf, ws, a))

                def build(cache_dir, hold=None):
                    if cross.get("role", "primary") == "primary":
                        P = open_at(a.market, ws, a, cache_dir=cache_dir, H=H_pair)
                    else:
                        P = open_at(other_mf, ws, a, cache_dir=cache_dir, H=H_pair)
                    if hold:  # sensitivity: re-estimated phrases held at their snapshot values
                        P.pops = dict(P.pops, **{k: v for k, v in hold.items() if k in P.pops})
                    if cross.get("role", "primary") == "primary":
                        return C.Pair(P, C.market_dict(other_mf), fixed, "primary", tags)
                    return C.Pair(P, C.market_dict(a.market), fixed, "secondary", tags)
                pair_build = build
                pair_now = build(None)
                pair_then = build(snap) if snap else None
                if a.pair_search:
                    sets += [dict(label=label(f"x{i}"), title=t, subtitle=s, keywords=k)
                             for i, (_, t, s, k) in enumerate(pair_now.search(rule=rule), 1)]

        # A set with a native-speaker note in results/<locale>.md has been read, whoever proposed it.
        notes = T.notes_for(ws, locale, raw["brand"])
        vetted |= {x["label"] for x in sets if (x["title"], x["subtitle"]) in notes}
        # Same title and subtitle as the live listing: only the hidden keyword field differs, nothing to read.
        vetted |= {x["label"] for x in sets if same_text(x, live)}

        # The cache can carry the decision's refresh id or date and still hold other numbers (measure --repop, a
        # retag, new phrases): an entry adopted with a fingerprint is on its decision's data only if that matches too.
        fingerprint = data_fingerprint(now, pair_now)
        if (snap_how or "").startswith(SAME_DATA) and entry.get("data_fingerprint") not in (None, fingerprint):
            snap_how = DATA_CHANGED

        eng_now = engine_scores(now, sets)
        pr_now = pair_scores(pair_now, sets, rule) if pair_now else None
        eng_then = engine_scores(then, sets) if then else None
        pr_then = pair_scores(pair_then, sets, rule) if pair_then else None
        tot_now = set_totals(now, pair_now, rule, sets)

        held = {x["label"]: held_text.get(text(x)) for x in sets}
        D = decide(sets, eng_now, gains_of(tot_now), held)
        gain, need, best, margin, verdict, held_back = D["gain"], D["need"], D["best"], D["margin"], D["verdict"], D["held_back"]

        # Scale check: was the change in popularity a real shift, or Astro catching up on phrases it had
        # not finished measuring at snapshot time? If it looks like catch-up, rescore with those phrases
        # held at their snapshot values and show both verdicts.
        scale = scale_check(then, now) if then else None
        sens, gain_held = None, None
        if scale and scale["jumped"]:
            hold = {k: then.pops[k] for k in scale["jumped"]}
            adj = open_at(a.market, ws, a, H=H)
            adj.pops = dict(adj.pops, **hold)
            eng_adj = engine_scores(adj, sets)
            pair_adj = pair_build(None, hold) if pair_build else None
            pr_adj = pair_scores(pair_adj, sets, rule) if pair_adj else None
            D2 = decide(sets, eng_adj, gains_of(set_totals(adj, pair_adj, rule, sets)), held)
            gain_held = D2["gain"]

            def tap(eng, pr, lab):
                d = pr[lab]["horizon_taps_B"] if pr and rule != "A" else (pr[lab]["horizon_taps_A"] if pr else eng[lab]["horizon_taps"])
                return d.get(E.primary_horizon(now), next(iter(d.values())))
            # The safe pick: an eligible set that reaches its bar under both readings, largest worst-case gain.
            both = []
            for lab in D["need"]:
                g1, g2 = gain[lab], gain_held[lab]
                if g1 is not None and g2 is not None and min(g1, g2) >= D["need"][lab]:
                    both.append((min(g1, g2), lab, g1, g2))
            both.sort(reverse=True)
            ph0 = E.primary_horizon(now)
            sens = dict(held=len(hold), verdict=D2["verdict"],
                        both_pick=dict(zip(("label", "measured", "held"), both[0][1:])) if both else None, best=D2["best"]["label"] if D2["best"] else None,
                        margin=D2["margin"], catchup=scale["catchup"],
                        live_taps=tap(eng_adj, pr_adj, "live"), best_taps=tap(eng_adj, pr_adj, D2["best"]["label"]) if D2["best"] else None,
                        live_taps_raw=tap(eng_now, pr_now, "live"),
                        best_taps_raw=tap(eng_now, pr_now, best["label"]) if best else None)

        # One safe verdict for the headline: a change only if a set clears the rule under both readings.
        verdict_measured = verdict
        if sens:
            if verdict == "KEEP" and sens["verdict"] == "KEEP":
                verdict = "KEEP"
            elif sens.get("both_pick"):
                verdict = "CHANGE"
                best = next(x for x in sets if x["label"] == sens["both_pick"]["label"])
                margin = gain[best["label"]]
            else:
                verdict = "KEEP"

        drift = None
        if then:
            moves, crossed = pop_moves(then, now, a.noise)
            _, _, rows = now.score(live["title"], live["subtitle"], live["keywords"], detail=True)
            focus = list(dict.fromkeys([r["phrase"] for r in rows][:15] +
                                       sorted(now.targets(), key=lambda p: -now.phrase_value(p, r0)[0])[:15]))
            stale, changed, compared = pops_unchanged(then, now)
            missing_then = sorted(then.not_in_snapshot | set(getattr(pair_then, "not_in_snapshot", []) or []))
            drift = dict(snapshot=os.path.relpath(snap, ws), snapshot_missing=then.astro.missing,
                         not_in_snapshot=missing_then, pops_stale=stale, pops_changed=changed, pops_compared=compared,
                         serps_identical=serps_unchanged(then, now), pop_moves=moves, crossed_floor=crossed,
                         serp_moves=serp_moves(then, now, focus, r0))
    except E.CacheMiss as e:
        sys.exit(str(e) + "\nRefresh first with Astro open: aso_engine.py serp <market> --fresh --app-id <id>")
    except E.NoTargets as e:
        sys.exit(str(e))

    try:
        context = dict(launched=E.is_launched(now), horizons_source=now.m.get("horizons_source"),
                       real_ranks=real_ranks(now, live, r0), ratings=rating_trend(now),
                       leaders=leaders_view(now, then, live, r0), ideas=phrase_ideas(now))
    except E.CacheMiss as e:
        sys.exit(str(e))
    ph = E.primary_horizon(now)
    both = bool(pr_now) and rule != "A"

    def taps_of(r, key="now"):  # a pair is scored at the storefront's horizons, whose names may differ from this market's
        d = r[f"taps_B_{key}"] if both else r[f"taps_{key}"]
        return None if d is None else d[ph] if ph in d else next(iter(d.values()))
    res = dict(store=store, locale=locale, date=datetime.date.today().isoformat(), context=context,
               data_now=now.astro.data_date(), data_then=(os.path.basename(os.path.dirname(snap)) if snap else None),
               horizons=pair_now.H if pair_now else E.horizons(now), primary_ratings=pair_now.r0 if pair_now else r0,
               cross=dict(cross, fixed_alone=round(pair_now.total(None, pair_now.r0, E.MODEL["field_weight"], True), 1)) if pair_now else None, rule=rule, noise=a.noise, verdict=verdict, verdict_safe=verdict, verdict_measured=verdict_measured,
               verdict_held=sens["verdict"] if sens else None, margin=round(margin, 1) if margin is not None else 0.0,
               rule_gain_pct=RULE_GAIN_PCT, scenarios=len(tot_now["live"]),
               best=best["label"] if best else None, live=live, at_decision=entry.get("scores_at_decision"),
               held_back=held_back, not_comparable=D["not_comparable"], old_scale_alternatives=old_scale,
               overridden=now.overridden, refresh=marker, snapshot_how=snap_how, data_fingerprint=fingerprint,
               scale=scale, sensitivity=sens,
               history_unrecorded=(compare and not snap and os.path.isdir(os.path.join(ws, "history"))), drift=drift,
               compare=compare, sets=[])
    for x in sets:
        lab = x["label"]
        en, et = eng_now[lab], (eng_then or {}).get(lab)
        row = dict(x, vetted=lab in vetted, lint=en["lint"], advice=en["advice"], gain_pct=gain[lab],
                   needs=need.get(lab, float(RULE_GAIN_PCT)),
                   robust_now=en["scores"]["robust"], taps_now=en["horizon_taps"],
                   robust_then=et["scores"]["robust"] if et else None, taps_then=et["horizon_taps"] if et else None,
                   scenario_taps=[round(v, 3) for v in tot_now[lab]])
        if gain_held is not None:
            row["gain_held_pct"] = gain_held[lab]
        if held.get(lab) is not None:
            row["at_decision"] = held[lab]
        if pr_now:
            # Cross-listed: the storefront's horizons and the pair's tags define every number shown.
            pn, pt = pr_now[lab], (pr_then or {}).get(lab)
            row.update(A_now=round(pn["A"], 1), B_now=round(pn["B"], 1), taps_now=pn["horizon_taps_A"],
                       taps_B_now=pn["horizon_taps_B"], added_now=pn["added"],
                       robust_now=round(pn["A"]), robust_then=round(pt["A"]) if pt else None, B_then=round(pt["B"], 1) if pt else None,
                       taps_then=pt["horizon_taps_A"] if pt else None, taps_B_then=pt["horizon_taps_B"] if pt else None)
        row["score_now"] = E.fixed_score(taps_of(row))  # the unrounded taps, as the scorecard scores them
        then_taps = taps_of(row, "then") if row.get("taps_then") is not None else None
        row["score_then"] = E.fixed_score(then_taps) if then_taps is not None else None
        res["sets"].append(row)
    # The live set first, then eligible options by gain, then the not comparable, then sets that break a store rule.
    order = lambda r: (r["label"] != "live", bool(r["lint"]) and r["label"] != "live", r["gain_pct"] is None, -(r["gain_pct"] or 0))
    res["sets"].sort(key=order)

    # The owner's report: plain verdict, the keyword tables for the live set, and the combinations.
    live_row = next(r for r in res["sets"] if r["label"] == "live")
    best_row = next((r for r in res["sets"] if r["label"] == res["best"]), None)
    same_data = bool(entry.get("decided")) and (snap_how or "").startswith(SAME_DATA)
    if same_data:  # the owner chose with these numbers: every verdict field says keep, the measured one stays as computed
        res.update(verdict="KEEP", verdict_safe="KEEP", same_data=entry["decided"])
    res["state"], res["headline"], res["next_step"] = plain_verdict(
        verdict_measured, sens, best_row, res["margin"], taps_of(live_row), taps_of(best_row) if best_row else 0,
        scale, drift, res["data_then"], entry.get("decided") if same_data else None,
        None if not best_row or same_text(best_row, live) else notes.get((best_row["title"], best_row["subtitle"])),
        live=live, not_comparable=len(D["not_comparable"]))
    # Up to 10 combinations: the listing in use, every set someone has read, the suggested one, then the best
    # optimizer sets, at most 2 per title so one strong title can't fill the table with near-copies.
    by_gain = lambda r: (r["gain_pct"] is None, -(r["gain_pct"] or 0))
    ok = sorted([r for r in res["sets"] if not r["lint"] or r["label"] == "live"], key=by_gain)
    keep, per_title = [r for r in ok if r["vetted"] or r["label"] in ("live", res["best"])], {}
    for r in ok:
        if len(keep) >= 10:
            break
        if r not in keep and per_title.get(r["title"], 0) < 2:
            keep.append(r)
            per_title[r["title"]] = per_title.get(r["title"], 0) + 1
    # Open keywords (◇) count at E.open_value() of their estimate. Beside it: the same taps at the full estimate,
    # and (for the headline's warning) without them.
    # A paired listing is read in the pair's view whatever its rule: under rule A alone, on the storefront's tags.
    open_pair = pair_now if pr_now else None
    sure = lambda r: taps_with_open(0.0, now, open_pair, r, ph, both)
    full = lambda r: taps_with_open(1.0, now, open_pair, r, ph, both)
    combos = []
    for r in sorted(keep[:12], key=by_gain):
        if same_text(r, live):
            note = f"Same title and subtitle. Keyword field: {kw_diff(live['keywords'], r['keywords'])}"
        else:
            note = notes.get((r["title"], r["subtitle"]), "").replace("**", "").replace("|", "/").strip()
            note = note or ("" if r["vetted"] else "Made by the optimizer; not read by a native speaker yet")
        if r["gain_pct"] is None:
            note = (note + ". " if note else "") + "Not comparable: the listing in use earns no taps from search"
        taps = round(taps_of(r))
        combos.append(dict(label=r["label"], title=r["title"], subtitle=r["subtitle"], keywords=r["keywords"],
                           score=r["score_now"], taps=taps, gain=r["gain_pct"], live=r["label"] == "live",
                           suggested=res["state"] in ("change", "check") and r["label"] == res["best"], note=note,
                           gain_held=r.get("gain_held_pct") if gain_held is not None else None, taps_sure=sure(r),
                           taps_full=full(r)))
    if not any(c["live"] for c in combos):
        taps = round(taps_of(live_row))
        combos.insert(0, dict(label="live", title=live["title"], subtitle=live["subtitle"], keywords=live["keywords"],
                              score=live_row["score_now"], taps=taps, gain=0.0, live=True, suggested=False, note="",
                              gain_held=0.0 if gain_held is not None else None, taps_sure=sure(live_row),
                              taps_full=full(live_row)))
    late = set(scale["jumped"]) if scale else set()
    kt_pair = dict(pair=pair_now, rule=rule) if pr_now else {}
    sug_c = next((c for c in combos if c["suggested"]), None)
    live_c = next(c for c in combos if c["live"])
    if sug_c and sug_c["taps"] > live_c["taps"]:
        share = 1 - max(0, sug_c["taps_sure"] - live_c["taps_sure"]) / (sug_c["taps"] - live_c["taps"])
        if share >= 0.5:
            res["headline"] += (f" {share:.0%} of its gain comes from keywords whose top 10 holds almost no rated apps "
                                "(◇): their demand is unproven.")
    rep = keyword_tables(now, then, live["title"], live["subtitle"], live["keywords"], context["real_ranks"], late, **kt_pair)
    rep.update(combos=combos, open_value=E.open_value(), taps=round(taps_of(live_row)), score=live_row["score_now"], both_listings=both, late_n=len(late),
               cross_with=cross["with"] if both else None, cross_rule=rule if both else None)
    if best_row and res["state"] in ("change", "check"):
        sug = keyword_tables(now, then, best_row["title"], best_row["subtitle"], best_row["keywords"], late=late, **kt_pair)
        rep["suggested"] = dict(title=best_row["title"], subtitle=best_row["subtitle"], keywords=best_row["keywords"],
                                taps=round(taps_of(best_row)), score=best_row["score_now"],
                                gain=best_row["gain_pct"], covered=sug["covered"])
    res.update(app=(L or {}).get("app") or now.m["brand"], brand=now.m["brand"], limits=now.m["limits"], primary_horizon=ph,
               market_file=os.path.relpath(os.path.abspath(a.market), ws), report=rep)

    out = a.out or os.path.join(ws, "rechecks", res["date"])
    os.makedirs(out, exist_ok=True)
    base = os.path.join(out, f"recheck_{store}_{locale}")
    k = 2
    while os.path.exists(base + ".md") or os.path.exists(base + ".json"):  # never overwrite an earlier report
        base = os.path.join(out, f"recheck_{store}_{locale}-{k}")
        k += 1
    md = render(res, now)
    E.write_text(base + ".md", md)
    E.write_json(base + ".json", res, ensure_ascii=False, indent=1, default=str)
    print(md)
    print(f"\nwritten: {base}.md")


def eligible(r):
    if r["lint"] and r["label"] != "live":
        return "not eligible (breaks a store rule)"
    return "yes" if r["vetted"] else "no"


def render_scale(res):
    sc, sv, L = res.get("scale"), res.get("sensitivity"), []
    if not sc:
        return L
    L += ["## Scale check", "",
          f"How popularity changed, by its value at the snapshot ({sc['shared']} phrases both share; rank correlation "
          f"then vs now {sc['rho']}; difficulty changed on {sc['diff_changed']}).", "",
          "| Value then | Phrases | Within ±5 | Up 20 or more | Median change |", "|---|---|---|---|---|"]
    L += [f"| {b['band']} | {b['n']} | {b['within5']} | {b['up20']} | {b['median']:+g} |" for b in sc["bands"]]
    L += ["", f"{sc['big_floor']} of the {sc['big']} phrases that rose 20 or more started at 9 or lower."]
    if sc["diff_changed"] == 0:
        L += ["Difficulty did not change on any phrase while popularity did: a hint that Astro's refresh was partial."]
    if sc["catchup"]:
        ex = ", ".join(f"{k} {v[0]}→{v[1]}" for k, v in sc["example_vals"].items())
        hi, lo = sc["by_diff"]["hi"], sc["by_diff"]["lo"]
        L += ["", f"**This looks like catch-up, and may include real change.** High values barely moved ({sc['high_stable']:.0%} "
              f"of the 31+ band within ±5) while big rises sit almost all at the floor ({ex}). The likeliest reading: at "
              "snapshot time Astro had not finished measuring many freshly added phrases, so they read near the floor and "
              "have since been re-estimated; some of the rise may still be real demand. Part of the drift below, and "
              f"possibly the verdict, rests on those re-estimates. Per-phrase hint: floor phrases with difficulty 40+ rose "
              f"5+ in {hi[0]} of {hi[1]} cases, below 40 in {lo[0]} of {lo[1]}."]
    if sv:
        ratio = lambda a, b: f"{(a / b - 1) * 100:+.0f}%" if b else "n/a"
        if sv["best"] is None or sv["best_taps"] is None or sv["best_taps_raw"] is None:
            L += ["", f"**Sensitivity:** with those {sv['held']} phrases held at their snapshot values the live listing makes "
                  f"{sv['live_taps']:.0f} taps a day (against {sv['live_taps_raw']:.0f} as measured). No eligible alternative to "
                  "compare: every other set breaks a store rule, or none was searched (--no-search)."]
        else:
            L += ["", f"**Sensitivity:** the same options rescored with those {sv['held']} phrases held at their snapshot values give "
                  f"**{sv['verdict']}** (best alternative {sv['best']}, gain {pct(sv['margin'])}). Taps a day at the primary horizon, best option vs live: "
                  f"{sv['best_taps']:.0f} vs {sv['live_taps']:.0f} ({ratio(sv['best_taps'], sv['live_taps'])}) held, against "
                  f"{sv['best_taps_raw']:.0f} vs {sv['live_taps_raw']:.0f} ({ratio(sv['best_taps_raw'], sv['live_taps_raw'])}) as measured."]
        bp = sv.get("both_pick")
        vm = res.get("verdict_measured", res["verdict"])
        if sv["verdict"] == vm == "KEEP":
            L += ["Both readings give KEEP: that verdict is safe."]
        elif sv["verdict"] == vm == "CHANGE" and bp:
            L += [f"Both readings favour a change. The safe pick is the set that reaches the {RULE_GAIN_PCT}% bar under both: "
                  f"**{bp['label']}** ({pct(bp['measured'])} as measured, {pct(bp['held'])} held). It still needs the "
                  "native-speaker pass if it came from the optimizer."]
        elif sv["verdict"] == vm == "CHANGE":
            L += [f"Both readings favour a change, but no single set reaches the {RULE_GAIN_PCT}% bar under both. **Safe choice: KEEP the live "
                  "listing for now**, let Astro refresh, run `aso_engine.py measure <market> --repop` and recheck."]
        else:
            L += ["The verdict depends on the re-estimated phrases. **Safe choice: KEEP the live listing for now**, let Astro "
                  "refresh, run `aso_engine.py measure <market> --repop` and recheck; act only if the verdict then holds."]
    return L + [""]


def render_context(res, now):
    c, L = res["context"], []
    pre = "" if c["launched"] else " The app is tracked under a placeholder before launch, so this stays empty until then."
    L += ["## Real ranks against the model", ""]
    if c["real_ranks"]:
        L += ["Astro's tracked rank for the launched app against the rank the model assumed. Flagged rows differ "
              "enough to change the tap share 3-fold or more: the first real evidence on the reach assumption.", "",
              "| Phrase | Field | Model's rank | Real now | 7 d ago | 30 d ago | 60 d ago | Trend | Flag |",
              "|---|---|---|---|---|---|---|---|---|"]
        for r in c["real_ranks"]:
            L.append(f"| {r['phrase']} | {r['field']} | {'#' + str(r['est']) if r['est'] <= 10 else '>10'} | {rank_label(r['real'])} | "
                     f"{rank_label(r['d7']) if r['d7'] else '–'} | {rank_label(r['d30']) if r['d30'] else '–'} | "
                     f"{rank_label(r['d60']) if r['d60'] else '–'} | {r['trend'] or '–'} | {'**differs**' if r['flag'] else ''} |")
    else:
        L += [f"- No real ranks.{pre or ' Run `aso_engine.py real <market>` with Astro open after the refresh.'}"]
    L += ["", "## Ratings", "", f"- Rating horizons used: {c['horizons_source']}."]
    if c["ratings"]:
        g = c["ratings"]
        L += [f"- {g['count']:,} ratings now (average {g['rating']:.2f}); "
              + ", ".join(f"{g[k]:,} {lab}" for k, lab in (("d7", "7 days ago"), ("d30", "30 days ago"), ("d90", "90 days ago")) if g.get(k) is not None)
              + "."]
    else:
        L += [f"- No real ratings.{pre}"]
    L += ["", "## Who leads our phrases", ""]
    if c["leaders"]:
        L += ["The #1 app on the live listing's most valuable phrases (cached top 10s; growth only for apps Astro tracks).", "",
              f"| Phrase | #1 now | Ratings (cached top 10) | " + ("Then | " if res["drift"] else "")
              + f"+30 days (Astro history) | Top-10 apps with fewer ratings than our {res['primary_ratings']:,} |",
              "|---|---|---|---|" + ("---|" if res["drift"] else "") + "---|"]
        for r in c["leaders"]:
            L.append(f"| {r['phrase']} | {r['leader']} | {r['ratings']:,} | "
                     + (f"{format(r['then'], ',') if r['then'] is not None else '–'} | " if res["drift"] else "") +
                     f"{format(r['growth30'], '+,') if r['growth30'] is not None else '–'} | {r['below_us']} |")
    else:
        L += ["- The live listing matches no target phrase with a cached top 10."]
    L += ["", "## New phrase ideas", ""]
    if c["ideas"]:
        L += ["Measured above the floor and not tagged yet, ranked by evidence of relevance (at most 10). They count only "
              "after a relevance tag: tag one when its own top 10 supports it, leave the rest here as ideas.", ""]
        L += [f"- {r['phrase']} (popularity {r['popularity']}; {'; '.join(r['evidence'])})" for r in c["ideas"]]
    else:
        L += ["- None with evidence of relevance (found by discover, part of a tagged phrase, or sharing competitors in "
              "its top 10). `aso_engine.py discover` looks for more."]
    return L + [""]


FIT = {"H": "High", "M": "Medium", "L": "Low"}
WHERE = {"title": "Title", "subtitle": "Subtitle", "cross": "Keyword field"}
WHY_NOT = {"other": "The store's other listing already covers it",
           "fit": "Weak fit: people searching this want something else", "few": "Few searches",
           "room": "No room: the title and subtitle are full with stronger keywords"}


SCORE_CAP = ("Our score: the same taps on a fixed scale where every 10 points is twice the taps a day; 100 is about "
             "1,000 or more. It never depends on the other keywords, so it compares across dates and markets.")


def pct(g, live=False):
    """A gain for a table cell: +4.2% / −3.0%; the listing in use is 0%."""
    if live:
        return "0%"
    if g is None:
        return "not comparable"
    return f"+{g:.1f}%" if g >= 0 else f"−{-g:.1f}%"


def open_note(share):
    """What ◇ means, in the owner's words, by how much of its estimate an open keyword counts for."""
    return (" ◇ its top 10 holds almost no rated apps: a sign that few people download from this search, "
            + (f"so it counts at {share:.0%} of its estimate." if share < 1 else
               "a sign the search may bring fewer taps than estimated."))


def combos_caption(held, full, sug, share=0.1):
    return ("This table decides: a title and subtitle share words and space, so they are scored together. Score: fixed "
            "scale from taps a day; every 10 points is twice the taps a day, 100 is about 1,000 or more. Gain vs in use: "
            f"how many percent more (or fewer) taps a day than the listing in use, averaged over the model's assumptions; "
            f"a change needs {RULE_GAIN_PCT}% or more, and anything less stays with the listing in use. "
            "★ in use" + (", → suggested" if sug else "") + "."
            + (" Gain without the ⚠ jumps: the same with those keywords at their earlier popularity; a change counts "
               "only if it reaches the bar both ways." if held else "")
            + (" Taps a day at full estimate: a keyword whose top 10 holds almost no rated apps (◇) has unproven "
               f"demand, so it counts at {share:.0%} of its estimate; this column counts it in full. A lead that shows "
               "only there is a bet on unproven demand." if full else "") + " Taps a day are the model's estimate, for comparing options, not a forecast.")


def render(res, now):
    """The owner's report for this date's data: verdict, the listing, the keyword tables, the combinations.
    It stands alone (no comparison with earlier reports); how the data moved is in the details that follow."""
    R, lim, ph = res["report"], res["limits"], res["primary_horizon"]
    live, sug = res["live"], res["report"].get("suggested")
    rank = lambda r: (f"#{r['real_rank']}" if r["real_rank"] < 1000 else "not in top 100") if r.get("real_rank") else \
        (f"#{r['rank']}" if r["rank"] <= 10 else "below 10")
    kw = lambda r: r["phrase"] + (" ⚠" if r.get("late") else "") + (" ◇" if r.get("open") else "")
    any_open = any(r.get("open") for key in ("covered", "title_c", "sub_c", "missed") for r in R[key]) or \
        any(r.get("open") for r in (sug or {}).get("covered", []))
    # Shown when a ◇ keyword changes any combination's taps (it may be too small to appear in the keyword tables).
    full_col = R.get("open_value", 1.0) < 1 and any(c.get("taps_full") not in (None, c["taps"]) for c in R["combos"])
    cov_head = ["| Keyword | Where | Popularity | Difficulty | Fit | Our rank | Taps a day | Our score |", "|---|---|---|---|---|---|---|---|"]
    cov_row = lambda r: (f"| {kw(r)} | {WHERE[r['where']]} | {r['pop']} | {r['diff']} | {FIT[r['fit']]} | {rank(r)} | "
                         f"{r['taps']:g} | {r['score']} |")
    held = R["late_n"] and any(c.get("gain_held") is not None for c in R["combos"])
    src = res["context"]["horizons_source"] or ""
    L = [f"# {res['app']} · {res['locale']} ({res['store'].upper()}) · {res['date']}", "", f"**{res['headline']}**"]
    if res["next_step"]:
        L += ["", f"Next: {res['next_step']}"]
    L += ["", f"Data: Astro, {res['data_now'][0]}. Scores assume {res['primary_ratings']:,} ratings ({ph}; {'real' if src.startswith('real') else 'assumed'}).", "",
          "## What to put in the store", "",
          "| Field | In use |" + (" Suggested |" if sug else "") + " Characters |", "|---|---|" + ("---|" if sug else "") + "---|"]
    for name, key in (("Title", "title"), ("Subtitle", "subtitle"), ("Keyword field", "keywords")):
        cell = lambda v: f"`{v}`" if key == "keywords" else v
        L.append(f"| {name} | {cell(live[key])} |" + (f" {cell(sug[key])} |" if sug else "")
                 + f" {len(sug[key] if sug else live[key])}/{lim[key]} |")
    L += ["", f"Estimated taps a day from search: **{R['taps']}** (score {R['score']})" + (f" in use, **{sug['taps']}** (score {sug['score']}) suggested" if sug else "")
          + (" (both listings this store searches)" if R["both_listings"] else "") + ".", "",
          "## Keywords this listing covers", ""] + cov_head
    L += [cov_row(r) for r in R["covered"]]
    if R["covered_n"] > len(R["covered"]):
        L += ["", f"The {len(R['covered'])} most valuable of {R['covered_n']} covered keywords."]
    L += ["", "Popularity and Difficulty are Astro's numbers (0 to 100). Fit: how well the search matches what the app "
          "does. Our rank: where the app should land at the ratings above" + (" (real rank where Astro tracks it)" if res["context"]["launched"] else "")
          + ". Taps a day: what the keyword is worth where it sits, from searches × our rank × fit. " + SCORE_CAP
          + ((f" This store also searches the {R['cross_with']} listing: taps count "
              + ("only what this listing adds to it." if R["cross_rule"] == "B" else
                 "half this listing alone, half what it adds to the other.")) if R.get("cross_with") else "")
          + (f" ⚠ jumped from near zero since {res['data_then']}: probably measured late then, so don't rely on it "
             "until it is re-measured." if R["late_n"] else "")
          + (open_note(R.get("open_value", 1.0)) if any_open else ""), ""]
    if sug:
        L += ["## Keywords the suggested listing covers", ""] + cov_head
        L += [cov_row(r) for r in sug["covered"]] + [""]
    for head, key, col, cap in (
            ("Contenders for the title", "title_c", "Taps in title", "Each keyword scored as if it were in the title. ★ is in our title."),
            ("Contenders for the subtitle", "sub_c", "Taps it adds", "What each keyword adds in the subtitle, next to our title. ★ is in our subtitle.")):
        L += [f"## {head}", "", f"| | Keyword | Popularity | Difficulty | Fit | {col} | Score |", "|---|---|---|---|---|---|---|"]
        L += [f"| {'★' if r['chosen'] else ''} | {kw(r)} | {r['pop']} | {r['diff']} | {FIT[r['fit']]} | {r['taps']:g} | {r['score']} |"
              for r in R[key]]
        L += ["", cap + " Score: the same fixed scale as Our score.", ""]
    if R["missed"]:
        L += ["## Left out, and why", "", "| Keyword | Popularity | Difficulty | Fit | Taps in title | Score | Why not |",
              "|---|---|---|---|---|---|---|"]
        L += [f"| {kw(r)} | {r['pop']} | {r['diff']} | {FIT[r['fit']]} | {r['taps']:g} | {r['score']} | {WHY_NOT[r['why']]} |"
              for r in R["missed"]]
        L += [""]
    L += ["## Best combinations", "", "| | Title | Subtitle | Score | Taps a day | Gain vs in use |"
          + (" Gain without the ⚠ jumps |" if held else "") + (" Taps a day at full estimate |" if full_col else "") + " Note |",
          "|---|---|---|---|---|---|" + ("---|" if held else "") + ("---|" if full_col else "") + "---|"]
    L += [f"| {'★' if c['live'] else '→' if c['suggested'] else ''} | {c['title']} | {c['subtitle']} | {c['score']} | {c['taps']} | "
          f"{pct(c['gain'], c['live'])} |" + (f" {pct(c['gain_held'], c['live'])} |" if held else "")
          + (f" {c.get('taps_full', '')} |" if full_col else "") + f" {c['note']} |" for c in R["combos"]]
    L += ["", combos_caption(held, full_col, sug, R.get("open_value", 1.0)), "", "---", ""]
    return "\n".join(L) + render_details(res, now)


def render_details(res, now):
    """How the verdict was reached, for whoever runs the recheck: data checks, drift, real data, every set."""
    brand = now.m["brand"]
    live = next(r for r in res["sets"] if r["label"] == "live")
    H = list(res["horizons"])
    ph = E.primary_horizon(now)
    L = ["## Details: how the verdict was reached", ""]
    best = next((r for r in res["sets"] if r["label"] == res["best"]), None)
    g = more
    if res.get("same_data"):
        L.append(f"**Verdict: KEEP** — the listing was decided on {res['same_data']} with this same data. "
                 + (f"By the numbers alone {best['title']} / {best['subtitle']} brings {g(res['margin'])} taps a day than it; "
                    "only new data reopens the choice." if best and res["margin"] > 0 else "Nothing brings more taps a day."))
    elif res.get("verdict_held") and res["verdict_safe"] == "KEEP" and res["verdict_measured"] == "CHANGE":
        L.append(f"**Verdict (safe): KEEP** the live listing. As measured, {best['title']} / {best['subtitle']} brings "
                 f"{g(res['margin'])} taps a day (CHANGE), but with the phrases Astro was still measuring held at their old "
                 f"values the reading is {res['verdict_held']}, and no set reaches the {RULE_GAIN_PCT}% bar under both. The change rests on "
                 "re-estimated phrases: have Astro refresh, run `aso_engine.py measure <market> --repop`, recheck, and act only "
                 "if a change then holds. Scale check below.")
    elif res["verdict"] == "KEEP":
        if not best and len(res["sets"]) == 1:
            why = "but no alternative was compared (run without --no-search, or add vetted alternatives to listings.json)."
        elif not best and res.get("not_comparable"):
            why = "no gain can be measured: the live listing earns 0 taps a day in every scenario."
        elif not best:
            why = "no alternative passed the store rules."
        elif res["margin"] <= 0:
            why = (f"it still brings the most taps a day; the nearest alternative, {best['title']} / {best['subtitle']}, "
                   f"brings {g(res['margin'])}.")
        else:
            why = (f"the best alternative ({best['title']} / {best['subtitle']}) brings {g(res['margin'])} taps a day than the "
                   f"live listing; it needs {best['needs']:g}% or more, so the live listing stays.")
        L.append(f"**Verdict: KEEP** the live listing — {why}")
    else:
        vet = "" if best["vetted"] else " It came from the optimizer and has not had the native-speaker pass yet: read it before it ships."
        both = " It reaches the bar under both readings of the scale check (safe)." if res.get("verdict_held") else ""
        vet = vet + both
        L.append(f"**Verdict: CHANGE candidate** — {best['title']} / {best['subtitle']} brings {g(res['margin'])} taps a day "
                 f"than the live listing (it needed {best['needs']:g}%).{vet}")
    for h in res.get("held_back", []):
        L.append(f"\n{h['label']} ({h['title']} / {h['subtitle']}) brings {g(h['gain'])} taps a day, but it already "
                 f"brought {g(h['at_decision'])} when the owner chose the live set, so it needs {h['needed']:g}% to reopen that choice.")
    if res.get("old_scale_alternatives"):
        L.append(f"\nRecorded on the old relative scale (`margin_at_decision`, points, not percent): "
                 f"{', '.join(res['old_scale_alternatives'])}. Ignored: they need the plain {RULE_GAIN_PCT}%. Re-record them "
                 "with `listings.py adopt` so a passed-over runner-up keeps its higher bar.")
    if res.get("not_comparable"):
        L.append(f"\nNot comparable (the live listing earns 0 taps a day in every scenario, so no gain exists): "
                 f"{', '.join(res['not_comparable'])}.")
    basis = {"A": "this listing alone", "B": "with the other listing searched too",
             "AB": "both alone and with the other listing searched (both sets of scenarios)"}[res["rule"]]
    if res.get("cross"):
        c = res["cross"]
        L += ["", f"This storefront also searches the {c['with']} listing (vendor-reported pairing unless Apple documents it), "
              f"which alone earns {c['fixed_alone']:.0f} taps/day here. A = this listing alone; B = both listings searched."]
    L += ["", f"Gain = geometric mean, over {res.get('scenarios', 12)} scenarios (every rating horizon × every field "
          f"weighting, {basis}), of the option's taps a day ÷ the live listing's, minus 1. A change needs a gain of "
          f"{RULE_GAIN_PCT}% or more. Score = fixed scale from taps a day at {ph}: every 10 points is twice the taps. "
          f"Primary horizon: {brand} holds {res['primary_ratings']} ratings ({ph}).", ""]

    # Data freshness.
    d = res["drift"]
    now_date, how = res["data_now"]
    L += ["## Data", ""]
    if not res.get("compare", True):
        L += [f"- Current data: measured {now_date} (from {how}{FILE_DATES if how == 'file dates' else ''}).",
              "- This report compares nothing: it stands on today's data alone. `--compare` adds the comparison with the "
              "data the listing was decided on (drift, keywords that jumped from near zero, the verdict with them held)."]
        if (res.get("snapshot_how") or "").startswith(SAME_DATA):
            L += [f"- listings.json says this listing was decided on this data ({res['snapshot_how']})."]
        elif res.get("snapshot_how") == DATA_CHANGED:
            L += [f"- The cache is {DATA_CHANGED}."]
    elif not d:
        L += [f"- Current data: measured {now_date} (from {how}{FILE_DATES if how == 'file dates' else ''}).",
              "- **No earlier snapshot** of this store's data, so nothing can be compared and no drift can be measured."
              + (f" The cache is {DATA_CHANGED}." if res.get("snapshot_how") == DATA_CHANGED else
                 " The live listing was only rescored on the data it was decided with."),
              "- A real recheck needs Astro open and fresh data: `aso_engine.py serp <market> --fresh --app-id <id>`, then this command again."]
        if (res.get("snapshot_how") or "").startswith(SAME_DATA):
            L += ["- listings.json says this listing was decided on this data, so there is nothing earlier to compare "
                  f"with yet ({res['snapshot_how']})."]
        if res.get("history_unrecorded"):
            L += ["- `history/` exists but this cache records no snapshot (refreshed.json). Pass `--snapshot <folder>` to compare with one."]
    else:
        L += [f"- Now: data measured {now_date} (from {how}{FILE_DATES if how == 'file dates' else ''}). Then: snapshot "
              f"`{d['snapshot']}` ({res.get('snapshot_how')})."]
        if d["pops_stale"]:
            L += [f"- **Popularity was not refreshed**: all {d['pops_compared']} phrases both snapshots share have the same "
                  "popularity, so popularity drift is not measured (an empty list below is not stable demand). Let Astro "
                  "update the app's keywords, then re-read popularity only: `aso_engine.py measure <market> --repop` "
                  "(keeps the top 10s and the snapshot)."]
        else:
            L += [f"- Popularity changed on {d['pops_changed']} of {d['pops_compared']} shared phrases."]
        if d["serps_identical"]:
            L += ["- The top 10s are identical to the snapshot's, rating counts included: check that the refresh really "
                  "refetched them (live top 10s rarely stay exactly the same for weeks)."]
        if d["snapshot_missing"]:
            L += [f"- {len(d['snapshot_missing'])} phrase(s) were added after the snapshot and count as unmeasured there."]
        if d["not_in_snapshot"]:
            L += [f"- Not in snapshot (no top 10 fetched then, e.g. retagged or newly tagged since; scored 0 then): "
                  f"{', '.join(d['not_in_snapshot'][:20])}."]
    rf = res.get("refresh") or {}
    if rf.get("status") == "refreshing":
        L += [f"- The refresh started {rf['date']} has not finished (top 10s incomplete): rerun `serp` for this market."]
    if res.get("overridden"):
        L += [f"- Held at hand-corrected values (pop_overrides.json), so no drift is measured for them: {', '.join(res['overridden'])}."]
    if res.get("at_decision") and res.get("compare", True):
        z = res["at_decision"]
        tp = (z.get("taps_per_day") or {}).get(ph)
        then_bits = [f"score {z['score']}"] if z.get("score") is not None else (
            [f"score {E.fixed_score(tp)}"] if tp is not None else [])
        if tp is not None:
            then_bits.append(f"{tp} taps/day ({ph})")
        if "score" not in z and any(k in z for k in ("robust", "decision")):
            then_bits.append("recorded on the old relative scale (" + ", ".join(f"{k} {z[k]}" for k in ("robust", "decision") if k in z)
                             + "): not comparable with today's score")
        cross_b = res.get("cross") and res["rule"] != "A"
        td = live["taps_B_now"] if cross_b else live["taps_now"]
        now_tp = td.get(ph, next(iter(td.values())))
        L += [f"- At decision ({z.get('date', '?')}): {', '.join(then_bits) or 'no numbers recorded'}. Now: score {live['score_now']}, "
              f"{now_tp:.0f} taps/day ({ph}{', both listings' if cross_b else ''})."]
    L += [""]

    # Live listing then vs now: absolute taps first; relative scores separately, with what they mean.
    L += render_scale(res)
    L += ["## The live listing", "", f"`{live['title']}` / `{live['subtitle']}` / `{live['keywords']}`", "",
          "Estimated search taps a day (the model's absolute estimate" + ("; then = snapshot data, now = current data" if d else "")
          + "):", "",
          "| | " + " | ".join(f"{h}" for h in H) + " |", "|---|" + "---|" * len(H)]
    if live.get("taps_then"):
        L.append("| Then | " + " | ".join(f"{live['taps_then'][h]:.0f}" for h in H) + " |")
    L.append("| Now | " + " | ".join(f"{live['taps_now'][h]:.0f}" for h in H) + " |")
    L += ["", f"Score (fixed scale, {ph}): " + (f"{live['score_then'] if live.get('score_then') is not None else '–'} then, "
                                                 if d else "") + f"{live['score_now']} now."]
    if "taps_B_now" in live:
        L += ["", "Both listings searched (B):", "", "| | " + " | ".join(f"Taps/day {h}" for h in H) + " |",
              "|---|" + "---|" * len(H)]
        if live.get("taps_B_then"):
            L.append("| Then | " + " | ".join(f"{live['taps_B_then'][h]:.0f}" for h in H) + " |")
        L.append("| Now | " + " | ".join(f"{live['taps_B_now'][h]:.0f}" for h in H) + " |")
        L += ["", f"This listing adds {live['added_now']:.0f} taps/day ({ph}) to what the other listing already earns."]
    L += [""]

    if d:
        L += ["## What moved", "", f"Popularity moves of {res['noise']}+ points on target phrases (smaller moves are noise):", ""]
        if d["pops_stale"]:
            L += ["- Not measured: popularity was not refreshed (see Data)."]
        elif d["pop_moves"]:
            L += ["Searches × = estimated searches now ÷ then, from the popularity curve (2.0 = twice as many).", "",
                  "| Phrase | Rel | Then | Now | Searches × |", "|---|---|---|---|---|"]
            L += [f"| {m['phrase']} | {m['rel']} | {m['then']} | {m['now']} | {m['searches_x']} |" for m in d["pop_moves"][:20]]
        else:
            L += ["- None."]
        if d["crossed_floor"]:
            L += ["", "Crossed the 'too small to measure' floor (enter or leave the targets):", ""]
            L += [f"- {m['phrase']} ({m['rel']}): {m['then']} → {m['now']}" for m in d["crossed_floor"]]
        L += ["", "Top-10 changes on the phrases that matter most:", ""]
        if d["serp_moves"]:
            for s in d["serp_moves"]:
                bits = []
                if s["entered"]:
                    bits.append("new: " + ", ".join(f"{x['name']} ({x['ratings']:,})" for x in s["entered"]))
                if s["left"]:
                    bits.append("left: " + ", ".join(f"{x['name']}" for x in s["left"]))
                if s["crossed_our_ratings"]:
                    bits.append("passed our rating count: " + ", ".join(f"{x['name']} ({x['then']:,}→{x['now']:,})" for x in s["crossed_our_ratings"]))
                rk = f"our est. rank {s['our_rank_then']}→{s['our_rank_now']}" if s["our_rank_then"] != s["our_rank_now"] else ""
                L.append(f"- **{s['phrase']}**: " + "; ".join(bits + ([rk] if rk else [])))
        else:
            L += ["- None."]
        L += [""]

    L += render_context(res, now)
    hd = any("gain_held_pct" in r for r in res["sets"])
    first = lambda d: d.get(ph, next(iter(d.values())))
    gain_cells = lambda r: (f"**{pct(r['gain_pct'], r['label'] == 'live')}** | {'–' if r['label'] == 'live' else format(r['needs'], 'g') + '%'} | "
                            + (f"{pct(r.get('gain_held_pct'), r['label'] == 'live')} | " if hd else ""))
    gain_head, gain_sep = "Gain | Needs | " + ("Gain held | " if hd else ""), "---|---|" + ("---|" if hd else "")
    if res.get("cross"):
        L += ["## Options (current data)", "",
              f"| # | Title | Subtitle | {gain_head}Score | Taps/day {ph} alone | Both listings | Added | Vetted | Lint |",
              f"|---|---|---|{gain_sep}---|---|---|---|---|---|"]
        for r in res["sets"][:12]:
            L.append(f"| {r['label']} | {r['title']} | {r['subtitle']} | {gain_cells(r)}{r['score_now']} | "
                     f"{first(r['taps_now']):.0f} | {first(r['taps_B_now']):.0f} | {r['added_now']:.0f} | "
                     f"{eligible(r)} | {'; '.join(r['lint']) or 'ok'} |")
    else:
        L += ["## Options (current data)", "",
              f"| # | Title | Subtitle | {gain_head}Score | Taps/day {ph} | " + ("Then | " if d else "") + "Vetted | Lint |",
              f"|---|---|---|{gain_sep}---|---|" + ("---|" if d else "") + "---|---|"]
        for r in res["sets"][:12]:
            then = (f"{r['taps_then'][ph]:.0f} | " if r.get("taps_then") else "– | ") if d else ""
            L.append(f"| {r['label']} | {r['title']} | {r['subtitle']} | {gain_cells(r)}{r['score_now']} | "
                     f"{r['taps_now'][ph]:.0f} | {then}{eligible(r)} | {'; '.join(r['lint']) or 'ok'} |")
    L += ["", "; ".join(["Gain: vs the live listing, averaged over the scenarios", "Needs: the bar this option must reach"]
                        + (["Gain held: with the jumped phrases at their snapshot popularity"] if hd else [])
                        + (["Then: taps a day on the snapshot data"] if d else [])) + "."]
    L += ["", "Keyword fields:", ""] + [f"- **{r['label']}** `{r['keywords']}` ({len(r['keywords'])})"
                                         + (f" — note: {'; '.join(r['advice'])}" if r.get("advice") else "") for r in res["sets"][:12]]
    L += ["", "Numbers come from the engine and the cached Astro data only. 'Vetted' sets were read by a native speaker; "
          "optimizer sets were not."]
    return "\n".join(L)


if __name__ == "__main__":
    main()
