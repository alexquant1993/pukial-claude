#!/usr/bin/env python3
"""exemplars.py: real subtitle sentences that contain a phrase.

Subtitles are film dialogue: lines with a character's name in them are skipped. They are the fallback; a
writer sees real messages first (the bank's tweet and forum quotes, writer_pack.py), then these.

Single phrase:
  python3 -I exemplars.py --lang es --phrase "te luciste" --n 8
  prints up to N distinct corpus sentences (3-15 words), second-person ones first.

Batch:
  python3 -I exemplars.py --batch IN.jsonl -o OUT.jsonl --n 8 [--lang es]
  IN objects: {key, phrases:[...], lang?}  (lang per object, or --lang for all).
  OUT objects (one per IN object, same order; a key may repeat across languages): {key, lang, exemplars:[...flat, deduped...], by_phrase:{phrase:[...]},
                matches:{phrase: total sentences found in the sample}}
  One pass over each language's sample for the whole batch.

Matching is on whole words (case, punctuation, accents-as-typed ignored apart from accents being kept),
same tokenisation as attest.py. Sentences come from the shared cache (corpuslib.sentence_file): the deep OpenSubtitles sample when
fetched, else the light file (top subtitle sentences + Tatoeba). A rare phrase can return fewer than N or none.
"""
import argparse
import json
import multiprocessing as mp
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpuslib as C  # noqa: E402

SECOND = {
    'es': {'tú', 'tu', 'tus', 'te', 'ti', 'contigo', 'eres', 'estás', 'tienes', 'quieres', 'puedes', 'sabes',
           'vas', 'haces', 'vos', 'tuyo', 'tuya', 'tuyos', 'tuyas', 'hiciste', 'dijiste', 'fuiste', 'luciste'},
    'en': {'you', 'your', "you're", "you've", "you'll", "you'd", 'yours', 'yourself', 'youre'},
}
SECOND_SUFFIX_ES = ('aste', 'iste')
BAD = re.compile(r'(www\.|http|©|subtit|traduc|sync|copyright|\.com\b|\.org\b)', re.I)
# A capitalised word mid-sentence is almost always a character's name ("Detente, Zod, ..."): film plot, not talk.
NAME = re.compile(r'(?<=[a-záéíóúñü,;] )[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+')
POOL = 40  # per phrase, per pool, per chunk

_G = {}


def _init(need_by_len, starts_by_len, lang, seed):
    _G.update(need=need_by_len, starts=starts_by_len, lang=lang, seed=seed)


def _scan(args):
    path, start, end = args
    need, starts, lang = _G['need'], _G['starts'], _G['lang']
    rnd = random.Random(f'{_G["seed"]}:{start}')
    sec = SECOND[lang]
    lens = sorted(need)
    pools = {}  # key -> [sp_pool, other_pool, sp_seen, other_seen]
    matches = {}
    text = C._chunk_text(path, start, end)
    for line in text.split('\n'):
        if not line:
            continue
        low = line.lower()
        if '’' in low or '‘' in low:
            low = low.replace('’', "'").replace('‘', "'")
        toks = C._findall(low)
        n = len(toks)
        if n < 3 or n > 15:
            continue
        found = None
        for L in lens:
            if n < L:
                continue
            st = starts[L]
            nd = need[L]
            for i in range(n - L + 1):
                if toks[i] in st:
                    g = ' '.join(toks[i:i + L])
                    if g in nd:
                        if found is None:
                            found = []
                        found.append(g)
        if not found:
            continue
        if line.isupper() or BAD.search(line) or NAME.search(line):
            continue
        c0 = line[0]
        if not (c0.isupper() or c0 in '¿¡"\'“«'):
            continue
        is_sp = any(t in sec or (lang == 'es' and t.endswith(SECOND_SUFFIX_ES) and len(t) > 5) for t in toks)
        for g in set(found):
            matches[g] = matches.get(g, 0) + 1
            p = pools.setdefault(g, [[], [], 0, 0])
            idx = 0 if is_sp else 1
            p[2 + idx] += 1
            seen = p[2 + idx]
            pool = p[idx]
            if len(pool) < POOL:
                pool.append(line)
            else:
                j = rnd.randrange(seen)
                if j < POOL:
                    pool[j] = line
    return pools, matches


