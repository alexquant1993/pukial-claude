#!/usr/bin/env python3
"""Cross-listing scorer: one storefront that searches two of the app's listings.

A storefront can index more than one localisation (Canada: en-CA + fr-CA; vendors also report the
US indexing es-MX, and most non-English stores indexing en-GB). Scored alone, the second listing
double-counts searches the first already wins. Here one listing stays fixed and candidate sets for the
other are scored two ways:

    A  the store searches only the listing being decided (the plain engine view)
    B  it also searches the fixed listing; each phrase counts once, at the best field either gives it

Decision score (--rule, required): AB = mean of the Robust-style score under A and under B (2 x 12
scenarios); B = under B only, for a listing that never stands alone in that store (fr-CA in Canada, judged
by what it adds to en-CA); A = alone. It ranks the candidates within this run. Whether a live listing should
change is decided by recheck.py with the same rule: by gain in taps a day vs the listing in use (10% or more).

Run: python3 crosslisting.py <primary market.json> <secondary market.json> --decide secondary --rule B
         --fixed "label|title|subtitle|keywords" --set "label|title|subtitle|keywords" ... [--search]
         [--tag "phrase=H"] [--offline] [--workspace DIR] [--out DIR]

`primary` is the storefront's own market file: its store, cache (popularity, top 10s) and rating
horizons are used. Relevance tags: when both files are for the same store, both tag sets are used and
the primary's tag wins on overlap; otherwise only the primary's tags count (the secondary file's tags
describe searchers in another store). --tag overrides a tag for this scoring only.
"""
import argparse, json, os, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aso_engine as E  # noqa: E402


def market_dict(path):
    """A market file as the matcher needs it (folded stopwords), without touching any cache."""
    m = json.load(open(path))
    m["stopwords"] = sorted({E.fold(w) for w in m["stopwords"]})
    return m


