#!/usr/bin/env python3
"""ASO engine: one repeatable App Store metadata pipeline per storefront x locale (python3 stdlib).

    measure  -> pull popularity/difficulty for every phrase in the market file (Astro)
    serp     -> pull the live top 10 for every candidate phrase (Astro)
    expand   -> mine competitor titles/subtitles + Astro extraction for new phrases
    untagged -> list phrases above the popularity bar that still need a relevance tag
    singles  -> every single-word target with its own top 10, to check its tag
    scale    -> market_scale from the rating counts of apps in both this store's and the US top 10s
    optimize -> search title x subtitle x keyword-field sets, score them, write a scorecard
    score    -> score explicit sets (title/subtitle/keywords); prints, writes only with --out

Run: python3 aso_engine.py <cmd> <market.json> [--workspace DIR] [--offline] [--fresh]
     [--app-id ID] [--out DIR] [--set "label|title|subtitle|keywords"] ...

Workspace: the folder that holds the market files, `cache/<store>/`, scorecards and history. It
defaults to the market file's folder. Nothing is ever resolved from this script's own folder except
the bundled default `model.json` (a workspace `model.json` wins, so old decisions stay reproducible).

Scoring model (all constants live in MODEL and are calibrated in model.json):

    value(p) = traffic(pop) * reach(p, R) * relevance(p) * field_weight(where p matches)

    traffic(pop)   estimated relative search volume from Astro popularity (exponential curve)
    reach(p, R)    share of that phrase's taps we can win: our estimated rank in p's top 10 when we
                   hold R ratings (we slot above every app with fewer ratings), read off the
                   rank->tap-share curve (calibrated: what apps predicted at that rank really earn).
                   An open keyword (top 10 of almost unrated apps) counts at a tenth of that: its
                   demand is unproven. value is therefore in estimated search taps per day.
    relevance      H / M / L from the market file (X = excluded)
    field_weight   title > subtitle > phrase assembled across fields

Field scores: each field's contribution normalised to the best value that field reaches across
all searched candidates (0-100). Overall: total normalised the same way. Coverage: total as a
share of the ideal (every relevant phrase exact-matched in the title) - comparable across markets.
"""
import argparse, contextlib, datetime, json, math, os, re, shutil, statistics, subprocess, sys, time, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ASTRO = os.environ.get("ASO_ASTRO_SH", os.path.join(HERE, "astro.sh"))
# * Astro is one local server per Mac, shared by every app and workspace, so its lock is machine-wide.
LOCK = os.environ.get("ASO_ASTRO_LOCK", os.path.join(os.path.expanduser("~"), ".cache", "aso-listing", "astro.lock"))

MODEL = {}


def load_model(path):
    """Load model constants in place, so every module holding MODEL sees the same values."""
    d = json.load(open(path))
    MODEL.clear()
    MODEL.update(d)
    MODEL["_path"] = os.path.abspath(path)
    return MODEL


def model_path(workspace=None, override=None):
    """--model wins, then <workspace>/model.json (frozen with the decisions), then the bundled one."""
    if override:
        return override
    if workspace and os.path.exists(os.path.join(workspace, "model.json")):
        return os.path.join(workspace, "model.json")
    return os.path.join(HERE, "model.json")


load_model(model_path())


class CacheMiss(RuntimeError):
    """Offline run needed data the cache does not hold."""


class NoTargets(RuntimeError):
    """Nothing to score: no relevant phrase is above the popularity bar (in a snapshot: none of them has a top 10)."""


class AstroToolError(RuntimeError):
    """Astro answered, but with the tool's own error (e.g. "App not found"): retrying won't help."""


# * Astro's tools, as its server lists them (tools/list, 2026-11-12). Trust tools/list over Astro's docs:
# the docs name a search_rankings tool the server doesn't have (it has get_keyword_performance).
READ_TOOLS = {"list_apps", "get_app_keywords", "get_keyword_performance", "get_app_ratings", "search_app_store",
              "get_keyword_suggestions", "get_most_searched_keywords", "extract_competitors_keywords"}
WRITE_TOOLS = {"add_app", "add_keywords", "set_keyword_tag", "set_keyword_note", "manage_tag"}  # only after the user's yes
FORBIDDEN_TOOLS = {"remove_keywords"}  # destructive: never from this skill
PLATFORMS = ["iphone", "ipad", "mac", "appletv", "realityDevice"]
CALLS = {"ok": 0, "retried": 0, "error": 0}  # this command's Astro calls, printed at exit
SETTLE_SECONDS = 20  # wait after add_keywords before reading popularity back (Astro measures new phrases late)
FLOOR_SUSPECT = 9  # popularity at or below this, for a phrase that looks common, is probably not measured yet


def _log_call(ws, tool, outcome, started):
    line = f"{datetime.datetime.now().isoformat(timespec='seconds')}\t{tool}\t{outcome}\t{time.time() - started:.1f}s\n"
    try:
        os.makedirs(ws, exist_ok=True)
        with open(os.path.join(ws, "astro-calls.log"), "a") as f:
            f.write(line)
    except OSError:
        pass


def _report_calls():
    n = sum(CALLS.values())
    if n:
        print(f"Astro calls this command: {CALLS['ok']} ok, {CALLS['retried']} retried, {CALLS['error']} failed "
              "(each logged in <workspace>/astro-calls.log)", file=sys.stderr)


import atexit  # noqa: E402
atexit.register(_report_calls)


FRESH_GUARD_DAYS = 7  # a finished refresh younger than this is not snapshotted again without --force-fresh


def write_text(path, text):
    """Write via a temp file + rename, so an interrupted run never leaves a half-written file."""
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def write_json(path, obj, **kw):
    write_text(path, json.dumps(obj, **kw))


# ----------------------------------------------------------------------------- text
def _strip_latin(c):
    if "LATIN" not in unicodedata.name(c, ""):
        return c
    return "".join(x for x in unicodedata.normalize("NFD", c) if not unicodedata.combining(x))


def fold(s):
    """Lowercase + strip accents from Latin letters only ('hábitos' -> 'habitos').

    Hangul and kana must stay composed: decomposing them turns 가계부 into jamo and プ into フ,
    which Astro then measures as different (unsearched) words.
    """
    s = unicodedata.normalize("NFC", (s or "").lower().replace("&", " ").replace("’", "'"))
    return "".join(_strip_latin(c) for c in s)


EN_NOT_PLURAL = {"news"}  # singulars that only look plural: "news" is not "new"


def en_stem(t):
    """One token for an English singular and its plural (Apple matches them): trackers/tracker, diaries/diary,
    calories/calorie, taxes/tax, watches/watch, classes/class. A stem, not a word: both forms of expense give
    "expens". Tokens are only ever compared with each other."""
    if len(t) <= 3 or t in EN_NOT_PLURAL:
        return t
    if t.endswith("ies") and len(t) > 4:
        return t[:-3] + "y"
    if t.endswith("s") and not t.endswith("ss"):
        t = t[:-1]
    if len(t) > 3 and t.endswith("ie"):
        return t[:-2] + "y"  # calorie, movie: where their plural lands
    if len(t) > 3 and t.endswith("e") and t[:-1].endswith(("s", "x", "z", "ch", "sh")):
        t = t[:-1]  # the e of an -es plural (taxes, watches, classes), and of a singular that has one (expense)
    return t


def tokens(s, lang):
    out = []
    for t in re.findall(r"[\w']+", fold(s)):
        out.append(en_stem(t) if lang == "en" else t)
    return out


CJK = {"ja", "zh"}


def contains(seq, sub):
    n = len(sub)
    return any(seq[i:i + n] == sub for i in range(len(seq) - n + 1))


def where(title, subtitle, kw, phrase, mkt):
    """Best field a phrase matches in: title, subtitle, cross (assembled), or None.

    Every word of the phrase must be present. Apple ignores stop words only inside the hidden
    keyword field, so they can't be supplied from there - they must be visible in title/subtitle.
    """
    lang, stop = mkt["lang"], set(mkt["stopwords"])
    if lang in CJK:  # Japanese has no word spaces: match as substrings
        sq = lambda x: re.sub(r"[\s,、・:：\-–—|&]+", "", fold(x))
        p, cat = sq(phrase), sq(" ".join(mkt.get("category_words", [])))
        if p in sq(title):
            return "title"
        if p in sq(subtitle):
            return "subtitle"
        if p in sq(title) + sq(subtitle) + sq(kw) + cat:
            return "cross"
        parts = [x for x in re.split(r"[\s,]+", fold(phrase)) if x]
        blob = sq(title) + sq(subtitle) + sq(kw) + cat
        return "cross" if len(parts) > 1 and all(sq(x) in blob for x in parts) else None
    p = tokens(phrase, lang)
    t, s = tokens(title, lang), tokens(subtitle, lang)
    k = [w for w in tokens(kw.replace(",", " , "), lang) if w not in stop]
    k += tokens(" ".join(mkt.get("category_words", [])), lang)  # Apple indexes the category name
    if contains(t, p):
        return "title"
    if contains(s, p):
        return "subtitle"
    if all(w in set(t) | set(s) | set(k) for w in p):
        return "cross"
    return None


def serp_file(phrase):
    return re.sub(r"\W+", "_", fold(phrase)) + ".json"


