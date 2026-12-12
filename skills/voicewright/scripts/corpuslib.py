"""Shared helpers for attest.py and exemplars.py (stdlib only).

The corpora live in ONE shared cache per Mac, used by every product (fetched once by corpus_fetch.py):
  $VOICEWRIGHT_CORPORA or ~/.cache/voicewright/corpora/<lang>/
    top_sentences.csv     orgtre/top-open-subtitles-sentences: 10k most common subtitle sentences, counts (light)
    fw_full.txt           hermitdave FrequencyWords 2018 word counts (light)
    tubelex.tsv.xz        TUBELEX (YouTube) word frequencies, es/en/id/ja/zh only (light)
    opensubtitles.txt     deduped hash-sample of OPUS OpenSubtitles v2018, one sentence per line (deep, ~0.5 GB)
    kenlm.bi.idx / kenlm.tri.idx  presence index of the TUBELEX KenLM model (deep, es/en/id/ja/zh only)
Every file is optional: a missing one makes its check report "n/a" instead of failing.
"""
import csv
import hashlib
import json
import lzma
import mmap
import multiprocessing as mp
import os
import re
import sys
import unicodedata

CORPORA = os.environ.get('VOICEWRIGHT_CORPORA') or os.path.expanduser('~/.cache/voicewright/corpora')


def lang_dir(lang):
    return os.path.join(CORPORA, lang)

TOKEN_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
_findall = TOKEN_RE.findall


def norm_text(s):
    """Lowercase, NFC, curly quotes to straight. Used for all input text."""
    s = unicodedata.normalize('NFC', s)
    return s.replace('’', "'").replace('‘', "'").replace('ʼ', "'").replace('`', "'").replace('´', "'").lower()


def tokenize(s):
    """Words only: punctuation (incl. inverted marks, curly quotes) and emoji dropped, accents kept,
    inner apostrophes kept (don't)."""
    return _findall(norm_text(s))


def tokenize_kenlm(s):
    """TUBELEX KenLM splits contractions (don't -> don t)."""
    return _findall(norm_text(s).replace("'", ' '))


_SENT_END = re.compile(r'[.!?…;]+(?=\s|$)|\n+')


def segments(s):
    """Token lists per sentence-like segment. N-grams never cross a sentence end (. ! ? ... ;),
    but may cross commas, dashes and quotes, as they do in the corpus lines."""
    return [t for t in (tokenize(part) for part in _SENT_END.split(s)) if t]


def seg_ngrams(segs, n):
    out = []
    for t in segs:
        out.extend(ngrams(t, n))
    return out


def ngrams(toks, n):
    return [' '.join(toks[i:i + n]) for i in range(len(toks) - n + 1)]


def corpus_path(lang):
    return os.path.join(lang_dir(lang), 'opensubtitles.txt')


def sentence_file(lang):
    """The sentence file exemplars come from: the deep subtitle sample when present, else the light
    file corpus_fetch.py writes (top subtitle sentences + Tatoeba), else None."""
    for name in ('opensubtitles.txt', 'light_sentences.txt'):
        p = os.path.join(lang_dir(lang), name)
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p
    return None


# ---------- parallel scan of the subtitle sample ----------

_G = {}


def _init(need_by_len, starts_by_len):
    _G['need'] = need_by_len
    _G['starts'] = starts_by_len


def _chunk_text(path, start, end):
    with open(path, 'rb') as f:
        if start > 0:
            f.seek(start - 1)
            f.readline()
        else:
            f.seek(0)
        pos = f.tell()
        if pos >= end:
            return ''
        data = f.read(end - pos)
        data += f.readline()
    return data.decode('utf-8', 'replace')


def _count_chunk(args):
    path, start, end = args
    need = _G['need']
    starts = _G['starts']
    lens = sorted(need)
    counts = {L: {} for L in lens}
    text = _chunk_text(path, start, end)
    nlines = 0
    findall = _findall
    for line in text.split('\n'):
        if not line:
            continue
        nlines += 1
        low = line.lower()
        if '’' in low or '‘' in low:
            low = low.replace('’', "'").replace('‘', "'")
        toks = findall(low)
        n = len(toks)
        for L in lens:
            if n < L:
                continue
            st = starts[L]
            nd = need[L]
            c = counts[L]
            for i in range(n - L + 1):
                if toks[i] in st:
                    g = ' '.join(toks[i:i + L])
                    if g in nd:
                        c[g] = c.get(g, 0) + 1
    return counts, nlines