class Pair:
    def __init__(self, primary, secondary_m, fixed, decide="secondary", tags=None):
        """primary: aso_engine.Market (the storefront). secondary_m: market dict. fixed: (t, s, k)."""
        self.P, self.decide, self.fixed = primary, decide, tuple(fixed) if fixed else None
        self.Sm = secondary_m
        self.dm = secondary_m if decide == "secondary" else primary.m  # matcher for candidate sets
        self.fm = primary.m if decide == "secondary" else secondary_m  # matcher for the fixed listing
        rel = {}
        if secondary_m["store"] == primary.m["store"]:
            for p, r in secondary_m["relevance"].items():
                rel[E.fold(p)] = r
        for p, r in primary.m["relevance"].items():
            rel[E.fold(p)] = r  # the storefront's own tags win on overlap
        for p, r in (tags or {}).items():
            rel[E.fold(p)] = r
        self.rel = rel
        bar = primary.m.get("min_popularity", E.MODEL["min_popularity"])
        self.tg = [p for p, r in rel.items() if E.REL.get(r, 0) > 0 and primary.pops.get(p, [5])[0] > bar]
        self.not_in_snapshot = []
        if primary.astro.allow_missing:  # snapshot side: skip targets that snapshot never fetched a top 10 for
            self.not_in_snapshot = [p for p in self.tg if not primary.astro.has_serp(p)]
            self.tg = [p for p in self.tg if p not in self.not_in_snapshot]
        self.unmeasured = sorted(p for p, r in rel.items() if E.REL.get(r, 0) > 0 and p not in primary.pops)
        self.H = E.horizons(primary)
        self.r0 = self.H[E.primary_horizon(primary)]
        self.cache = {}

    # -- scoring (exact: the same where() matching as the engine) -------------------------
    def pv(self, p, r):
        k = (p, r, E.open_value())
        if k not in self.cache:
            pop = self.P.pops.get(p, [5])[0]
            share, rank = E.reach(self.P.astro.serp(p), r)
            self.cache[k] = E.traffic(pop) * share * E.REL[self.rel[p]]
        return self.cache[k]

    def total(self, dset, r, fw, B):
        s = 0.0
        fixed = self.fixed if B else None
        for p in self.tg:
            ws = [E.where(*fixed, p, self.fm) if fixed else None, E.where(*dset, p, self.dm) if dset else None]
            w = max((fw[x] for x in ws if x), default=0)
            if w:
                s += w * self.pv(p, r)
        return s

    def robust(self, sets, B):
        acc, n = [0.0] * len(sets), 0
        for fw in E.ALT_WEIGHTS:
            for r in self.H.values():
                ts = [self.total(s, r, fw, B) for s in sets]
                top = max(ts) or 1
                acc = [a + t / top for a, t in zip(acc, ts)]
                n += 1
        return [100 * a / n for a in acc]

    def rank(self, sets, rule="AB"):
        """sets: list of (label, t, s, k). Returns rows sorted by the decision score of `rule`.

        rule A = Robust alone, B = Robust with the fixed listing searched too, AB = their mean.
        """
        tsk = [x[1:] for x in sets]
        rA, rB = self.robust(tsk, False), self.robust(tsk, True)
        FW = E.MODEL["field_weight"]
        alone = self.total(None, self.r0, FW, True)
        rows = []
        for (label, t, s, k), a, b in zip(sets, rA, rB):
            tb = self.total((t, s, k), self.r0, FW, True)
            rows.append(dict(label=label, title=t, subtitle=s, keywords=k, A=a, B=b,
                             decision={"A": a, "B": b, "AB": (a + b) / 2}[rule], rule=rule,
                             taps_A=self.total((t, s, k), self.r0, FW, False), taps_B=tb, added=tb - alone,
                             fixed_alone=alone, lint=E.lint(self.dm, t, s, k),
                             horizon_taps_A={h: self.total((t, s, k), r, FW, False) for h, r in self.H.items()},
                             horizon_taps_B={h: self.total((t, s, k), r, FW, True) for h, r in self.H.items()}))
        rows.sort(key=lambda x: -x["decision"])
        return rows

    # -- candidate search (fast token path for spaced languages, same maths) ---------------
    def _fast(self):
        return self.dm["lang"] not in E.CJK and self.fm["lang"] not in E.CJK

    def _prep(self, t, s):
        lang = self.dm["lang"]
        tt, st = E.tokens(t, lang), E.tokens(s, lang)
        cat = set(E.tokens(" ".join(self.dm.get("category_words", [])), lang))
        out = {}
        for p in self.tg:
            pt = E.tokens(p, lang)
            if E.contains(tt, pt):
                out[p] = "title"
            elif E.contains(st, pt):
                out[p] = "subtitle"
            else:
                out[p] = frozenset(set(pt) - set(tt) - set(st) - cat)
        return out

    def _fixedw(self):
        if not hasattr(self, "_fw"):
            self._fw = {p: (E.where(*self.fixed, p, self.fm) if self.fixed else None) for p in self.tg}
        return self._fw

    def _ftotal(self, pr, kwt, fw, r, B):
        tot, fx = 0.0, self._fixedw()
        for p, st in pr.items():
            w = fw[st] if isinstance(st, str) else (fw["cross"] if st <= kwt else 0)
            if B and fx[p]:
                w = max(w, fw[fx[p]])
            if w:
                tot += w * self.pv(p, r)
        return tot

    def _obj(self, t, s, kw_words):
        FW = E.MODEL["field_weight"]
        if self._fast():
            lang, stop = self.dm["lang"], set(self.dm["stopwords"])
            pr = self._prep(t, s)
            kwt = {x for w in kw_words for x in E.tokens(w, lang) if x not in stop}
            a, b = self._ftotal(pr, kwt, FW, self.r0, False), self._ftotal(pr, kwt, FW, self.r0, True)
        else:
            k = ",".join(kw_words)
            a, b = self.total((t, s, k), self.r0, FW, False), self.total((t, s, k), self.r0, FW, True)
        return {"A": a, "B": b, "AB": (a + b) / 2}[getattr(self, "fill_rule", "AB")]

    def kwfill(self, t, s, ban=()):
        """Greedy keyword field for the decided listing, maximising the rule's objective per character."""
        lang, stop, lim = self.dm["lang"], set(self.dm["stopwords"]), self.dm["limits"]["keywords"]
        used = set(E.tokens(t, lang)) | set(E.tokens(s, lang)) | set(E.tokens(" ".join(self.dm.get("category_words", [])), lang))
        banned = {E.fold(b) for b in self.dm["banned"]} | {E.fold(b) for b in ban}
        wo = lambda p: [w for w in E.fold(p).split() if w not in stop and not set(E.tokens(w, lang)) & used]
        singles = {w for p in self.tg for w in wo(p)}
        bundles = {tuple(sorted(set(wo(p)))) for p in self.tg if len(set(wo(p))) > 1}
        cands = [c for c in [(w,) for w in singles] + list(bundles)
                 if not set(c) & banned and all(self.rel.get(w) != "X" for w in c)]
        chosen = []
        base = self._obj(t, s, chosen)
        while True:
            best = None
            for c in cands:
                add = [w for w in c if w not in chosen]
                if not add or len(",".join(chosen + add)) > lim:
                    continue
                g = (self._obj(t, s, chosen + add) - base) / (len(",".join(add)) + 1)
                if g > 1e-9 and (best is None or g > best[0]):
                    best = (g, add)
            if not best:
                return ",".join(chosen)
            chosen += best[1]
            base = self._obj(t, s, chosen)

    def search(self, n_phrases=30, keep=25, ban=(), rule="AB"):
        """Title x subtitle candidates for the decided listing: the best 25 under A, under B and under A+B."""
        self.fill_rule = rule
        m, lang = self.dm, self.dm["lang"]
        brand, lim = m["brand"], m["limits"]
        vis = m.get("title_visible") or lim["title"]
        stop = set(m["stopwords"])
        phr = sorted(self.tg, key=lambda p: -self.pv(p, self.r0))[:n_phrases]
        multi = [p for p in phr if len(p.split()) >= 2] or phr
        words = sorted({p for p in self.tg if len(p.split()) == 1 and self.rel[p] in ("H", "M")} - stop)
        titles = set()
        for a in multi:
            for tpl in m["title_templates"]:
                if "{W}" in tpl:
                    for w in words:
                        if w not in a.split():
                            titles.add(tpl.format(A=E.cap(a), W=E.cap(w), B=brand))
                else:
                    titles.add(tpl.format(A=E.cap(a), B=brand))
        titles = {t for t in titles if len(t) <= lim["title"] and brand in t[:vis]}
        subs = set()
        for a in phr:
            subs.add(E.cap(a))
            for b in phr:
                if a != b and not set(E.tokens(a, lang)) & set(E.tokens(b, lang)):
                    for sep in m["subtitle_separators"]:
                        subs.add(E.cap(a) + sep + E.cap(b))
        subs = {s for s in subs if len(s) <= lim["subtitle"]}
        FW, pairs = E.MODEL["field_weight"], []
        for t in titles:
            tt = set(E.tokens(t, lang))
            for s in subs:
                if tt & set(E.tokens(s, lang)):
                    continue
                if self._fast():
                    pr = self._prep(t, s)
                    a, b = self._ftotal(pr, set(), FW, self.r0, False), self._ftotal(pr, set(), FW, self.r0, True)
                else:
                    a, b = self.total((t, s, ""), self.r0, FW, False), self.total((t, s, ""), self.r0, FW, True)
                pairs.append((a, b, t, s))
        seen, pick = set(), []
        for key in (lambda x: x[0], lambda x: x[1], lambda x: x[0] + x[1]):
            c = 0
            for x in sorted(pairs, key=key, reverse=True):
                if (x[2], x[3]) in seen:
                    continue
                seen.add((x[2], x[3]))
                pick.append(x)
                c += 1
                if c >= keep:
                    break
        print(f"searched {len(titles)} titles x {len(subs)} subtitles; filling {len(pick)} keyword fields", file=sys.stderr)
        return [(f"s{i}", t, s, self.kwfill(t, s, ban)) for i, (_, _, t, s) in enumerate(pick, 1)]