# ----------------------------------------------------------------------------- astro
class Astro:
    """Astro access plus the on-disk cache for one storefront.

    cache_dir defaults to <workspace>/cache/<store>. offline=True never calls Astro and never writes:
    a phrase missing from the cache is a CacheMiss naming it.
    """

    def __init__(self, store, workspace, app_id=None, offline=False, cache_dir=None, allow_missing=False, platform="iphone"):
        self.store, self.ws, self.app_id, self.offline = store, workspace, app_id, offline
        self.platform = platform or "iphone"  # Astro tracks iPhone and Mac separately; this skill defaults to iPhone
        self.allow_missing, self.missing = allow_missing, []  # snapshots: phrases added later score as unmeasured
        self.dir = cache_dir or os.path.join(workspace, "cache", store)
        self.mem = {}  # top-10s read once per run (pure speed-up: the files don't change mid-run)
        if not offline:
            os.makedirs(os.path.join(self.dir, "serp"), exist_ok=True)

    def _app(self):
        if not self.app_id:
            raise SystemExit("No Astro app id. Create the placeholder app in Astro (or use the real App Store "
                             "ID after launch) and pass --app-id, or set astro_app_id in listings.json.")
        return str(self.app_id)

    def call(self, tool, args, attempts=6):
        """One Astro call at a time across every process, with the answer validated.

        Astro's local server can hand an answer to the wrong caller when calls overlap, so the lock
        is held for the whole call (not just its start) and every answer must echo what was asked.
        Astro allows 60 requests/minute per client; calls are also spaced >= 1.15 s apart.
        """
        if self.offline:
            raise CacheMiss(f"offline: would need Astro {tool} {json.dumps(args, ensure_ascii=False)[:120]}")
        import fcntl
        os.makedirs(os.path.dirname(LOCK), exist_ok=True)
        out = ""
        logws = self.ws or os.path.dirname(LOCK)
        for attempt in range(attempts):
            started = time.time()
            with open(LOCK, "a+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    f.seek(0)
                    last = float(f.read() or 0)
                    wait = 1.15 - (time.time() - last)
                    if wait > 0:
                        time.sleep(wait)
                    argv = [ASTRO, "--list"] if tool == "tools/list" else [ASTRO, tool, json.dumps(args, ensure_ascii=False)]
                    out = subprocess.run(argv, capture_output=True, text=True, timeout=300).stdout
                    f.seek(0); f.truncate(); f.write(str(time.time())); f.flush()
                finally:
                    fcntl.flock(f, fcntl.LOCK_UN)
            try:
                d = json.loads(out)
            except json.JSONDecodeError:
                CALLS["retried"] += 1
                _log_call(logws, tool, "no JSON, retry", started)
                time.sleep(5 * (attempt + 1))
                continue
            if isinstance(d, dict) and d.get("tool_error"):
                msg = str(d.get("error", ""))
                if not any(x in msg.lower() for x in ("429", "rate limit", "too many")):
                    CALLS["error"] += 1
                    _log_call(logws, tool, "tool error: " + msg[:120].replace("\t", " "), started)
                    raise AstroToolError(f"astro {tool}: {msg[:300]}")
            if isinstance(d, dict) and "error" in d or not self._valid(tool, args, d):
                CALLS["retried"] += 1
                _log_call(logws, tool, "error or invalid answer, retry", started)
                time.sleep(5 * (attempt + 1))  # rate-limit and cross-wired answers are retried, never cached
                continue
            CALLS["ok"] += 1
            _log_call(logws, tool, "ok", started)
            return d
        CALLS["error"] += 1
        raise RuntimeError(f"astro {tool} failed validation: {out[:300]}")

    def _valid(self, tool, args, d):
        if tool == "tools/list":
            return isinstance(d, list) and bool(d)
        if not isinstance(d, (dict, list)):
            return False
        if tool == "search_app_store":
            return isinstance(d, dict) and "apps" in d and fold(d.get("keyword", "")) == fold(args["keyword"]) \
                and d.get("store", args["store"]) == args["store"]
        if tool == "get_app_keywords":
            return isinstance(d, dict) and "keywords" in d and all(k.get("store") == args["store"] for k in d["keywords"])
        if tool == "add_keywords":
            return isinstance(d, dict) and d.get("store") == args["store"] and "results" in d
        if tool == "extract_competitors_keywords":
            return isinstance(d, dict) and "keywords" in d and fold(d.get("keyword", args["keyword"])) == fold(args["keyword"])
        st = args.get("store")
        if tool in ("get_keyword_performance", "get_app_ratings", "get_keyword_suggestions"):
            return isinstance(d, list) and all(not st or x.get("store") == st for x in d if isinstance(x, dict))
        if tool == "get_most_searched_keywords":
            return isinstance(d, dict) and "keywords" in d and d.get("store") == st and d.get("page", 1) == args.get("page", 1)
        if tool == "list_apps":
            return isinstance(d, list)
        return True

    # -- freshness -------------------------------------------------------------
    def marker(self):
        """refreshed.json: {date, snapshot, status: refreshing|done}, written by --fresh."""
        p = os.path.join(self.dir, "refreshed.json")
        return json.load(open(p)) if os.path.exists(p) else None

    def data_date(self):
        """Day this cache was last measured: refreshed.json if the engine wrote one, else newest file date."""
        m = self.marker()
        if m:
            return m["date"], "refreshed.json"
        stamps = [os.path.getmtime(os.path.join(r, f)) for r, _, fs in os.walk(self.dir) for f in fs if f.endswith(".json")]
        if not stamps:
            return None, "empty"
        return datetime.date.fromtimestamp(max(stamps)).isoformat(), "file dates"

    def ping(self, attempts=2):
        """One locked, validated call. Returns the number of phrases Astro tracks for this app and store."""
        d = self.call("get_app_keywords", {"appId": self._app(), "store": self.store, "platform": self.platform},
                      attempts=attempts)
        return len(d["keywords"])

    def tools(self):
        """The server's own tool list (tools/list), through the lock."""
        return self.call("tools/list", {}, attempts=2)

    def refresh(self, phrases, force=False):
        """--fresh: re-measure into a staging folder; only once that worked, keep the old cache as a
        snapshot (history/<its data date>/<store>/) and swap the new one in.

        Astro closed or failing: nothing is moved, the cache stays usable offline. The old cache is
        moved, not copied, so the live cache never mixes old and new answers. While the marker says
        "refreshing" any later --fresh resumes (fetches what is missing), whatever the date; once the
        top 10s are complete it says "done", and a new --fresh within FRESH_GUARD_DAYS is refused so a
        second locale in the same store can't snapshot data that is already fresh.

        The marker also carries `baseline`: the first snapshot taken since the data the listings were
        decided on. Later refreshes carry it forward, so a `recheck.py --compare` still compares with decision-time
        data after a second refresh. The marker is written into the staging folder before the swap,
        and an interrupted swap is completed on the next run, so the snapshot link can't be lost.
        """
        today = datetime.date.today()
        live, stage = self.dir, self.dir + ".refresh"
        self._finish_swap(live, stage)
        m = self.marker()
        if m and m.get("status") == "refreshing":
            print(f"{self.store}: refresh started {m['date']} is unfinished: resuming (missing data only)")
            return self.measure(phrases)
        if m and not force:
            age = (today - datetime.date.fromisoformat(m.get("completed", m["date"]))).days
            if age < FRESH_GUARD_DAYS:
                raise SystemExit(f"{self.store}: refreshed {age} day(s) ago ({m['date']}). For another locale in this "
                                 "store run `serp` without --fresh (it fetches only what is missing); if only "
                                 "popularity was stale, run `measure --repop`. Use --force-fresh to snapshot again anyway.")
        try:
            n = self.ping()
        except RuntimeError as e:
            raise SystemExit(f"Astro did not answer for app {self.app_id} in {self.store} ({str(e)[:160]}). "
                             "Nothing was moved: the cache is unchanged and still works with --offline.")
        print(f"{self.store}: Astro answers ({n} tracked phrases); measuring into a staging folder")
        if os.path.exists(stage):
            shutil.rmtree(stage)  # a failed earlier measure; the live cache was never touched by it
        os.makedirs(os.path.join(stage, "serp"))
        old_pops = os.path.join(live, "pops.json")
        self.known_before = set(json.load(open(old_pops))) if os.path.exists(old_pops) else set()
        self.dir = stage
        try:
            pops = self.measure(phrases)
        except BaseException:
            self.dir = live
            shutil.rmtree(stage, ignore_errors=True)
            raise
        self.dir = live
        has_old = os.path.isdir(live) and any(f.endswith(".json") for _, _, fs in os.walk(live) for f in fs)
        dest, old_date = None, None
        if has_old:
            old_date = self.data_date()[0]
            dest = os.path.join(self.ws, "history", old_date, self.store)
            k = 2
            while os.path.exists(dest):  # never overwrite an earlier snapshot
                dest = os.path.join(self.ws, "history", f"{old_date}-{k}", self.store)
                k += 1
        rel = os.path.relpath(dest, self.ws) if dest else None
        if os.path.isdir(os.path.join(live, "real")):  # the last real ranks and ratings stay in use until `real` reads new ones
            shutil.copytree(os.path.join(live, "real"), os.path.join(stage, "real"))
        write_json(os.path.join(stage, "refreshed.json"),
                   {"date": today.isoformat(), "id": datetime.datetime.now().isoformat(timespec="seconds"),
                    "status": "refreshing", "previous_data_date": old_date,
                    "snapshot": rel, "baseline": (m or {}).get("baseline") or rel})
        if dest:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.move(live, dest)
            print(f"{self.store}: previous cache kept as {rel}")
        self._finish_swap(live, stage)
        self.mem = {}
        return pops

    def _finish_swap(self, live, stage):
        """Complete a swap a crash interrupted: staging holds a marker and the live cache is gone/empty."""
        if not os.path.exists(os.path.join(stage, "refreshed.json")):
            return
        if os.path.isdir(live) and any(f.endswith(".json") for _, _, fs in os.walk(live) for f in fs):
            return  # old cache still in place: the swap never started; refresh() redoes it
        if os.path.isdir(live):
            shutil.rmtree(live)  # an empty folder recreated at start-up
        os.rename(stage, live)

    def repop(self):
        """Re-read popularity only (after Astro updated its stored values), keeping top 10s and the snapshot.

        Allowed only on a cache that --fresh produced, so the decision-time data is already kept in history/.
        """
        m = self.marker()
        if not m:
            raise SystemExit("--repop works on a refreshed cache only: run --fresh first, so the data the listing was "
                             "decided on is kept as a snapshot.")
        path = os.path.join(self.dir, "pops.json")
        pops = json.load(open(path))
        d = self.call("get_app_keywords", {"appId": self._app(), "store": self.store, "platform": self.platform})
        for k in d["keywords"]:
            pops[fold(k["keyword"])] = [k["popularity"], k["difficulty"]]
        write_json(path, pops, indent=0, ensure_ascii=False)
        self.flag_suspects(pops, set())  # lifts the ones Astro has measured since
        m["pops_refreshed"] = datetime.date.today().isoformat()
        write_json(os.path.join(self.dir, "refreshed.json"), m)
        return pops

    def mark_done(self):
        """Returns True when this call completed a refresh (the moment a snapshot report is due)."""
        m = self.marker()
        if m and m.get("status") == "refreshing":
            m.update(status="done", completed=datetime.date.today().isoformat())
            write_json(os.path.join(self.dir, "refreshed.json"), m)
            print(f"{self.store}: refresh complete")
            return True
        return False

    # -- data ------------------------------------------------------------------
    def measure(self, phrases):
        path = os.path.join(self.dir, "pops.json")
        if self.offline:
            if not os.path.exists(path):
                raise CacheMiss(f"offline: no popularity cache at {path}")
            pops = json.load(open(path))
            todo = sorted({fold(p) for p in phrases} - set(pops))
            if todo and self.allow_missing:
                self.missing = todo
            elif todo:
                raise CacheMiss(f"offline: {len(todo)} phrase(s) not measured in {path}: " + ", ".join(todo[:20]))
            return pops
        import fcntl
        guard = open(path + ".lock", "a+")
        fcntl.flock(guard, fcntl.LOCK_EX)  # two locales can share a storefront (CA en/fr, US en/es)
        pops = json.load(open(path)) if os.path.exists(path) else {}
        todo = sorted({fold(p) for p in phrases} - set(pops))
        for i in range(0, len(todo), 100):
            self.call("add_keywords", {"appId": self._app(), "store": self.store, "keywords": todo[i:i + 100],
                                       "platform": self.platform})
        if todo:
            # * Astro finishes measuring new phrases late: read right after add_keywords, common phrases sat
            # at the floor (one budgeting app's US data: "budget tracker" 7, later 41). Wait, then read back.
            time.sleep(SETTLE_SECONDS)
        if todo or not pops:
            d = self.call("get_app_keywords", {"appId": self._app(), "store": self.store, "platform": self.platform})
            for k in d["keywords"]:
                pops[fold(k["keyword"])] = [k["popularity"], k["difficulty"]]
            write_json(path, pops, indent=0, ensure_ascii=False)
            # A refresh measures into an empty staging folder: only phrases the old cache never held are new.
            self.flag_suspects(pops, set(todo) - getattr(self, "known_before", set()))
        fcntl.flock(guard, fcntl.LOCK_UN)
        return pops

    def flag_suspects(self, pops, new):
        """New phrases still at the floor though they look common (difficulty 40+): probably not measured
        yet. In one budgeting app's US data, floor phrases with difficulty 40+ later jumped 52% of the time, against 18%
        below 40. Kept in suspects.json until a later read lifts them."""
        path = os.path.join(self.dir, "suspects.json")
        old = json.load(open(path)) if os.path.exists(path) else {}
        today = datetime.date.today().isoformat()
        for p in set(old) | new:
            v = pops.get(p)
            if not v or v[0] > FLOOR_SUSPECT:
                old.pop(p, None)
                continue
            if v[1] >= 40:
                old.setdefault(p, {"since": today})["popularity"] = v[0]
        if old or os.path.exists(path):
            write_json(path, old, ensure_ascii=False, indent=1)
        fresh = [p for p in old if p in new]
        if fresh:
            print(f"{self.store}: {len(fresh)} new phrase(s) read at popularity <= {FLOOR_SUSPECT} with difficulty 40+ "
                  f"(probably not measured yet), e.g. {', '.join(sorted(fresh)[:6])}. Run `measure --repop` again later "
                  "before deciding on them.", file=sys.stderr)

    def has_serp(self, phrase):
        path = os.path.join(self.dir, "serp", serp_file(phrase))
        if path not in self.mem:
            try:
                self.mem[path] = json.load(open(path)) if os.path.exists(path) else None
            except json.JSONDecodeError:
                self.mem[path] = None
        return bool(self.mem[path])

    def serp(self, phrase):
        path = os.path.join(self.dir, "serp", serp_file(phrase))
        if self.mem.get(path):
            return self.mem[path]
        cached = json.load(open(path)) if os.path.exists(path) else None
        if not cached:  # missing, or an empty list left by an old failed call
            if self.offline:
                raise CacheMiss(f"offline: no cached top 10 for {phrase!r} ({path})")
            d = self.call("search_app_store", {"keyword": phrase, "store": self.store, "limit": 10, "platform": self.platform})
            if "apps" not in d:
                raise RuntimeError(f"search_app_store gave no results list for {phrase!r}: {str(d)[:200]}")
            cached = d["apps"][:10]
            write_json(path, cached, ensure_ascii=False)
        self.mem[path] = cached
        return cached

    # -- real data, discovery (see references/astro.md for the answer shapes) -------------------
    def perf(self, phrase, app_id=None, days=90):
        """Our tracked rank for one phrase: the row of get_keyword_performance that is exactly this phrase,
        app, store and platform (the tool matches keywords partially, e.g. "[budget planner]")."""
        app = str(app_id or self._app())
        rows = self.call("get_keyword_performance", {"keyword": fold(phrase), "store": self.store, "appId": app,
                                                     "platform": self.platform, "includeHistory": True,
                                                     "includeStatistics": True, "daysBack": days})
        rows = [r for r in rows if fold(r.get("keyword", "")) == fold(phrase) and r.get("platform", self.platform) == self.platform]
        return rows[0] if rows else None

    def ratings(self, app_id=None):
        """[{appId, currentCount, currentRating, history: [{date, ratingCount, averageRating}] newest first, ...}];
        [] for a placeholder app or one Astro doesn't track."""
        rows = self.call("get_app_ratings", {"appId": str(app_id or self._app()), "store": self.store, "includeHistory": True})
        return rows[0] if rows else None

    def suggestions(self, app_id):
        """[{text, popularity, difficulty, appsCount}]; [] for a placeholder (pass a real or competitor id)."""
        return self.call("get_keyword_suggestions", {"appId": str(app_id), "store": self.store, "highPopularity": False})

    def most_searched(self, category=None, page=1, limit=100):
        args = {"store": self.store, "page": page, "limit": limit}
        if category:
            args["category"] = str(category)  # Apple genre id, e.g. "6015" Finance
        return self.call("get_most_searched_keywords", args)

    def extract(self, phrase):
        d = self.call("extract_competitors_keywords", {"appId": self._app(), "keyword": fold(phrase), "store": self.store,
                                                       "platform": self.platform})
        return [k["text"] for k in d.get("keywords", []) if k.get("text")]


# ----------------------------------------------------------------------------- model
def traffic(pop):
    """Relative search volume. Popularity is log-like; 5 is Astro's 'too small to measure' floor."""
    m = MODEL["traffic"]
    # Subtract the floor: popularity 5 means "too few searches to measure", so it is worth ~0.
    return 0.0 if pop <= m["floor"] else m["a"] * (math.exp(m["b"] * pop) - math.exp(m["b"] * m["floor"]))


def tap_share(rank):
    curve = MODEL["tap_share_by_rank"]
    return curve[rank - 1] if rank <= len(curve) else MODEL["tap_share_beyond"]


def is_open(serp):
    """An open keyword: its top 10's median app holds under open_keyword.max_median_ratings ratings. Apps that rank
    there have gathered very few ratings, a sign the search brings far fewer taps than its popularity suggests,
    wherever we would land in it. Marked ◇ in reports."""
    o = MODEL.get("open_keyword") or {}
    rc = [(a.get("ratingCount") or 0) for a in serp]
    return (statistics.median(rc) if rc else 0) < o.get("max_median_ratings", 100)


def open_value():
    """The share of its estimate an open keyword counts for (open_keyword.value; 1.0 in a model without it)."""
    return (MODEL.get("open_keyword") or {}).get("value", 1.0)


@contextlib.contextmanager
def open_value_as(v):
    """Score with open keywords at another share of their estimate: 1.0 = the full estimate, 0 = without them."""
    o = MODEL.setdefault("open_keyword", {})
    had, saved = "value" in o, o.get("value")
    o["value"] = v
    try:
        yield
    finally:
        if had:
            o["value"] = saved
        else:
            del o["value"]


def reach(serp, ratings):
    """(share of the phrase's taps we can win, our rank) if we slot above every top-10 app with fewer ratings than
    we hold. An open keyword (is_open) counts at open_value() of its share: its demand is unproven."""
    rank = 1 + sum(1 for a in serp if (a.get("ratingCount") or 0) >= max(ratings, 1))
    share = tap_share(rank)
    return (share * open_value() if is_open(serp) else share), rank


REL = {"H": 1.0, "M": 0.5, "L": 0.15, "X": 0.0}


def fixed_score(taps):
    """The score the owner reads: one fixed 0-100 scale from estimated taps a day, never relative to the other
    options in a report, so it compares across dates and markets. Every 10 points is twice the taps:
    1 -> 0, 2 -> 10, 32 -> 50, 236 -> 79, about 1,000 or more -> 100."""
    if taps is None or taps < 1:
        return 0
    return min(100, round(10 * math.log2(taps)))


def gain_pct(cand, base):
    """Percent more (or fewer) taps a day than `base`, averaged over the same scenarios: the geometric mean of
    cand/base, minus 1, 1 decimal. Scenarios where `base` is 0 are skipped; None when every one is (not comparable)."""
    pairs = [(c, b) for c, b in zip(cand, base) if b > 0]
    if not pairs:
        return None
    if any(c <= 0 for c, _ in pairs):
        return -100.0
    return round(100 * (math.exp(sum(math.log(c / b) for c, b in pairs) / len(pairs)) - 1), 1)


def find_listings(workspace):
    p = os.path.join(workspace, "listings.json")
    return json.load(open(p)) if os.path.exists(p) else {}


def resolve_app_id(cli, market, workspace):
    """--app-id, then the market file's app_id, then listings.json (app_store_id after launch, else astro_app_id)."""
    if cli:
        return str(cli)
    if market.get("app_id"):
        return str(market["app_id"])
    L = find_listings(workspace)
    return str(L.get("app_store_id") or L.get("astro_app_id") or "") or None


def read_overrides(path, store):
    """Hand-corrected popularity values, e.g. phrases Astro stored wrongly: {store: {phrase: [pop, diff, note]}}.

    Applied in memory after every load (snapshot and current alike); the cache keeps Astro's raw answers.
    Keyed by store, so a correction for one storefront can never leak into another.
    """
    if not path or not os.path.exists(path):
        return {}
    d = json.load(open(path))
    if d and not all(isinstance(v, dict) for k, v in d.items() if not k.startswith("_")):
        raise SystemExit(f"{path}: overrides must be keyed by store, e.g. {{\"kr\": {{\"가계부\": [84, 37, \"why\"]}}}}")
    return {fold(k): list(v[:2]) for k, v in d.get(store, {}).items()}


def listing_horizons(workspace, store):
    """Real rating counts for this storefront from listings.json (after launch), or None."""
    H = (find_listings(workspace).get("rating_horizons") or {}).get(store)
    if isinstance(H, dict):
        H = {k: v for k, v in H.items() if not k.startswith("_")}
    return dict(H) if isinstance(H, dict) and H else None


class Market:
    def __init__(self, path, workspace=None, offline=False, app_id=None, cache_dir=None, fresh=False, overrides=None,
                 allow_missing=False, force_fresh=False, repop=False, platform="iphone"):
        self.path = path
        self.m = json.load(open(path))
        self.ws = os.path.abspath(workspace or os.path.dirname(os.path.abspath(path)))
        self.m["stopwords"] = sorted({fold(w) for w in self.m["stopwords"]})  # compare like tokens: folded
        self.astro = Astro(self.m["store"], self.ws, resolve_app_id(app_id, self.m, self.ws), offline, cache_dir,
                           allow_missing, platform or self.m.get("platform", "iphone"))
        if fresh:
            if offline:
                raise SystemExit("--fresh needs Astro: it re-measures everything. Drop --offline.")
            self.pops = self.astro.refresh(self.all_phrases(), force=force_fresh)
        elif repop:
            if offline:
                raise SystemExit("--repop needs Astro. Drop --offline.")
            self.astro._finish_swap(self.astro.dir, self.astro.dir + ".refresh")
            self.pops = self.astro.repop()
        else:
            if not offline:  # a crash mid-swap left the new cache in staging: finish it before anything else
                self.astro._finish_swap(self.astro.dir, self.astro.dir + ".refresh")
            self.pops = self.astro.measure(self.all_phrases())
        ov = read_overrides(overrides or os.path.join(self.ws, "pop_overrides.json"), self.m["store"])
        self.overridden = sorted(ov)
        self.not_in_snapshot = set()  # snapshot loads only: targets whose top 10 that snapshot never fetched
        if ov:
            self.pops = dict(self.pops)
            self.pops.update(ov)

    def all_phrases(self):
        return set(self.m["relevance"]) | {p for ps in self.m.get("seeds", {}).values() for p in ps}

    def targets(self):
        """Relevant phrases above the market's popularity bar: the ones worth ranking for."""
        bar = self.m.get("min_popularity", MODEL["min_popularity"])
        out = []
        for p, r in self.m["relevance"].items():
            pop = self.pops.get(fold(p), [5, 0])[0]
            if REL.get(r, 0) > 0 and pop > bar:
                out.append(p)
        if self.astro.allow_missing:  # a snapshot can't score a phrase it never fetched a top 10 for
            keep = [p for p in out if self.astro.has_serp(p)]
            self.not_in_snapshot |= set(out) - set(keep)
            out = keep
        return out

    def phrase_value(self, p, ratings):
        pop, diff = self.pops.get(fold(p), [5, 0])
        serp = self.astro.serp(p)
        rch, rank = reach(serp, ratings)
        return traffic(pop) * rch * REL[self.m["relevance"][p]], pop, diff, rank, serp

    def score(self, title, subtitle, kw, ratings=None, detail=False):
        ratings = self.m["horizon_ratings"] if ratings is None else ratings
        fields = {"title": 0.0, "subtitle": 0.0, "cross": 0.0}
        rows = []
        for p in self.targets():
            w = where(title, subtitle, kw, p, self.m)
            if not w:
                continue
            v, pop, diff, rank, serp = self.phrase_value(p, ratings)
            v *= MODEL["field_weight"][w]
            fields[w] += v
            if detail:
                rc = [(a.get("ratingCount") or 0) for a in serp]
                rows.append(dict(phrase=p, field=w, pop=pop, diff=diff, rel=self.m["relevance"][p],
                                 median=int(statistics.median(rc)) if rc else 0,
                                 weak=sum(r < 1000 for r in rc), rank=rank, value=round(v, 2)))
        total = sum(fields.values())
        return (total, fields, sorted(rows, key=lambda r: -r["value"])) if detail else (total, fields)

    def ideal(self, ratings=None):
        ratings = self.m["horizon_ratings"] if ratings is None else ratings
        if not self.targets():  # every score is a share of this total
            bar = self.m.get("min_popularity", MODEL["min_popularity"])
            if self.astro.allow_missing and self.not_in_snapshot:
                raise NoTargets(f"{self.astro.dir} holds no top 10 for any of today's target phrases, so it can't be "
                                "compared: pass another --snapshot, or run without --compare.")
            raise NoTargets(f"{self.m['store']}: no target phrase in {os.path.basename(self.path)}: no phrase tagged H, M "
                            f"or L reads above popularity {bar} in {self.astro.dir}. Astro measures new phrases late: "
                            "let it update and run `measure --repop`, or check the tags.")
        return sum(self.phrase_value(p, ratings)[0] for p in self.targets())


# ----------------------------------------------------------------------------- lint
def lint(mkt, title, subtitle, kw):
    """Hard store-rule breaches: a set with any of these can't ship and drops out of every ranking.

    Limits, brand placement, spaces, words repeated from title/subtitle, exact repeats inside the field,
    English singular/plural twins (Apple matches English plurals, so the second form indexes nothing),
    stop words, banned brands and "free". Softer points are in advice().
    """
    lim, lang, issues = mkt["limits"], mkt["lang"], []
    for name, val in (("title", title), ("subtitle", subtitle), ("keywords", kw)):
        if len(val) > lim[name]:
            issues.append(f"{name} is {len(val)} chars (limit {lim[name]})")
    if mkt["brand"].lower() not in title.lower():
        issues.append("brand missing from title")
    vis = mkt.get("title_visible")
    if vis and mkt["brand"].lower() not in title[:vis].lower():
        issues.append(f"brand falls outside the first {vis} visible characters")
    words = [w for w in kw.split(",") if w]
    if " " in kw.replace(", ", ","):
        issues.append("spaces inside the keyword field")
    seen = set(tokens(title, lang)) | set(tokens(subtitle, lang))
    dup = [w for w in words if set(tokens(w, lang)) & seen]
    if dup:
        issues.append(f"keyword field repeats title/subtitle words: {dup}")
    twins = [f"{x}/{y}" for i, x in enumerate(words) for y in words[i + 1:]
             if fold(x) == fold(y) or (lang == "en" and tokens(x, lang) == tokens(y, lang))]
    if lang == "en":  # s/es pairs the folding leaves apart (tomato/tomatoes); never a singular like "news"
        twins += [f"{x}/{y}" for x, y in plural_pairs(words, lang) if f"{x}/{y}" not in twins]
    if twins:
        issues.append(f"keyword field repeats a word{' or its English plural' if lang == 'en' else ''}: {twins}")
    stop = [w for w in words if fold(w) in set(mkt["stopwords"])]
    if stop:
        issues.append(f"stop words in keyword field: {stop}")
    # Whole words only ("free" must not flag "carefree", "planta" not "plantas"), in all three fields, the keyword
    # field split on its commas too. Japanese and Chinese have no word spaces: there a banned term matches anywhere.
    text = fold(f"{title} {subtitle} {kw.replace(',', ' ')}")
    joined = " ".join(re.findall(r"[\w']+", text))

    def hit(term):
        t = " ".join(re.findall(r"[\w']+", fold(term)))
        if not t:
            return False
        return t.replace(" ", "") in text.replace(" ", "") if lang in CJK else f" {t} " in f" {joined} "
    banned = [b for b in mkt["banned"] if hit(b)]
    if banned:
        issues.append(f"banned terms (competitor brands / 'free'): {banned}")
    return issues


def plural_pairs(words, lang=None):
    """Pairs that differ only by an s/es ending (diario/diarios, goal/goals). In English a singular that only
    looks plural is no twin (new/news), as in en_stem."""
    out = []
    for i, x in enumerate(words):
        for y in words[i + 1:]:
            fx, fy = fold(x), fold(y)
            if lang == "en" and {fx, fy} & EN_NOT_PLURAL:
                continue
            if fx != fy and (fy in (fx + "s", fx + "es") or fx in (fy + "s", fy + "es")):
                out.append((x, y))
    return out


def floor_words(mk, title, subtitle):
    """Visible words (title, subtitle) that every relevant measured phrase holding them puts at the popularity
    floor: niche words with no measured search for the app's intent (an audience word whose popular
    phrases mean another kind of app, tagged X). Only phrases tagged H, M or L count;
    brand, stop words and the category name are skipped; a word no such phrase holds is not judged.
    Not for Japanese/Chinese (no word split)."""
    lang = mk.m["lang"]
    if lang in CJK:
        return []
    bar = mk.m.get("min_popularity", MODEL["min_popularity"])
    if not hasattr(mk, "_word_pops"):
        idx = {}
        for p, r in mk.m["relevance"].items():
            v = mk.pops.get(fold(p))
            if REL.get(r, 0) > 0 and v:
                for w in set(tokens(p, lang)):
                    idx.setdefault(w, []).append(v[0])
        mk._word_pops = idx
    skip = (set(tokens(mk.m["brand"], lang)) | set(mk.m["stopwords"])
            | set(tokens(" ".join(mk.m.get("category_words", [])), lang)))
    out = []
    for w in dict.fromkeys(tokens(f"{title} {subtitle}", lang)):
        pops = mk._word_pops.get(w)
        if w not in skip and pops and max(pops) <= bar:
            out.append(f"{w} ({len(pops)} phrase{'s' if len(pops) > 1 else ''} measured)")
    return out


def advice(mk, title, subtitle, kw):
    """Advisory notes, never a disqualifier.

    Outside English the engine scores singular and plural as separate words (Apple documents no
    folding there), so a pair is fine when each form earns measured value; the note names any form
    that earns nothing. Also flags words the category name already supplies.
    """
    m, lang, notes = mk.m, mk.m["lang"], []
    words = [w for w in kw.split(",") if w]
    cat = set(tokens(" ".join(m.get("category_words", [])), lang))
    catdup = [w for w in words if set(tokens(w, lang)) & cat]
    if catdup:
        notes.append(f"repeats the category name, which Apple indexes already: {catdup}")
    floor = floor_words(mk, title, subtitle)
    if floor:
        notes.append(f"visible word(s) whose every relevant measured phrase sits at the popularity floor, so they earn "
                     f"no search here (an angle for screenshots instead): {floor}")
    if lang != "en":
        full = mk.score(title, subtitle, kw)[0]
        idle = []
        for x, y in plural_pairs(words):
            for w in (x, y):
                if mk.score(title, subtitle, ",".join(v for v in words if v != w))[0] >= full - 1e-9:
                    idle.append(w)
        if idle:
            notes.append(f"singular/plural form that earns no measured value here (both forms count separately in "
                         f"'{lang}'; drop it or keep it for unmeasured searches): {sorted(set(idle))}")
    return notes


# ----------------------------------------------------------------------------- optimizer
def cap(p):
    return " ".join(w[:1].upper() + w[1:] for w in p.split())


def greedy_kw(mk, title, subtitle, limit):
    """Fill the keyword field by taps gained per character.

    Candidates are single words AND the full set of words a target phrase is still missing, so a
    phrase that needs two new words at once ("expense" + "tracker") can still be added.
    """
    lang, stop = mk.m["lang"], set(mk.m["stopwords"])
    used = set(tokens(title, lang)) | set(tokens(subtitle, lang)) | set(tokens(" ".join(mk.m.get("category_words", [])), lang))
    words_of = lambda p: [w for w in fold(p).split() if w not in stop and not set(tokens(w, lang)) & used]
    singles = {w for p in mk.targets() for w in words_of(p)}
    bundles = {tuple(sorted(set(words_of(p)))) for p in mk.targets() if len(set(words_of(p))) > 1}
    cands = [(w,) for w in singles] + list(bundles)
    chosen = []
    base = mk.score(title, subtitle, "")[0]
    en = lang == "en"
    while True:
        best = None
        for c in cands:
            add = [w for w in c if w not in chosen]
            if not add:
                continue
            if en and plural_pairs(chosen + add, lang) != plural_pairs(chosen, lang):
                continue  # an English s/es twin of a chosen word: lint would reject the field
            cand = chosen + add
            if len(",".join(cand)) > limit:
                continue
            gain = (mk.score(title, subtitle, ",".join(cand))[0] - base) / (len(",".join(add)) + 1)
            if gain > 1e-9 and (best is None or gain > best[0]):
                best = (gain, add)
        if not best:
            return ",".join(chosen)
        chosen += best[1]
        base = mk.score(title, subtitle, ",".join(chosen))[0]


def pad_kw(mk, title, subtitle, kw, limit):
    """Spend leftover characters on words from relevant phrases too small to measure (popularity 5).

    Popularity 5 means 'unmeasured', not zero, so these words are free upside. They are unscored.
    """
    lang, stop = mk.m["lang"], set(mk.m["stopwords"])
    used = set(tokens(f"{title} {subtitle} {kw}", lang)) | set(tokens(" ".join(mk.m.get("category_words", [])), lang))
    floor = [p for p, r in mk.m["relevance"].items() if r in ("H", "M") and mk.pops.get(fold(p), [5])[0] <= MODEL["traffic"]["floor"]]
    floor.sort(key=lambda p: (mk.m["relevance"][p] != "H", len(p)))
    chosen = [w for w in kw.split(",") if w]
    extra = []
    for p in floor:
        for w in fold(p).split():
            if w in stop or set(tokens(w, lang)) & used or w in chosen + extra:
                continue
            if any(fold(b) == w for b in mk.m["banned"]) or mk.m["relevance"].get(w) == "X":
                continue  # never a brand, never a word whose own search intent is wrong
            if lang == "en" and plural_pairs(chosen + extra + [w], lang) != plural_pairs(chosen + extra, lang):
                continue  # English s/es twin of a word already in the field
            if len(",".join(chosen + extra + [w])) <= limit:
                extra.append(w)
                used |= set(tokens(w, lang))
    return ",".join(chosen + extra), extra


def optimize(mk, top_n=40):
    m, lim, lang = mk.m, mk.m["limits"], mk.m["lang"]
    brand, vis = m["brand"], m.get("title_visible") or lim["title"]
    phr = sorted(mk.targets(), key=lambda p: -mk.phrase_value(p, m["horizon_ratings"])[0])[:MODEL["optimizer_phrases"]]
    multi = [p for p in phr if len(p.split()) >= 2] or phr
    # A word appended to a title must itself be a High/Medium-relevance target (reads naturally, earns its place).
    words = sorted({fold(p) for p in mk.targets() if len(fold(p).split()) == 1 and m["relevance"][p] in ("H", "M")} - set(m["stopwords"]))
    tpl = m["title_templates"]
    titles = set()
    for a in multi:
        for t in tpl:
            if "{W}" in t:
                for w in words:
                    if w not in fold(a).split():
                        titles.add(t.format(A=cap(a), W=cap(w), B=brand))
            else:
                titles.add(t.format(A=cap(a), B=brand))
    titles = {t for t in titles if len(t) <= lim["title"] and brand in t[:vis]}
    subs = set()
    for a in phr:
        subs.add(cap(a))
        for b in phr:
            if a != b and not set(tokens(a, lang)) & set(tokens(b, lang)):
                for sep in m["subtitle_separators"]:
                    subs.add(cap(a) + sep + cap(b))
    subs = {s for s in subs if len(s) <= lim["subtitle"]}
    pairs = []
    for t in titles:
        tt = set(tokens(t, lang))
        for s in subs:
            if tt & set(tokens(s, lang)):
                continue
            pairs.append((mk.score(t, s, "")[0], t, s))
    pairs.sort(reverse=True)
    sets = []
    for _, t, s in pairs[:top_n]:
        kw, pad = pad_kw(mk, t, s, greedy_kw(mk, t, s, lim["keywords"]), lim["keywords"])
        total, f = mk.score(t, s, kw)
        sets.append(dict(title=t, subtitle=s, keywords=kw, unscored=pad, total=total, fields=f))
    sets.sort(key=lambda x: -x["total"])
    stop, seen, uniq = set(m["stopwords"]), set(), []
    for x in sets:
        key = (tuple(w for w in tokens(x["title"], lang) if w not in stop),
               frozenset(w for w in tokens(x["subtitle"], lang) if w not in stop))
        if key not in seen:
            seen.add(key)
            uniq.append(x)
    return uniq, len(titles), len(subs)


def normalise(sets, ideal):
    best = {k: max(s["fields"][k] for s in sets) or 1 for k in ("title", "subtitle", "cross")}
    top = max(s["total"] for s in sets) or 1
    for s in sets:
        s["scores"] = {
            "title": round(100 * s["fields"]["title"] / best["title"]),
            "subtitle": round(100 * s["fields"]["subtitle"] / best["subtitle"]),
            "keywords": round(100 * s["fields"]["cross"] / best["cross"]),
            "overall": round(100 * s["total"] / top),
            "coverage_pct": round(100 * s["total"] / ideal, 1),
        }
    return sets


# ----------------------------------------------------------------------------- report
def report(mk, sets, extra, out=None):
    """Scorecard Markdown. Written to `out` when given, otherwise printed in full."""
    m = mk.m
    H = horizons(mk)
    L = [f"# ASO scorecard — {m['store'].upper()} ({m['lang']})", "",
         f"Primary horizon: {m['brand']} holds **{m['horizon_ratings']} ratings** here (horizons: {H}). Ranked by **Robust** = mean score across {len(H)} horizons x {len(ALT_WEIGHTS)} field-weight assumptions. "
         f"Target phrases: {len(mk.targets())} relevant phrases above popularity {m.get('min_popularity', MODEL['min_popularity'])}.", "",
         "Field scores are 0-100 against the best value any searched set reaches in that field. "
         "Taps/day = estimated daily search taps (impressions from popularity x tap share at our estimated rank x relevance x field weight). "
         f"Score = the fixed scale the report shows, from taps/day at {primary_horizon(mk)}: every 10 points is twice the taps.", "",
         "| # | Title | Subtitle | Title | Subtitle | Keywords | Overall | Robust | Coverage | Score | " + " | ".join(f"Taps/day {h}" for h in H) + " |",
         "|---|---|---|---|---|---|---|---|---|---|" + "---|" * len(H)]
    for i, s in enumerate(sets, 1):
        sc = s["scores"]
        L.append(f"| {s.get('label', i)} | {s['title']} | {s['subtitle']} | {sc['title']} | {sc['subtitle']} | {sc['keywords']} | {sc['overall']} | **{sc['robust']}** | {sc['coverage_pct']}% | "
                 f"{fixed_score(s['horizon_taps'][primary_horizon(mk)])} | "
                 + " | ".join(f"{s['horizon_taps'][h]:.0f}" for h in H) + " |")
    L += ["", "Keyword fields:", ""]
    for i, s in enumerate(sets, 1):
        L.append(f"- **{s.get('label', i)}** `{s['keywords']}` ({len(s['keywords'])})" + ("" if not s.get("lint") else f" — lint: {'; '.join(s['lint'])}")
                 + ("" if not s.get("advice") else f" — note: {'; '.join(s['advice'])}"))
    best = sets[0]
    _, _, rows = mk.score(best["title"], best["subtitle"], best["keywords"], detail=True)
    L += ["", f"## Where the value comes from — {best.get('label', 1)}", "",
          "| Phrase | Field | Pop | Diff | Top-10 median ratings | Apps <1k | Our est. rank | Rel | Value |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows[:25]:
        L.append(f"| {r['phrase']} | {r['field']} | {r['pop']} | {r['diff']} | {r['median']:,} | {r['weak']} | {r['rank'] if r['rank'] <= 10 else '>10'} | {r['rel']} | {r['value']} |")
    L += ["", "## Robustness — rank of each set under other field-weight assumptions", "",
          "| Weights (title/subtitle/assembled) | " + " | ".join(str(s.get("label", i)) for i, s in enumerate(sets, 1)) + " |",
          "|---|" + "---|" * len(sets)]
    for fw, ranks in sensitivity(mk, sets):
        L.append(f"| {fw['title']}/{fw['subtitle']}/{fw['cross']} | " + " | ".join(f"#{r}" for r in ranks) + " |")
    L += ["", extra, "", f"Data: {mk.astro.dir} (measured {mk.astro.data_date()[0]}). Model: {MODEL.get('_path')}."]
    if out:
        write_text(out, "\n".join(L))
        print("\n".join(L[:20]))
    else:
        print("\n".join(L))


ALT_WEIGHTS = [{"title": 1.0, "subtitle": 0.6, "cross": 0.3}, {"title": 1.0, "subtitle": 0.8, "cross": 0.5},
               {"title": 1.0, "subtitle": 0.4, "cross": 0.2}, {"title": 1.0, "subtitle": 1.0, "cross": 1.0}]


def robustness(mk, sets):
    """Mean normalised total across every horizon x field-weight scenario (0-100)."""
    saved_w = dict(MODEL["field_weight"])
    acc, n = [0.0] * len(sets), 0
    try:
        for fw in ALT_WEIGHTS:
            MODEL["field_weight"].update(fw)
            for r in horizons(mk).values():
                totals = [mk.score(s["title"], s["subtitle"], s["keywords"], ratings=r)[0] for s in sets]
                top = max(totals) or 1
                acc = [a + t / top for a, t in zip(acc, totals)]
                n += 1
    finally:
        MODEL["field_weight"].update(saved_w)
    for s, a in zip(sets, acc):
        s["scores"]["robust"] = round(100 * a / n)


def scenario_totals(mk, title, subtitle, kw):
    """Taps a day of one set under every rating horizon x field-weight scenario (the 12 Robust averages over), in a
    fixed order, so two sets' lists compare scenario by scenario (gain_pct)."""
    saved_w = dict(MODEL["field_weight"])
    out = []
    try:
        for fw in ALT_WEIGHTS:
            MODEL["field_weight"].update(fw)
            out += [mk.score(title, subtitle, kw, ratings=r)[0] for r in horizons(mk).values()]
    finally:
        MODEL["field_weight"].update(saved_w)
    return out


def horizons(mk):
    """Ratings we expect to hold at each horizon, scaled to this storefront's size.

    After launch, `rating_horizons` in the market file (or --horizons) replaces the assumption with
    real counts, e.g. {"now": 140, "6 months": 600, "12 months": 2000}; those are used as given.
    """
    if mk.m.get("rating_horizons"):
        return {h: max(1, int(r)) for h, r in mk.m["rating_horizons"].items()}
    f = mk.m.get("market_scale", 1.0)
    return {h: max(1, round(r * f)) for h, r in MODEL["horizons"].items()}


def primary_horizon(mk):
    """The horizon single-number scores use: 'now' after launch, else '6 months', else the first."""
    H = horizons(mk)
    for k in (mk.m.get("primary_horizon"), "now", "6 months"):
        if k and k in H:
            return k
    return next(iter(H))


def sensitivity(mk, sets):
    saved = dict(MODEL["field_weight"])
    try:
        for fw in ALT_WEIGHTS:
            MODEL["field_weight"].update(fw)
            totals = [mk.score(s["title"], s["subtitle"], s["keywords"])[0] for s in sets]
            order = sorted(range(len(sets)), key=lambda i: -totals[i])
            ranks = [order.index(i) + 1 for i in range(len(sets))]
            yield fw, ranks
    finally:  # also when the caller stops reading early
        MODEL["field_weight"].update(saved)


def parse_set(s):
    label, t, st, kw = s.split("|")
    return label, t, st, kw


def parse_horizons(s):
    return {k.strip(): int(v) for k, v in (x.split("=") for x in s.split(",") if x.strip())}


def add_common_args(ap):
    ap.add_argument("--workspace", help="workspace folder (default: the market file's folder)")
    ap.add_argument("--offline", action="store_true", help="never call Astro; a cache miss is an error")
    ap.add_argument("--app-id", help="Astro app id (placeholder app before launch, real App Store ID after)")
    ap.add_argument("--model", help="model.json to use (default: workspace model.json, else bundled)")
    ap.add_argument("--overrides", help="popularity overrides JSON (default: <workspace>/pop_overrides.json)")
    ap.add_argument("--horizons", help="real rating counts after launch, e.g. 'now=140,6 months=600,12 months=2000'")
    ap.add_argument("--platform", choices=PLATFORMS, help="Astro platform of the tracked app (default iphone, or the market file's 'platform')")


def real_dir(mk):
    return os.path.join(mk.astro.dir, "real")


def load_real(mk, name):
    p = os.path.join(real_dir(mk), name)
    return json.load(open(p)) if os.path.exists(p) else None


def real_horizons(mk):
    """After launch: rating horizons from Astro's real rating counts (cache/<store>/real/ratings.json).

    now = today's count; 6 and 12 months = projected from the growth over the last up-to-90 days of
    history when it spans 14+ days, else the model's assumption (never below today's count).
    Returns (horizons, how) or (None, None)."""
    r = load_real(mk, "ratings.json")
    row = (r or {}).get("app")
    if not row or not row.get("currentCount"):
        return None, None
    now = int(row["currentCount"])
    hist = sorted(row.get("history") or [], key=lambda h: h["date"])
    end = datetime.datetime.fromisoformat(hist[-1]["date"].replace("Z", "+00:00")) if hist else None
    pts = [h for h in hist if end and (end - datetime.datetime.fromisoformat(h["date"].replace("Z", "+00:00"))).days <= 90]
    if len(pts) >= 2:
        d0 = datetime.datetime.fromisoformat(pts[0]["date"].replace("Z", "+00:00"))
        span = (end - d0).days
        if span >= 14:
            rate = max(0.0, (pts[-1]["ratingCount"] - pts[0]["ratingCount"]) / span)
            return ({"now": max(1, now), "6 months": max(1, round(now + rate * 182)), "12 months": max(1, round(now + rate * 365))},
                    f"real ratings from Astro ({now} now), projected at {rate:.1f}/day from the last {span} days")
    f = mk.m.get("market_scale", 1.0)
    model = {h: max(1, round(v * f)) for h, v in MODEL["horizons"].items()}
    return ({"now": max(1, now), "6 months": max(now, model["6 months"]), "12 months": max(now, model["12 months"])},
            f"real ratings from Astro ({now} now); too little history to project, model horizons used ahead")


def apply_horizons(mk, ws, cli=None, listings_path=None):
    """Rating horizons, in this order: explicit (--horizons, or rating_horizons in the market file), real ratings
    fetched from Astro (`real`, after launch), listings.json rating_horizons, the model's assumption."""
    if cli:
        mk.m["rating_horizons"], mk.m["horizons_source"] = parse_horizons(cli), "--horizons"
    elif mk.m.get("rating_horizons"):
        mk.m["horizons_source"] = "market file"
    else:
        H, how = real_horizons(mk)
        L = listing_horizons(listings_path or ws, mk.m["store"])
        if H:
            mk.m["rating_horizons"], mk.m["horizons_source"] = H, how
        elif L:
            mk.m["rating_horizons"], mk.m["horizons_source"] = L, "listings.json rating_horizons"
        else:
            mk.m["horizons_source"] = ("model assumption (no real ratings fetched yet: run `real`)" if is_launched(mk)
                                       else "model assumption (before launch)")
    mk.m["horizon_ratings"] = horizons(mk)[primary_horizon(mk)]


def open_market(path, a, **kw):
    ws = os.path.abspath(a.workspace or os.path.dirname(os.path.abspath(path)))
    load_model(model_path(ws, a.model))
    mk = Market(path, ws, offline=a.offline, app_id=a.app_id, overrides=a.overrides,
                platform=getattr(a, "platform", None), **kw)
    apply_horizons(mk, ws, a.horizons)
    return mk


def scored_sets(mk, given, found=()):
    """Given + found sets -> normalised, horizon taps, Robust, sorted (the scorecard ranking)."""
    sets = list(given) + list(found)
    sets = normalise(sets, mk.ideal())
    for x in sets:
        x["horizon_taps"] = {h: mk.score(x["title"], x["subtitle"], x["keywords"], ratings=r)[0] for h, r in horizons(mk).items()}
    robustness(mk, sets)
    sets.sort(key=lambda s: (-s["scores"]["robust"], -s["total"]))
    robustness(mk, sets)
    # A set that breaks a store rule stays visible with its lint line but ranks after every clean set.
    sets.sort(key=lambda s: (bool(s.get("lint")), -s["scores"]["robust"], -s["total"]))
    return sets


# ----------------------------------------------------------------------------- discovery, real data, annotate
def discover_path(mk):
    return os.path.join(mk.ws, "discover", f"{mk.m['store']}_{mk.m.get('locale', mk.m['lang'])}.json")


def load_discover(mk):
    p = discover_path(mk)
    return json.load(open(p)) if os.path.exists(p) else None


def leaders(mk, n=3, top=3):
    """App ids most often in the top `top` of this market's best target phrases (cached top 10s)."""
    count = {}
    best = sorted(mk.targets(), key=lambda p: -mk.phrase_value(p, mk.m["horizon_ratings"])[0])[:15]
    for p in best:
        for app in mk.astro.serp(p)[:top]:
            if app.get("appStoreId"):
                k = str(app["appStoreId"])
                c = count.setdefault(k, [0, app.get("name", "")])
                c[0] += 1
    return sorted(count.items(), key=lambda kv: -kv[1][0])[:n]


def related(mk, phrase):
    """Shares a real word (not a stop word) with a relevant tagged phrase and contains no banned brand."""
    lang, stop = mk.m["lang"], set(mk.m["stopwords"])
    if not hasattr(mk, "_vocab"):
        mk._vocab = {w for p, r in mk.m["relevance"].items() if r != "X" for w in tokens(p, lang)} - stop
        mk._banned = {fold(b) for b in mk.m["banned"]}
    t = fold(phrase)
    if t in mk._banned or any(b in t.split() or (" " in b and b in t) for b in mk._banned):
        return False
    return bool(set(tokens(t, lang)) & mk._vocab)


def is_launched(mk):
    """A real App Store id (placeholders are small numbers Astro assigns, e.g. 100)."""
    return bool(mk.astro.app_id) and str(mk.astro.app_id).isdigit() and len(str(mk.astro.app_id)) >= 6


# Very common function words of other languages: a phrase holding one is probably not in this store's
# language. A flag, not a filter: loanwords and brand names make it unreliable to drop on this alone.
OTHER_LANG_WORDS = {"en": {"the", "and", "for", "with", "my", "your"}, "de": {"und", "der", "die", "das", "mit", "fur"},
                    "fr": {"et", "le", "la", "les", "des", "du", "pour", "avec"}, "es": {"y", "el", "los", "las", "para", "con", "del"},
                    "it": {"e", "il", "di", "per", "con", "della"}, "nl": {"en", "het", "voor", "met", "van"},
                    "pt": {"e", "o", "os", "para", "com", "do", "da"}}
LATIN_LANGS = {"en", "de", "fr", "es", "it", "nl", "pt", "sv", "da", "no", "fi", "pl", "cs", "tr", "ro", "hu"}


def script_ok(text, lang):
    """False for text in the wrong script or mis-encoded for this language (reliable to drop): non-Latin
    letters in a Latin-script store, or a Turkish dotless ı outside Turkish ("bıll organizer")."""
    for ch in text:
        if not ch.isalpha():
            continue
        if lang in LATIN_LANGS:
            if "LATIN" not in unicodedata.name(ch, "") or (ch == "ı" and lang != "tr"):
                return False
            if lang == "en" and not ch.isascii():
                return False
    return True


def phrase_flags(mk, t, names):
    """Advisory flags for a discovered phrase: likely a brand (an app name in our cached top 10s) or
    another language (holds another language's function word)."""
    flags = []
    related(mk, t)  # builds mk._vocab
    if t in names and set(tokens(t, mk.m["lang"])) - mk._vocab - set(mk.m["stopwords"]):
        flags.append("likely brand")  # an app's name, with a word none of our tagged phrases use
    words = set(t.split())
    own = set(mk.m["stopwords"])
    other = [lg for lg, ws in OTHER_LANG_WORDS.items() if lg != mk.m["lang"] and (words & ws) - own]
    if other:
        flags.append(f"other language? ({', '.join(other)})")
    return flags


def app_names(mk):
    """Folded app names (the part before ' - ' / ':') from every cached top 10 of this market."""
    names = set()
    d = os.path.join(mk.astro.dir, "serp")
    for f in (os.listdir(d) if os.path.isdir(d) else []):
        try:
            for app in json.load(open(os.path.join(d, f))):
                n = fold(re.split(r"\s[-–—:|]\s|:", app.get("name", ""))[0]).strip()
                if n:
                    names.add(n)
        except (json.JSONDecodeError, OSError):
            pass
    return names


def discover(mk, a):
    """New phrase ideas next to competitor titles and extraction: Astro's most-searched list for the
    store and category, and its suggestions for our app (after launch) and the leading competitors.
    They are measured through add_keywords like every phrase, then wait in `untagged` for a tag.

    Dropped (reliable): wrong script or mis-encoded text, already tagged, banned, below --min-pop,
    unrelated to the tags (most-searched; --all keeps them). Flagged (judgement): likely brands and
    other-language phrases. Tag a phrase only when its own top 10 supports it; the rest stay ideas."""
    cat = mk.m.get("category_id")
    if not cat and not a.no_most_searched:
        raise SystemExit("discover: the market file has no \"category_id\" (Apple genre id of the app's category, "
                         "e.g. \"6015\" for Finance), so Astro's most-searched list can't be read. Add it, or pass "
                         "--no-most-searched to use only the suggestions.")
    rel = {fold(p) for p in mk.m["relevance"]}
    banned = {fold(b) for b in mk.m["banned"]}
    lang = mk.m["lang"]
    found, per, dropped = {}, {}, {"wrong script or mis-encoded": 0}
    names = app_names(mk)

    def keep(rows, source, filt=True):
        """The source's most popular related, untagged phrases above the floor, at most --per-source."""
        rows = [(fold(k.get("text", "")), k.get("popularity") or 0) for k in rows]
        ok = []
        for t, p in rows:
            if not t or t in rel or t in banned or p < a.min_pop or (filt and not related(mk, t)):
                continue
            if not script_ok(t, lang):
                dropped["wrong script or mis-encoded"] += 1
                continue
            ok.append((t, p))
        n = 0
        for t, p in sorted(ok, key=lambda x: -x[1])[:a.per_source]:
            if t not in found:
                found[t] = {"source": source, "popularity": p, "flags": phrase_flags(mk, t, names)}
                n += 1
        per[source] = per.get(source, 0) + n
    if cat and not a.no_most_searched:
        rows, label = [], f"most searched ({cat})"
        for page in range(1, a.pages + 1):
            d = mk.astro.most_searched(cat, page)
            rows += d.get("keywords", [])
            label = f"most searched ({d.get('category', cat)})"
            if page >= d.get("totalPages", 1):
                break
        keep(rows, label, filt=not a.all)
    ids = ([(str(mk.astro.app_id), "our app")] if is_launched(mk) else []) + \
          [(k, f"suggested from {v[1]}") for k, v in leaders(mk, a.competitors)]
    for app_id, label in ids:
        keep(mk.astro.suggestions(app_id), label)
    already = {t for t in found if t in mk.pops}  # tracked in Astro before (e.g. by another project on this app)
    mk.astro.measure(found)
    os.makedirs(os.path.dirname(discover_path(mk)), exist_ok=True)
    old = (load_discover(mk) or {}).get("phrases", {})
    old.update(found)
    write_json(discover_path(mk), {"date": datetime.date.today().isoformat(), "phrases": old}, ensure_ascii=False, indent=1)
    for t, v in sorted(found.items(), key=lambda kv: -(kv[1].get("popularity") or 0)):
        fl = f" [{'; '.join(v['flags'])}]" if v["flags"] else ""
        print(f"{v.get('popularity') or '':>3}  {t}   ({v['source']}){fl}")
    print("\nBy source: " + "; ".join(f"{s_}: {n}" for s_, n in per.items()) +
          f". Dropped: {dropped['wrong script or mis-encoded']} wrong-script or mis-encoded.")
    print(f"{len(found)} phrases found: {len(found) - len(already)} newly added to Astro's tracking, {len(already)} already "
          f"tracked. {sum(1 for v in found.values() if v['flags'])} flagged (likely brand / other language).")
    print("Tag a phrase only when its own top 10 supports it (`serp`, then the market file); leave the rest as untagged ideas.")


def fetch_real(mk, a):
    """Real data from Astro into cache/<store>/real/: our ratings and per-phrase ranks (after launch),
    and the rating history of tracked competitors that lead our phrases (any time)."""
    out = real_dir(mk)
    comp = {}
    tracked = {str(x.get("appId")) for x in mk.astro.call("list_apps", {})}
    for app_id, (n, name) in leaders(mk, a.competitors):
        if app_id in tracked:
            row = mk.astro.ratings(app_id)
            if row:
                comp[app_id] = dict(row, leads=n)
        else:
            comp[app_id] = {"app": name, "leads": n, "tracked": False}
    os.makedirs(out, exist_ok=True)
    today = datetime.date.today().isoformat()
    write_json(os.path.join(out, "competitors.json"), {"date": today, "apps": comp}, ensure_ascii=False, indent=1)
    tracked_n = sum(1 for v in comp.values() if v.get("history"))
    if not is_launched(mk):
        print(f"competitors: {len(comp)} leaders ({tracked_n} tracked in Astro). Our ranks and ratings: skipped (placeholder app).")
        return
    # Launched: ranks always (a small store can sit at 0 ratings for weeks and still rank); ratings only above 0,
    # so the horizons fall back to the model instead of a zero count.
    perf = {}
    for p in mk.targets():
        row = mk.astro.perf(p)
        if row:
            perf[fold(p)] = row
    old = load_real(mk, "perf.json") or {}
    if old.get("date") == today:  # another listing of this store (fr-CA after en-CA) read its own phrases today
        perf = dict(old.get("rows", {}), **perf)
    write_json(os.path.join(out, "perf.json"), {"date": today, "rows": perf}, ensure_ascii=False, indent=1)
    ours = mk.astro.ratings()
    count = (ours or {}).get("currentCount") or 0
    if count > 0:
        write_json(os.path.join(out, "ratings.json"), {"date": today, "app": ours}, ensure_ascii=False, indent=1)
    print(f"real data: ranks for {len(perf)} of {len(mk.targets())} target phrases; "
          + (f"{count} ratings" if count else "no ratings in this store yet (horizons stay the model's)")
          + f"; {len(comp)} competitor leaders ({tracked_n} tracked)")


def annotate(mk, a):
    """Write the decision into Astro so its app shows it: tag the live listing's phrases and, with
    --notes, note each phrase's relevance tag. Dry run (reads only) unless --confirmed."""
    if a.live:
        t, s, k = a.live.split("|")
    else:
        e = find_listings(mk.ws).get("listings", {}).get(mk.m.get("locale", mk.m["lang"]), {})
        if not e.get("title"):
            sys.exit("no live listing: pass --live or fill listings.json")
        t, s, k = e["title"], e["subtitle"], e["keywords"]
    tag = a.tag or f"{mk.m['brand']} live"
    rows = mk.astro.call("get_app_keywords", {"appId": mk.astro._app(), "store": mk.m["store"],
                                              "platform": mk.astro.platform})["keywords"]
    have = {fold(x["keyword"]): set(x.get("tags") or []) for x in rows}
    notes = {fold(x["keyword"]): x.get("note") or "" for x in rows}
    tags = mk.astro.call("manage_tag", {"action": "list"})
    exists = tag in {t.get("name") for t in tags if isinstance(t, dict)}  # [{name, color, keywordsCount}]
    plan = [] if exists else [("manage_tag", {"action": "create", "name": tag, "color": "green"})]
    for p in mk.targets():
        w = where(t, s, k, p, mk.m)
        if not w or fold(p) not in have:
            continue
        base = {"keyword": fold(p), "store": mk.m["store"], "appId": mk.astro._app(), "platform": mk.astro.platform}
        if tag not in have[fold(p)]:
            plan.append(("set_keyword_tag", dict(base, tag=tag, action="add")))
        if a.notes:
            plan.append(("set_keyword_note", dict(base, note=f"relevance {mk.m['relevance'][p]} · {w} · aso-listing "
                                                                 f"{datetime.date.today().isoformat()}")))
    replaced = 0
    for tool, args in plan:
        old = notes.get(args.get("keyword"), "") if tool == "set_keyword_note" else ""
        replaced += bool(old)
        print(f"{'WRITE' if a.confirmed else 'would'} {tool} {json.dumps(args, ensure_ascii=False)}"
              + (f"\n      replacing the existing note: {old!r}" if old else ""))
    if replaced:
        print(f"! {replaced} existing note(s) would be replaced (set_keyword_note overwrites). Say so when asking for the yes.")
    if not a.confirmed:
        print(f"\n{len(plan)} write call(s) planned, none made. Show this to the user; rerun with --confirmed only after their yes.")
        return
    for tool, args in plan:
        mk.astro.call(tool, args, attempts=1)
    print(f"{len(plan)} write call(s) made.")


def singles(mk, a):
    """Every single-word target with the apps of its own top 10, so its tag is judged on what that search
    shows, not on the phrases it came from (single words often lead to unrelated apps)."""
    lang = mk.m["lang"]
    rows = [p for p in mk.targets() if len(tokens(p, lang)) == 1 and lang not in CJK]
    if not rows:
        print("No single-word targets.")
        return
    print(f"| Word | Tag | Pop | Top 10 (name — subtitle) |\n|---|---|---|---|")
    for p in sorted(rows, key=lambda q: -mk.pops.get(fold(q), [5])[0]):
        apps = "; ".join(f"{x.get('name', '?')}" + (f" — {x['subtitle']}" if x.get("subtitle") else "")
                         for x in mk.astro.serp(p)[:10])
        print(f"| {p} | {mk.m['relevance'][p]} | {mk.pops.get(fold(p), [5])[0]} | {apps.replace('|', '/')} |")
    print(f"\n{len(rows)} single-word target(s). A tag stands only if most of its top 10 serves the app's intent; "
          "otherwise retag it in the market file (L or X).")


def scale(mk, a):
    """market_scale = median of (ratings here / ratings in the US) over benchmark apps: by default the apps seen
    most often in the top 10s of this app's H-tagged phrases (same category, same intent: never another app's
    or another category's figure), or the ids given with --apps. US counts come from --ref (a US market file's
    cache) or, without it, from one US search per app (read-only Astro calls)."""
    if mk.m["store"] == "us":
        print("us is the reference store: market_scale 1.0")
        return

    def seen(market, rels):
        apps, freq = {}, {}
        for p in market.targets():
            if market.m["relevance"][p] not in rels:
                continue
            for x in market.astro.serp(p):
                if x.get("appStoreId") and x.get("ratingCount"):
                    k = str(x["appStoreId"])
                    apps[k] = (x.get("name", "?"), int(x["ratingCount"]))
                    freq[k] = freq.get(k, 0) + 1
        return apps, freq
    here, freq = seen(mk, {"H"} if not a.apps else set(REL))
    pick = a.apps.split(",") if a.apps else sorted(freq, key=lambda k: (-freq[k], -here[k][1]))  # ties: bigger app here
    us = {}
    if a.ref:
        ref = Market(a.ref, mk.ws, offline=True, allow_missing=True)
        us = {k: v[1] for k, v in seen(ref, set(REL))[0].items()}
    elif mk.astro.offline:
        sys.exit("scale --offline needs --ref <US market file> (its cached top 10s give the US rating counts).")
    rows = []
    look = None if a.ref else Astro("us", mk.ws, platform=mk.astro.platform)
    for k in pick:
        if len(rows) >= a.benchmarks:
            break
        if k not in here:
            continue
        if look and k not in us:
            name = re.split(r"\s[-–—:|]\s|:", here[k][0])[0]
            for x in look.call("search_app_store", {"keyword": name, "store": "us", "limit": 10,
                                                    "platform": mk.astro.platform}).get("apps", []):
                if str(x.get("appStoreId")) == k and x.get("ratingCount"):
                    us[k] = int(x["ratingCount"])
        if us.get(k, 0) >= 100:
            rows.append((here[k][0], freq.get(k, 0), here[k][1], us[k]))
    print(f"| App | In top 10s | Ratings {mk.m['store']} | Ratings us | Ratio |\n|---|---|---|---|---|")
    for name, n, h, u in rows:
        print(f"| {name} | {n} | {h:,} | {u:,} | {h / u:.3f} |")
    if len(rows) < 3:
        sys.exit(f"\nOnly {len(rows)} benchmark app(s) found in both stores with 100+ US ratings: too few for a scale. "
                 "Leave market_scale at 1.0 and list it under 'assumptions to confirm', or name apps with --apps.")
    s = round(statistics.median(h / u for _, _, h, u in rows), 3)
    r = sorted(h / u for _, _, h, u in rows)
    wide = r[-1] / max(r[0], 1e-9) > 5
    print(f"\nmarket_scale = {s} (median of {len(rows)} apps; range {r[0]:.3f}–{r[-1]:.3f}"
          + ("; wide: say in the report that this market's rating horizons are rough" if wide else "") + ")")
    if a.write:
        m = json.load(open(mk.path))
        m["market_scale"] = s
        m["market_scale_source"] = (f"{datetime.date.today().isoformat()}: median ratings ratio vs us of "
                                    + ", ".join(r[0] for r in rows))
        write_json(mk.path, m, ensure_ascii=False, indent=1)
        print(f"written to {os.path.basename(mk.path)}")
    else:
        print("Rerun with --write to set it in the market file.")


def auto_recheck(mk, a):
    """After a store's refresh completes: fetch what the store's other listings still miss, read the real data
    (competitors; after launch our ranks and ratings), then recheck every listing in listings.json that this
    store serves, side by side, and rebuild the report page for all markets. Each recheck writes its dated
    report (rechecks/<date>/) on that data alone, without --compare: one report per date, each independent;
    report.py prints the overview and the page's path."""
    L = find_listings(mk.ws).get("listings") or {}
    store, jobs = mk.m["store"], []
    for loc, e in L.items():
        for mf in e.get("market_files") or []:
            p = os.path.join(mk.ws, mf)
            if os.path.exists(p) and json.load(open(p)).get("store") == store:
                jobs.append((p, loc))
                break
    if not jobs:
        print(f"{store}: no listing in listings.json uses this store, so no recheck runs "
              "(listings.py import builds listings.json).")
        return
    common = sum(([f, v] for f, v in (("--workspace", mk.ws), ("--app-id", mk.astro.app_id), ("--model", a.model),
                                       ("--overrides", a.overrides), ("--horizons", a.horizons),
                                       ("--platform", a.platform)) if v), [])
    for p, loc in jobs:
        if os.path.abspath(p) != os.path.abspath(mk.path):  # e.g. fr-CA after en-CA: its own phrases' top 10s
            print(f"{store}: fetching what {os.path.basename(p)} still misses")
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "serp", p, "--no-report"] + common)
            if r.returncode:
                print(f"{store}: {os.path.basename(p)} could not be completed; its recheck is skipped", file=sys.stderr)
                jobs = [j for j in jobs if j[0] != p]
    for p, loc in jobs:  # real data first, so each report has today's ranks, ratings and competitor growth
        print(f"{store}: reading real data for {os.path.basename(p)}")
        if subprocess.run([sys.executable, os.path.abspath(__file__), "real", p] + common).returncode:
            print(f"{store}: `real` failed for {os.path.basename(p)}; its report uses the real data read before this "
                  "refresh, if there was any", file=sys.stderr)
    # The rechecks read cached data only, so they run side by side (Astro calls above never do).
    print(f"{store}: rechecking {', '.join(loc for _, loc in jobs)} (a few minutes)")
    # A listing judged only by what it adds to another (rule B) also needs the sets built for that pairing.
    extra = lambda loc: ["--pair-search"] if (L[loc].get("cross") or {}).get("rule") == "B" else []
    runs = [(loc, subprocess.Popen([sys.executable, os.path.join(HERE, "recheck.py"), p, "--locale", loc, "--offline"]
                                   + extra(loc) + common, stdout=subprocess.DEVNULL)) for p, loc in jobs]
    for loc, r in runs:
        if r.wait():
            print(f"{store}: the recheck of {loc} failed; rerun `recheck.py` for it to see why", file=sys.stderr)
    subprocess.run([sys.executable, os.path.join(HERE, "report.py"), mk.ws])  # the page for all markets