def make_ranges(path, workers, per=48 * 1024 * 1024):
    size = os.path.getsize(path)
    nchunks = max(workers * 2, size // per + 1)
    step = size // nchunks + 1
    return [(path, i * step, min(size, (i + 1) * step)) for i in range(nchunks) if i * step < size]


def scan_counts(lang, need_by_len, workers=None):
    """need_by_len: {L: set(ngram strings)}. Returns ({L: {ngram: count}}, n_lines). One pass over the file."""
    path = corpus_path(lang)
    if not os.path.exists(path):
        sys.stderr.write(f'note: no subtitle sample at {path}; counts are n/a (run corpus_fetch.py --deep)\n')
        return {L: {} for L in need_by_len}, 0
    need_by_len = {L: set(v) for L, v in need_by_len.items() if v}
    if not need_by_len:
        return {}, 0
    starts = {L: {g.split(' ', 1)[0] for g in v} for L, v in need_by_len.items()}
    workers = workers or max(1, (os.cpu_count() or 4) - 1)
    ranges = make_ranges(path, workers)
    total = {L: {} for L in need_by_len}
    nlines = 0
    ctx = mp.get_context('fork')
    with ctx.Pool(workers, initializer=_init, initargs=(need_by_len, starts)) as pool:
        for counts, nl in pool.imap_unordered(_count_chunk, ranges):
            nlines += nl
            for L, d in counts.items():
                t = total[L]
                for g, c in d.items():
                    t[g] = t.get(g, 0) + c
    return total, nlines


def corpus_lines(lang):
    """Line count of the sample (cached in a sidecar file)."""
    path = corpus_path(lang)
    meta = path + '.meta.json'
    if os.path.exists(meta):
        try:
            with open(meta) as f:
                m = json.load(f)
            if m.get('size') == os.path.getsize(path):
                return m['lines']
        except Exception:
            pass
    n = 0
    with open(path, 'rb') as f:
        while True:
            b = f.read(1 << 24)
            if not b:
                break
            n += b.count(b'\n')
    with open(meta, 'w') as f:
        json.dump({'size': os.path.getsize(path), 'lines': n}, f)
    return n


# ---------- TUBELEX KenLM presence index ----------

class IdxFile:
    def __init__(self, path):
        self.ok = os.path.exists(path) and os.path.getsize(path) > 0
        if self.ok:
            self.f = open(path, 'rb')
            self.mm = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
            self.n = len(self.mm) // 6

    def lookup(self, ngram):
        """Returns quantised log10 prob byte (0..255, higher = likelier) or None if absent."""
        if not self.ok:
            return None
        key = hashlib.blake2b(ngram.encode('utf-8'), digest_size=5).digest()
        mm = self.mm
        lo, hi = 0, self.n
        while lo < hi:
            mid = (lo + hi) // 2
            rec = mm[mid * 6:mid * 6 + 6]
            k = rec[:5]
            if k < key:
                lo = mid + 1
            elif k > key:
                hi = mid
            else:
                return rec[5]
        return None


_idx_cache = {}


def kenlm_lookup(lang, ngram_str):
    """ngram_str is a space-joined n-gram in KenLM tokenisation. n=2 or 3 only; else returns False (n/a)."""
    n = ngram_str.count(' ') + 1
    if n not in (2, 3):
        return 'n/a'
    key = (lang, n)
    if key not in _idx_cache:
        _idx_cache[key] = IdxFile(os.path.join(lang_dir(lang), f'kenlm.{"bi" if n == 2 else "tri"}.idx'))
    ix = _idx_cache[key]
    if not ix.ok:
        return 'n/a'
    return ix.lookup(ngram_str)


# ---------- small word / sentence lists ----------

_fw_cache = {}


def fw_counts(lang):
    """hermitdave FrequencyWords full list: {word: count}."""
    if lang not in _fw_cache:
        d = {}
        p = os.path.join(lang_dir(lang), 'fw_full.txt')
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                for line in f:
                    parts = line.rstrip('\n').split(' ')
                    if len(parts) == 2 and parts[1].isdigit():
                        d[parts[0]] = int(parts[1])
        _fw_cache[lang] = d
    return _fw_cache[lang]


_tl_cache = {}


def tubelex_counts(lang):
    if lang not in _tl_cache:
        d = {}
        p = os.path.join(lang_dir(lang), 'tubelex.tsv.xz')
        if os.path.exists(p):
            with lzma.open(p, 'rt', encoding='utf-8') as f:
                next(f, None)
                for line in f:
                    parts = line.split('\t')
                    if len(parts) > 2 and parts[1].isdigit() and parts[0] != '[TOTAL]':
                        d[parts[0]] = int(parts[1])
        _tl_cache[lang] = d
    return _tl_cache[lang]


_top_cache = {}


def top_sentences(lang):
    """orgtre top-open-subtitles-sentences: list of (tokens_tuple, count)."""
    if lang not in _top_cache:
        out = []
        p = os.path.join(lang_dir(lang), 'top_sentences.csv')
        if os.path.exists(p):
            with open(p, encoding='utf-8', newline='') as f:
                r = csv.reader(f)
                next(r, None)
                for row in r:
                    if len(row) >= 2 and row[1].isdigit():
                        out.append((tuple(tokenize(row[0])), int(row[1])))
        _top_cache[lang] = out
    return _top_cache[lang]


def top_sentence_counts(lang, need_by_len):
    """Sum of orgtre sentence counts for sentences containing each needed n-gram.
    Returns {ngram: (sum_count, n_sentences)}."""
    res = {}
    need_all = set()
    for v in need_by_len.values():
        need_all |= set(v)
    lens = sorted(need_by_len)
    for toks, cnt in top_sentences(lang):
        seen = set()
        for L in lens:
            for g in ngrams(list(toks), L):
                if g in need_all and g not in seen:
                    seen.add(g)
                    s, k = res.get(g, (0, 0))
                    res[g] = (s + cnt, k + 1)
    return res


def read_jsonl(path):
    out = []
    with (sys.stdin if path == '-' else open(path, encoding='utf-8')) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out