RULES = {"A": "Robust of this listing alone", "B": "Robust with the fixed listing searched too",
         "AB": "mean of Robust alone and Robust with the fixed listing"}


def report(pair, rows, title):
    P = pair.P.m
    L = [f"# {title}", "",
         f"Storefront **{P['store'].upper()}**; deciding the **{pair.dm.get('locale', pair.dm['lang'])}** listing, "
         f"with **{pair.fm.get('locale', pair.fm['lang'])}** fixed as: `{' | '.join(pair.fixed) if pair.fixed else '(none)'}`.", "",
         f"Taps/day at the primary horizon ({pair.r0} ratings). A = this listing alone; B = with the fixed listing "
         f"(the fixed listing alone earns {rows[0]['fixed_alone']:.0f}/day). Decision = {RULES[rows[0]['rule']]}. "
         f"Score = fixed scale from the rule's taps/day (B for rules B and AB): every 10 points is twice the taps. "
         f"{len(pair.tg)} target phrases.", "",
         "| # | Title | Subtitle | Robust A | Robust B | Decision | Score | Taps A | Taps B | Added in B | Lint |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['label']} | {r['title']} | {r['subtitle']} | {r['A']:.0f} | {r['B']:.0f} | **{r['decision']:.1f}** | "
                 f"{E.fixed_score(r['taps_A'] if r['rule'] == 'A' else r['taps_B'])} | {r['taps_A']:.0f} | {r['taps_B']:.0f} | {r['added']:.0f} | {'; '.join(r['lint']) or 'ok'} |")
    L += ["", "Keyword fields:", ""] + [f"- **{r['label']}** `{r['keywords']}` ({len(r['keywords'])})" for r in rows]
    if pair.unmeasured:
        L += ["", f"Not measured in this store (left out): {', '.join(pair.unmeasured[:30])}"]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Score one listing by what it adds next to another listing in the same storefront.")
    ap.add_argument("primary", help="the storefront's own market file (store, cache, horizons)")
    ap.add_argument("secondary", help="the other listing's market file (its language, stopwords, tags)")
    ap.add_argument("--decide", choices=["primary", "secondary"], default="secondary")
    ap.add_argument("--fixed", required=True, help="label|title|subtitle|keywords of the listing that stays")
    ap.add_argument("--set", action="append", default=[], help="label|title|subtitle|keywords candidate (repeatable)")
    ap.add_argument("--rule", choices=["A", "B", "AB"], required=True,
                    help="decision score: A alone, B with the fixed listing, AB the mean (B when the store always "
                         "searches both listings and this one never stands alone, e.g. fr-CA in Canada)")
    ap.add_argument("--search", action="store_true", help="also search title x subtitle candidates (slow)")
    ap.add_argument("--tag", action="append", default=[], help="phrase=H|M|L|X override for this scoring")
    ap.add_argument("--ban", action="append", default=[], help="extra word the keyword filler must not use")
    ap.add_argument("--out", help="folder for crosslisting_<store>_<locale>.md/.json (default: print only)")
    ap.add_argument("--top", type=int, default=15)
    E.add_common_args(ap)
    a = ap.parse_args()
    try:
        P = E.open_market(a.primary, a)
        Sm = market_dict(a.secondary)
        tags = dict(x.split("=", 1) for x in a.tag)
        pair = Pair(P, Sm, E.parse_set(a.fixed)[1:], a.decide, tags)
        sets = [E.parse_set(s) for s in a.set]
        if a.search:
            sets += pair.search(ban=a.ban, rule=a.rule)
        if not sets:
            sys.exit("give candidate sets with --set, or --search")
        rows = pair.rank(sets, a.rule)[:max(a.top, len(a.set))]
    except E.CacheMiss as e:
        sys.exit(str(e))
    md = report(pair, rows, f"Cross-listing scorecard — {P.m['store'].upper()}")
    print(md)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        base = os.path.join(a.out, f"crosslisting_{P.m['store']}_{pair.dm.get('locale', pair.dm['lang'])}")
        E.write_text(base + ".md", md)
        E.write_json(base + ".json", rows, ensure_ascii=False, indent=1)
        print(f"\nwritten: {base}.md")


if __name__ == "__main__":
    main()