def astro_cli(argv):
    """`aso_engine.py astro <tool> '<json>'`: one Astro call through the engine's lock, printed as JSON.

    Read-only tools run freely. Write tools need --confirmed, which an agent passes only after the user
    said yes in chat to that exact call. remove_keywords is refused.
    """
    ap = argparse.ArgumentParser(prog="aso_engine.py astro", description=astro_cli.__doc__.split("\n\n")[0])
    ap.add_argument("tool", help="tool name, or tools/list")
    ap.add_argument("args", nargs="?", default="{}", help="JSON arguments")
    ap.add_argument("--confirmed", action="store_true", help="write tool, after the user's explicit yes")
    ap.add_argument("--workspace", help="workspace whose astro-calls.log records the call (default ~/.cache/aso-listing)")
    a = ap.parse_args(argv)
    args = json.loads(a.args)
    if a.tool in FORBIDDEN_TOOLS:
        sys.exit(f"{a.tool} is destructive and never run by this skill; the user can do it in the Astro app.")
    write = a.tool in WRITE_TOOLS and not (a.tool == "manage_tag" and args.get("action") == "list")
    if a.tool not in READ_TOOLS | WRITE_TOOLS | {"tools/list"}:
        sys.exit(f"unknown tool {a.tool!r}: check `aso_engine.py astro tools/list` (the server's list wins over the docs)")
    if write and not a.confirmed:
        sys.exit(f"{a.tool} changes the user's Astro data: ask for an explicit yes in chat, then rerun with --confirmed.")
    # No workspace here: the call log goes to ~/.cache/aso-listing/ (never the current directory, e.g. a repo).
    astro = Astro("-", a.workspace or os.path.dirname(LOCK), offline=True)  # offline at init: creates no folders
    astro.offline = False
    try:
        d = astro.call(a.tool, args, attempts=1 if write else 3)  # never retry a write: it could run twice
    except RuntimeError as e:
        sys.exit(str(e))
    print(json.dumps(d, ensure_ascii=False, indent=1))