def collect(lang, phrase_keys, workers=None, seed=1):
    """phrase_keys: iterable of token-joined phrase strings. Returns (pools, matches) merged."""
    need = {}
    for g in phrase_keys:
        need.setdefault(g.count(' ') + 1, set()).add(g)
    starts = {L: {g.split(' ', 1)[0] for g in v} for L, v in need.items()}
    path = C.sentence_file(lang)
    if path is None:
        sys.stderr.write(f'note: no sentences cached for {lang}; run corpus_fetch.py --lang {lang}\n')
        return {}, {}
    workers = workers or max(1, (os.cpu_count() or 4) - 1)
    ranges = C.make_ranges(path, workers)
    pools_all, matches_all = {}, {}
    ctx = mp.get_context('fork')
    with ctx.Pool(workers, initializer=_init, initargs=(need, starts, lang, seed)) as pool:
        for pools, matches in pool.imap_unordered(_scan, ranges):
            for g, m in matches.items():
                matches_all[g] = matches_all.get(g, 0) + m
            for g, p in pools.items():
                d = pools_all.setdefault(g, [[], []])
                d[0].extend(p[0])
                d[1].extend(p[1])
    return pools_all, matches_all


def pick(pool_pair, n, rnd):
    """Second-person sentences first, then others; distinct by normalised text."""
    out, seen = [], set()
    for pool in pool_pair:
        pool = list(pool)
        rnd.shuffle(pool)
        for s in pool:
            k = ' '.join(C.tokenize(s))
            if k in seen:
                continue
            seen.add(k)
            out.append(s)
            if len(out) >= n:
                return out
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--lang', choices=['es', 'en'])
    ap.add_argument('--phrase')
    ap.add_argument('--n', type=int, default=8)
    ap.add_argument('--batch', help='JSONL of {key, phrases:[...], lang?}')
    ap.add_argument('-o', '--out')
    ap.add_argument('--workers', type=int, default=None)
    ap.add_argument('--seed', type=int, default=1)
    args = ap.parse_args()
    t0 = time.time()
    rnd = random.Random(args.seed)
    if args.batch:
        rows = C.read_jsonl(args.batch)
        by_lang = {}
        for r in rows:
            lang = r.get('lang') or args.lang
            if lang not in ('es', 'en'):
                sys.exit(f'no lang for key {r.get("key")}: use --lang or a "lang" field')
            by_lang.setdefault(lang, []).append(r)
        results = {}
        for lang, rs in by_lang.items():
            keys = {' '.join(C.tokenize(p)) for r in rs for p in r['phrases']}
            keys.discard('')
            pools, matches = collect(lang, keys, args.workers, args.seed)
            for r in rs:
                by_phrase, mcount, flat, seen = {}, {}, [], set()
                for p in r['phrases']:
                    k = ' '.join(C.tokenize(p))
                    ex = pick(pools.get(k, [[], []]), args.n, rnd)
                    by_phrase[p] = ex
                    mcount[p] = matches.get(k, 0)
                    for s in ex:
                        if s not in seen:
                            seen.add(s)
                            flat.append(s)
                results[(lang, r['key'])] = {'key': r['key'], 'lang': lang, 'exemplars': flat,
                                     'by_phrase': by_phrase, 'matches': mcount}
        fh = open(args.out, 'w', encoding='utf-8') if args.out else sys.stdout
        for r in rows:  # keyed by (lang, key): the same cell name in two languages must not collide
            fh.write(json.dumps(results[(r.get('lang') or args.lang, r['key'])], ensure_ascii=False) + '\n')
        if args.out:
            fh.close()
        sys.stderr.write(f'exemplars batch: {len(rows)} keys, {time.time() - t0:.1f}s\n')
    else:
        if not (args.lang and args.phrase):
            ap.error('give --lang and --phrase, or --batch')
        k = ' '.join(C.tokenize(args.phrase))
        if not k:
            sys.exit('phrase has no words')
        pools, matches = collect(args.lang, {k}, args.workers, args.seed)
        ex = pick(pools.get(k, [[], []]), args.n, rnd)
        print(f'# "{args.phrase}" [{args.lang}]: {matches.get(k, 0)} matching sentences (3-15 words) in the sample; showing {len(ex)}')
        for s in ex:
            print(s)
        sys.stderr.write(f'exemplars: {time.time() - t0:.1f}s\n')


if __name__ == '__main__':
    main()
