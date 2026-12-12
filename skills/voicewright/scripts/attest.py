#!/usr/bin/env python3
"""attest.py: are the word bigrams / trigrams of a line really spoken?

Line mode (default):
  python3 -I attest.py INPUT.jsonl [-o OUT.jsonl]
  INPUT objects: {id, text, lang}  (lang es|en). One pass over each language's subtitle sample.
  Output per input: {id, lang, testable, tokens, ngrams:{"a b":count}, min_bigram, min_trigram,
    unattested:[...], per_million_min, yt_missing:[...], yt_unattested_both:[...],
    rare_words:[...], exact_top_sentence:count|null}
    - testable : false when the line has no word pair to test (one word, or only placeholders); its
      min_* and per_million_min are then "untestable", never 0 or null: it is not evidence either way.
    - ngrams / min_* / unattested : OpenSubtitles sample occurrence counts (0 = never seen).
    - per_million_min : min over all bigrams+trigrams of count per million sample lines.
    - yt_missing : 2/3-grams absent from the TUBELEX (YouTube) KenLM model.
    - yt_unattested_both : absent from OpenSubtitles sample AND TUBELEX (the strong warning).
    - rare_words : words with FrequencyWords count < --rare (default 50) or absent.
    - exact_top_sentence : count if the whole line is one of orgtre's 10k most common sentences.

Phrase mode:
  python3 -I attest.py --phrases PHRASES.txt --lang es [-o OUT.jsonl]
  One multiword phrase per line (optionally "es<TAB>phrase" to set the language per line).
  Output per phrase: {phrase, lang, n_tokens, opensubtitles:{count, per_million_lines},
    tubelex_kenlm:{present, q}|"untestable" (no TUBELEX model for the language), orgtre_top_sentences:{count, sentences}, fw_count (1 word only)}
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpuslib as C  # noqa: E402


def grams_needed(seg_lists, lens):
    need = {L: set() for L in lens}
    for segs in seg_lists:
        for L in lens:
            need[L].update(C.seg_ngrams(segs, L))
    return need


def run_lines(rows, args):
    t0 = time.time()
    by_lang = {}
    for r in rows:
        by_lang.setdefault(r['lang'], []).append(r)
    out = {}
    for lang, rs in by_lang.items():
        segs = {r['id']: C.segments(r['text']) for r in rs}
        need = grams_needed(segs.values(), (2, 3))
        counts, nlines = C.scan_counts(lang, need, workers=args.workers)
        top = C.top_sentences(lang)
        top_exact = {}
        for tt, cnt in top:
            top_exact.setdefault(' '.join(tt), cnt)
        fw = C.fw_counts(lang)
        for r in rs:
            sg = segs[r['id']]
            tk = [w for t in sg for w in t]
            ng = {}
            bis, tris = [], []
            for L, bucket in ((2, bis), (3, tris)):
                for g in C.seg_ngrams(sg, L):
                    c = counts.get(L, {}).get(g, 0)
                    ng[g] = c
                    bucket.append(c)
            allc = bis + tris
            unatt = [g for g, c in ng.items() if c == 0]
            yt_missing, both = [], []
            for g in ng:
                kt = ' '.join(C.tokenize_kenlm(g))
                present = C.kenlm_lookup(lang, kt)
                if present == 'n/a':
                    continue
                if present is None:
                    yt_missing.append(g)
                    if ng[g] == 0:
                        both.append(g)
            rare = [w for w in C.tokenize_kenlm(r['text']) if fw.get(w, 0) < args.rare]
            res = {
                'id': r['id'],
                'lang': lang,
                'tokens': len(tk),
                'ngrams': ng,
                'testable': bool(bis),
                'min_bigram': min(bis) if bis else 'untestable',
                'min_trigram': min(tris) if tris else 'untestable',
                'unattested': unatt,
                'per_million_min': round(min(allc) / nlines * 1e6, 3) if allc and nlines else 'untestable',
                'yt_missing': yt_missing,
                'yt_unattested_both': both,
                'rare_words': sorted(set(rare)),
                'exact_top_sentence': top_exact.get(' '.join(C.tokenize(r['text']))),
                'sample_lines': nlines,
            }
            out[r['id']] = res
    sys.stderr.write(f'attest: {len(rows)} lines, {time.time() - t0:.1f}s\n')
    return [out[r['id']] for r in rows]


def run_phrases(items, args):
    t0 = time.time()
    by_lang = {}
    for lang, ph in items:
        by_lang.setdefault(lang, []).append(ph)
    results = []
    for lang, phs in by_lang.items():
        toks = {p: C.tokenize(p) for p in phs}
        lens = sorted({len(t) for t in toks.values() if t})
        need = {L: set() for L in lens}
        for t in toks.values():
            if t:
                need[len(t)].add(' '.join(t))
        counts, nlines = C.scan_counts(lang, need, workers=args.workers)
        topc = C.top_sentence_counts(lang, need)
        fw = C.fw_counts(lang)
        for p in phs:
            t = toks[p]
            if not t:
                results.append({'phrase': p, 'lang': lang, 'error': 'no words'})
                continue
            key = ' '.join(t)
            c = counts.get(len(t), {}).get(key, 0)
            kt = ' '.join(C.tokenize_kenlm(p))
            pres = C.kenlm_lookup(lang, kt)
            tc, ts = topc.get(key, (0, 0))
            res = {
                'phrase': p,
                'lang': lang,
                'n_tokens': len(t),
                'opensubtitles': {'count': c, 'per_million_lines': round(c / nlines * 1e6, 3) if nlines else None, 'sample_lines': nlines},
                'tubelex_kenlm': 'untestable' if pres == 'n/a' else {'present': pres is not None, 'q': pres},
                'orgtre_top_sentences': {'count': tc, 'sentences': ts},
            }
            if len(t) == 1:
                res['fw_count'] = fw.get(key, 0)
                res['tubelex_count'] = C.tubelex_counts(lang).get(key, 0)
            results.append(res)
    sys.stderr.write(f'attest phrases: {len(items)} phrases, {time.time() - t0:.1f}s\n')
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', nargs='?', help='JSONL of {id,text,lang} (line mode); "-" for stdin')
    ap.add_argument('--phrases', help='file of multiword phrases, one per line (phrase mode)')
    ap.add_argument('--lang', help='language for --phrases lines without a language prefix')
    ap.add_argument('-o', '--out', help='output JSONL (default stdout)')
    ap.add_argument('--rare', type=int, default=50, help='FrequencyWords count below which a word is "rare"')
    ap.add_argument('--workers', type=int, default=None)
    args = ap.parse_args()
    if args.phrases:
        items = []
        with open(args.phrases, encoding='utf-8') as f:
            for line in f:
                line = line.rstrip('\n')
                if not line.strip():
                    continue
                if '\t' in line and line.split('\t', 1)[0] in ('es', 'en'):
                    lang, ph = line.split('\t', 1)
                else:
                    if not args.lang:
                        sys.exit('--lang is required unless each line is "lang<TAB>phrase"')
                    lang, ph = args.lang, line
                items.append((lang, ph.strip()))
        results = run_phrases(items, args)
    elif args.input:
        rows = C.read_jsonl(args.input)
        results = run_lines(rows, args)
    else:
        ap.error('give INPUT.jsonl or --phrases FILE')
    fh = open(args.out, 'w', encoding='utf-8') if args.out else sys.stdout
    for r in results:
        fh.write(json.dumps(r, ensure_ascii=False) + '\n')
    if args.out:
        fh.close()


if __name__ == '__main__':
    main()