def main():
    if sys.argv[1:2] == ["astro"]:
        return astro_cli(sys.argv[2:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["ping", "measure", "serp", "expand", "discover", "real", "annotate", "untagged", "singles",
                                    "scale", "optimize", "score"],
                    help="(also: `astro <tool> '<json>'` for one locked call)")
    ap.add_argument("market")
    ap.add_argument("--set", action="append", default=[], help="label|title|subtitle|keywords (score/optimize)")
    ap.add_argument("--ratings", type=int, help="score at this rating count instead of the primary horizon")
    ap.add_argument("--fresh", action="store_true", help="recheck: re-measure, then keep the old cache as a dated snapshot")
    ap.add_argument("--force-fresh", action="store_true", help="--fresh even though this store was refreshed recently")
    ap.add_argument("--repop", action="store_true", help="measure: re-read popularity only into a refreshed cache (no snapshot)")
    ap.add_argument("--out", help="folder for the scorecard (optimize default: workspace; score: print only)")
    ap.add_argument("--top", type=int, default=12, help="optimizer sets shown (default 12)")
    ap.add_argument("--pages", type=int, default=2, help="discover: pages of most-searched keywords (100 each)")
    ap.add_argument("--competitors", type=int, default=3, help="discover/real: competitor apps to read (top-3 leaders)")
    ap.add_argument("--all", action="store_true", help="discover: keep most-searched phrases sharing no word with your tags")
    ap.add_argument("--min-pop", type=int, default=15, help="discover: lowest popularity worth measuring (default 15)")
    ap.add_argument("--per-source", type=int, default=40, help="discover: most phrases kept per source (default 40)")
    ap.add_argument("--no-most-searched", action="store_true", help="discover: skip the most-searched list (no category_id)")
    ap.add_argument("--live", help="annotate: title|subtitle|keywords (default: listings.json)")
    ap.add_argument("--tag", help="annotate: Astro tag for the live listing's phrases (default '<brand> live')")
    ap.add_argument("--notes", action="store_true", help="annotate: also write each phrase's relevance tag as an Astro note")
    ap.add_argument("--confirmed", action="store_true", help="annotate: write to Astro (only after the user's yes)")
    ap.add_argument("--no-report", action="store_true",
                    help="serp: don't recheck the store's listings when this run completes a refresh")
    ap.add_argument("--ref", help="scale: a US market file whose cached top 10s give the US rating counts (no Astro call)")
    ap.add_argument("--benchmarks", type=int, default=5, help="scale: most apps used for the median (default 5)")
    ap.add_argument("--apps", help="scale: comma-separated App Store ids of the benchmark apps (default: picked from H phrases)")
    ap.add_argument("--write", action="store_true", help="scale: set market_scale in the market file")
    add_common_args(ap)
    a = ap.parse_args()
    if a.offline and a.cmd in ("expand", "ping", "discover", "real", "annotate"):
        sys.exit(f"{a.cmd} needs Astro: drop --offline.")
    if a.cmd == "ping":  # through the lock, before anything is measured or moved
        m = json.load(open(a.market))
        ws = os.path.abspath(a.workspace or os.path.dirname(os.path.abspath(a.market)))
        astro = Astro(m["store"], ws, resolve_app_id(a.app_id, m, ws), offline=True,
                      platform=a.platform or m.get("platform", "iphone"))  # offline at init: creates no folders
        astro.offline = False
        try:
            names = astro.tools()
            print(f"Astro server tools ({len(names)}): {', '.join(names)}")
            gone = sorted((READ_TOOLS | WRITE_TOOLS) - set(names))
            new = sorted(set(names) - READ_TOOLS - WRITE_TOOLS - FORBIDDEN_TOOLS)
            if gone:
                print(f"! tools this skill uses that the server no longer lists: {gone}")
            if new:
                print(f"tools this skill doesn't know yet: {new}")
            print(f"Astro answers: {astro.ping()} phrases tracked for app {astro.app_id} in {m['store']} ({astro.platform})")
        except AstroToolError as e:
            sys.exit(f"{e}\nIf the app is not found: `aso_engine.py astro list_apps` shows the numeric ids Astro knows.")
        except RuntimeError as e:
            sys.exit(f"Astro did not answer ({str(e)[:160]}). Is the app open with its MCP server on? "
                     "(`lsof -i :8089` shows whether the port is listening)")
        return
    try:
        if a.repop and a.cmd != "measure":
            sys.exit("--repop goes with the measure command.")
        mk = open_market(a.market, a, fresh=a.fresh or a.force_fresh, force_fresh=a.force_fresh, repop=a.repop)
        if a.ratings is not None:
            mk.m["horizon_ratings"] = a.ratings
        run(mk, a)
    except CacheMiss as e:
        sys.exit(str(e) + "\nOpen Astro and rerun without --offline to fetch it.")
    except NoTargets as e:
        sys.exit(str(e))


def run(mk, a):
    if a.cmd == "measure":
        print(f"{len(mk.pops)} phrases measured in {mk.m['store']}")
    elif a.cmd == "serp":
        for p in mk.targets():
            mk.astro.serp(p)
        print(f"top-10 cached for {len(mk.targets())} target phrases")
        if mk.astro.mark_done() and not a.no_report:
            auto_recheck(mk, a)
    elif a.cmd == "singles":
        singles(mk, a)
    elif a.cmd == "scale":
        scale(mk, a)
    elif a.cmd == "expand":
        found = set()
        for p in mk.targets():
            for app in mk.astro.serp(p):
                for field in (app.get("name", ""), app.get("subtitle", "")):
                    for chunk in re.split(r"[-–—|:,&·•()]", field):
                        c = " ".join(fold(chunk).split())
                        if 1 <= len(c.split()) <= 3 and c not in mk.m["relevance"]:
                            found.add(c)
        # Astro's extraction costs up to ~15 s a call and every market shares one lock, so it runs only
        # on the most-searched targets; competitor titles above still cover every target.
        top = sorted(mk.targets(), key=lambda q: -mk.pops.get(fold(q), [5])[0])[:MODEL.get("extract_top", 15)]
        for p in top:
            try:
                found |= {fold(x) for x in mk.astro.extract(p)}
            except RuntimeError:
                pass
        mk.astro.measure(found)
        print(json.dumps(sorted(found), ensure_ascii=False))
    elif a.cmd == "discover":
        discover(mk, a)
    elif a.cmd == "real":
        fetch_real(mk, a)
    elif a.cmd == "annotate":
        annotate(mk, a)
    elif a.cmd == "untagged":
        bar = mk.m.get("min_popularity", MODEL["min_popularity"])
        known = {fold(p) for p in mk.m["relevance"]}
        rows = sorted(((v[0], v[1], k) for k, v in mk.pops.items() if v[0] > bar and k not in known), reverse=True)
        src = (load_discover(mk) or {}).get("phrases", {})
        for pop, diff, k in rows:
            print(f"{pop:>3} {diff:>3}  {k}" + (f"   ({src[k]['source']})" if k in src else ""))
    elif a.cmd in ("optimize", "score"):
        given = []
        for s in a.set:
            label, t, st, kw = parse_set(s)
            total, f = mk.score(t, st, kw)
            given.append(dict(label=label, title=t, subtitle=st, keywords=kw, total=total, fields=f, lint=lint(mk.m, t, st, kw),
                              advice=advice(mk, t, st, kw)))
        if not given and a.cmd == "score":
            sys.exit("score needs at least one --set 'label|title|subtitle|keywords'")
        found, extra = [], ""
        if a.cmd == "optimize":
            found, nt, ns = optimize(mk)
            for s in found:
                s["lint"] = lint(mk.m, s["title"], s["subtitle"], s["keywords"])
            found = found[:a.top]
            for s in found:
                s["advice"] = advice(mk, s["title"], s["subtitle"], s["keywords"])
            extra = f"Searched {nt} titles × {ns} subtitles; keyword fields filled greedily by value per character."
        sets = scored_sets(mk, given, found)
        out_dir = a.out or (mk.ws if a.cmd == "optimize" else None)
        if not out_dir:
            report(mk, sets, extra)
            return
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, f"scorecard_{mk.m['store']}_{mk.m.get('locale', mk.m['lang'])}.md")
        report(mk, sets, extra, out)
        write_json(out[:-3] + ".json", sets, ensure_ascii=False, indent=1, default=str)
        print(f"\nwritten: {out}")


if __name__ == "__main__":
    main()
