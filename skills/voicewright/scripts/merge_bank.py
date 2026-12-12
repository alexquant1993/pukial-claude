#!/usr/bin/env python3
"""merge_bank.py: merge the harvesters' phrase files into one bank per language (stdlib only).

Run:
  python3 -I merge_bank.py work/harvest.es.*.jsonl -o work/bank.es.jsonl [--drop "lo hacemos juntos;let's do it"]

Each input row is a bank entry (references/harvest.md). Rows for the same expression (same language, same words
ignoring case, accents as typed and punctuation) become one: evidence is joined (duplicates by source, url and
quote dropped), `fits` and `levels` are joined, the first non-empty meaning and note are kept, and `reach` keeps the
narrowest tag any harvester gave (a country beats a region beats "all"). Confidence is recomputed: `sure` when the
evidence that counts (vwlib.evidence_strength: not zero, not a demo site) comes from two kinds of source or more
and no harvester marked it `check`, else `check` (a count counts as a kind only from 3 hits up; a YouTube "present" alone does not). Entries with no evidence that counts are kept, marked `check`, and listed in the summary: the bank
page flags them for the owner. --drop removes expressions by exact words (`;` between them) and says so.
Prints a summary per language: entries in, entries out, sure, check, no real source, dropped.
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vwlib as V  # noqa: E402

REGIONS = {'all': 0, 'LatAm': 1, 'Spain': 1, 'ES': 2}


def narrow(a, b):
    """The more specific reach tag: a country code over a region over 'all'."""
    rank = lambda t: REGIONS.get(t, 2) if t else -1  # noqa: E731
    return a if rank(a) >= rank(b) else b


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='+')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--drop', default='')
    a = ap.parse_args()
    drop = {V.norm(x) for x in a.drop.split(';') if x.strip()}
    merged, order, n_in, dropped = {}, [], 0, []
    for path in a.inputs:
        for e in V.read_jsonl(path):
            n_in += 1
            key = (e.get('lang', ''), V.norm(e.get('expr', '')))
            if not key[1]:
                continue
            if key[1] in drop:
                dropped.append(e.get('expr'))
                continue
            if key not in merged:
                merged[key] = dict(e, evidence=[], fits=[], levels=[])
                order.append(key)
            m = merged[key]
            seen = {(x.get('source'), x.get('url'), x.get('quote')) for x in m['evidence']}
            for x in e.get('evidence') or []:
                if isinstance(x, dict) and (x.get('source'), x.get('url'), x.get('quote')) not in seen:
                    m['evidence'].append(x)
                    seen.add((x.get('source'), x.get('url'), x.get('quote')))
            for f in ('fits', 'levels'):
                m[f] += [v for v in e.get(f) or [] if v not in m[f]]
            for f in ('meaning', 'note'):
                if not m.get(f) and e.get(f):
                    m[f] = e[f]
            m['reach'] = narrow(m.get('reach', ''), e.get('reach', ''))
            if e.get('confidence') == 'check':
                m['_check'] = True  # a harvester saw a risk: keep it visible
    out, stats = [], defaultdict(Counter)
    for key in order:
        m = merged[key]
        good, demo = V.evidence_strength(m)
        kinds = {x.get('source', '').split('_')[0] for x in m['evidence'] if isinstance(x, dict) and
                 not (x.get('url') and V.DEMO_SITE.search(x['url'])) and
                 ((isinstance(x.get('count'), int) and x['count'] >= 3) or x.get('quote') or x.get('url'))}
        m['confidence'] = 'sure' if len(kinds) >= 2 and not m.pop('_check', False) else 'check'
        m.pop('_check', None)
        st = stats[key[0]]
        st['out'] += 1
        st[m['confidence']] += 1
        if not good:
            st['no real source'] += 1
        out.append(m)
    V.write_jsonl(a.out, out)
    no_src = [m['expr'] for m in out if not V.evidence_strength(m)[0]]
    print(json.dumps({'in': n_in, 'out': len(out), 'by_lang': {l: dict(c) for l, c in stats.items()},
                      'no_real_source': no_src, 'dropped': dropped, 'file': a.out}, ensure_ascii=False))


if __name__ == '__main__':
    main()
