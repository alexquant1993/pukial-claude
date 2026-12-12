#!/usr/bin/env python3
"""build_proposals.py: turn a run's judged lines into proposals.json for the review page (stdlib only).

Run:
  python3 -I build_proposals.py <run-dir> --job write   [--lang es --lang en] [--per-group 6] [--meta meta.json]
  python3 -I build_proposals.py <run-dir> --job inspect [--lang es] [--meta meta.json]
  python3 -I build_proposals.py <run-dir> --job bank    [--lang es] [--meta meta.json]   # deep: the owner approves the bank

Reads from <run-dir>/work/ (names as in references/write.md and inspect.md):
  write:   judged.<lang>.jsonl (quick)  or  gated.<lang>.jsonl + ranking.<lang>.jsonl (deep), bank.<lang>.jsonl
  inspect: inspected.<lang>.jsonl, alternatives.<lang>.jsonl ({id, of, text, fixes}), and optionally
           judged-alts.<lang>.jsonl (judge.py single over originals and alternatives together) for the order.
           A flag you dropped after reading it: set "dropped": "why" on its row; it is listed as passed.
  bank:    bank.<lang>.jsonl, one group per moment family (the first of `fits`), each phrase with its evidence;
           items have "kind": "phrase", so fold_answers.py puts his ✗ on the ban list, never in calibration
meta.json (optional): {title, lede, depth, calls:[{chose, why, reversible}], method:[...], languages:[{code, name,
  note}], groups:{<cell>: {label, note, needed}}, appendix:[...], rulings:[{id, lang, label, items:[{id, text,
  note?}]}]}. Anything missing gets a plain default. `rulings` are setup decisions for the owner to tick on the same
  page: they are added as groups of "kind": "ruling", which fold_answers.py keeps out of the calibration set.
Optional in work/: reach.<lang>.jsonl or one reach.<lang>.<country>.jsonl per country ({id, country?, verdict:
  ok|watch|miss, note or words + why}) from the deep reach check:
  watch and miss become notes, and a miss moves the line to the bottom of its group.
Writes <run-dir>/proposals.json (the bank job: proposals.bank.json, so the lines page later does not overwrite it).

Every note is attached by id, so a fact-check or a flag always lands on its own line. Each group shows
max(4, --per-group) lines when it has them: the judge's keeps first, then its cuts marked "judge: cut", so the
owner always sees enough to choose from. Lines cut by the gates are never shown.
Prints a summary. Then: review_page.py <run-dir> (add --proposals proposals.bank.json for the bank page).
"""
import argparse
import glob
import json
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vwlib as V  # noqa: E402

LANG_NAMES = {'es': 'Español', 'en': 'English', 'pt': 'Português', 'fr': 'Français', 'de': 'Deutsch', 'it': 'Italiano',
              'nl': 'Nederlands', 'ja': '日本語', 'zh': '中文', 'id': 'Bahasa Indonesia'}
FLAG_WORDS = {
    'S1': 'setup and twist', 'S3': '"Not X. Y."', 'S4': 'repetition', 'S8': 'same opener', 'S9': 'English emphasis',
    'S13': 'vague "it": double meaning?', 'S14': 'phrase repeated in group', 'rare': 'rare word pair',
    'missing_fact': 'missing a fact', 'no_source': 'no real source found', 'demo_source': 'source is a demo site',
    'approved': 'you approved this before', 'rule': 'breaks a rule', 'spaced_dash': 'spaced dash',
}
SOURCE_WORDS = {'opensubtitles': 'subtitles', 'tubelex': 'YouTube', 'tweet': 'tweets', 'hn': 'Hacker News',
                'tatoeba': 'Tatoeba', 'orgtre_top_sentences': 'common sentences'}


def flag_note(f):
    code, _, rest = f.partition(':')
    code = code.strip()
    word = FLAG_WORDS.get(code, code)
    rest = rest.strip()
    return f'{word}: {rest}' if rest else word


def evidence_note(entry):
    if not entry:
        return ''
    parts = []
    for e in entry.get('evidence') or []:
        if not isinstance(e, dict):
            continue
        src = SOURCE_WORDS.get(e.get('source', ''), e.get('source', 'web'))
        if isinstance(e.get('count'), int) and e['count'] > 0:
            parts.append(f"{src} {e['count']}")
        elif e.get('present') is True or e.get('quote') or e.get('url'):
            parts.append(src)
    return ' · '.join(dict.fromkeys(parts))


def load_meta(path):
    if not path:
        return {}
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def judge_of(rows):
    js = sorted({r.get('judge', '') for r in rows if r.get('judge')})
    warn = any(r.get('judge_warning') for r in rows)
    if not js:
        return {'engine': 'none', 'model': '', 'warning': 'No judge ran on these lines: the order is the writers\'.'}
    eng, _, model = js[0].partition(':')
    out = {'engine': eng, 'model': model, 'warning': V.SAME_FAMILY if warn else ''}
    if len(js) > 1:
        out['warning'] = (f"The judge changed during this run ({', '.join(js)}): some lines were judged by a Claude "
                          'model, like the writer. ' + V.SAME_FAMILY)
        out['engine'], out['model'] = 'mixed', ', '.join(js)
    return out


def reach_notes(work, lang):
    """work/reach.<lang>.jsonl rows {id, country, verdict: ok|watch|miss, note} -> {id: [notes]}, {ids with a miss}."""
    notes, miss = defaultdict(list), set()
    rows = []
    for f in sorted(glob.glob(os.path.join(work, f'reach.{lang}.jsonl')) + glob.glob(os.path.join(work, f'reach.{lang}.*.jsonl'))):
        cc = os.path.basename(f).split('.')[2] if f.count('.') >= 3 else '?'
        rows += [dict(r, country=r.get('country') or cc) for r in V.read_jsonl(f)]
    for r in rows:
        if r.get('verdict') in ('watch', 'miss'):
            what = r.get('note') or ' '.join(x for x in (r.get('words', ''), r.get('why', '')) if x) or r['verdict']
            notes[r['id']].append(f"country check ({r['country']}): {what}")
        if r.get('verdict') == 'miss':
            miss.add(r['id'])
    return notes, miss


def write_groups(work, lang, per_group, gmeta):
    gated = V.read_jsonl(os.path.join(work, f'gated.{lang}.jsonl'))
    judged = {r['id']: r for r in V.read_jsonl(os.path.join(work, f'judged.{lang}.jsonl'))}
    rows = gated or list(judged.values())
    rows = [dict(r, **{k: v for k, v in judged.get(r['id'], {}).items() if k.startswith('judge')})
            for r in rows if r.get('survives', True) is not False]
    ranking = {r['id']: r for r in V.read_jsonl(os.path.join(work, f'ranking.{lang}.jsonl'))}
    reach, miss = reach_notes(work, lang)
    bank = {V.norm(e.get('expr', '')): e for e in V.read_jsonl(os.path.join(work, f'bank.{lang}.jsonl'))}
    by_cell = defaultdict(list)
    for r in rows:
        by_cell[r.get('cell', '')].append(r)
    groups = []
    for cell in sorted(by_cell):
        cr = by_cell[cell]
        # Deep: the head-to-head ranking decides the order; the keep-or-cut pass only adds notes (the owner kept every
        # line it wanted to cut in testing). Quick: kept lines first, then cut ones, marked. A reach miss sinks.
        if ranking:
            cr.sort(key=lambda r: (r['id'] in miss, ranking.get(r['id'], {}).get('rank', 10 ** 6)))
        else:
            cr.sort(key=lambda r: (r['id'] in miss, r.get('judge_verdict') != 'keep', r.get('judge_rank') or 10 ** 6, r['id']))
        gm = gmeta.get(cell, {})
        n = max(4, gm.get('shown') or per_group or 2 * int(gm.get('needed') or 3))
        items = []
        for k, r in enumerate(cr[:n], 1):
            notes = [flag_note(f) for f in r.get('flags', [])] + reach.get(r['id'], [])
            if r.get('judge_weakest'):
                notes.append(f"weakest part: {r['judge_weakest']}")
            if r.get('judge_verdict') == 'cut':
                notes.insert(0, f"judge: cut ({r.get('judge_reason', '')})")
            tags = ['loud'] if r.get('loud') else []
            items.append({'id': r['id'], 'text': r['text'], 'rank': k, 'kind': r.get('kind', 'personality'),
                          'source': r.get('source', 'new'), 'basis': r.get('bank_expr', ''),
                          'evidence': evidence_note(bank.get(V.norm(r.get('bank_expr', '')))),
                          'tags': tags, 'notes': notes})
        groups.append({'id': cell, 'lang': lang, 'label': gm.get('label') or cr[0].get('cell_desc') or cell,
                       'note': gm.get('note') or (f"Needed: {gm['needed']}" if gm.get('needed') else ''),
                       'items': items})
    return groups, rows


def inspect_groups(work, lang, gmeta):
    rows = V.read_jsonl(os.path.join(work, f'inspected.{lang}.jsonl'))
    alts = defaultdict(list)
    for a in V.read_jsonl(os.path.join(work, f'alternatives.{lang}.jsonl')):
        alts[a['of']].append(a)
    order = {r['id']: r for r in V.read_jsonl(os.path.join(work, f'judged-alts.{lang}.jsonl'))}
    bank = {V.norm(e.get('expr', '')): e for e in V.read_jsonl(os.path.join(work, f'bank.{lang}.jsonl'))}

    def judge_notes(i):
        o = order.get(i, {})
        n = [flag_note(f) for f in o.get('flags', []) if not f.startswith('approved:')]
        if o.get('judge_weakest'):
            n.append(f"weakest part: {o['judge_weakest']}")
        if o.get('judge_verdict') == 'cut':
            n.insert(0, f"judge: cut ({o.get('judge_reason', '')})")
        return n
    groups, passed = [], []
    for r in rows:
        if r.get('judge_verdict') != 'flag' or r.get('dropped'):
            passed.append({'id': r['id'], 'text': r['text']})
            continue
        approved = next((f for f in r.get('flags', []) if f.startswith('approved:')), '')
        orig = {'id': r['id'], 'text': r['text'], 'source': 'original', 'kind': r.get('kind', 'interface'),
                'tags': ['original: tick to keep it as is'], 'notes': [flag_note(approved)] if approved else []}
        orig['notes'] += judge_notes(r['id'])
        cands = [orig] + [{'id': a['id'], 'text': a['text'], 'source': 'alternative', 'kind': r.get('kind', 'interface'),
                           'basis': a.get('bank_expr', ''), 'evidence': evidence_note(bank.get(V.norm(a.get('bank_expr', '')))),
                           'tags': ['loud'] if a.get('loud') or order.get(a['id'], {}).get('loud') else [],
                           'notes': ([f"fixes: {a['fixes']}"] if a.get('fixes') else []) + judge_notes(a['id'])}
                          for a in alts.get(r['id'], [])]
        if order:
            def key(c):
                o = order.get(c['id'], {})
                return (o.get('judge_verdict') != 'keep', o.get('judge_rank') or 10 ** 6)
            cands.sort(key=key)
            if cands[0]['source'] == 'original':
                cands[0]['notes'].insert(0, 'the judge would keep the original')
        for k, c in enumerate(cands, 1):
            c['rank'] = k
        ctx = ' · '.join(x for x in [r.get('context', ''), f"{r.get('judge_issue', '')}: {r.get('judge_reason', '')}",
                                      f"words: {r['judge_words']}" if r.get('judge_words') else ''] if x.strip(' :'))
        gm = gmeta.get(r['id'], {})
        groups.append({'id': r['id'], 'lang': lang, 'label': gm.get('label') or r['id'], 'note': r.get('judge_issue', ''),
                       'context': ctx, 'items': cands})
    return groups, passed, rows


def bank_groups(work, lang):
    groups = defaultdict(list)
    for n, e in enumerate(V.read_jsonl(os.path.join(work, f'bank.{lang}.jsonl')), 1):
        good, demo = V.evidence_strength(e)
        notes = [e['meaning']] if e.get('meaning') else []
        if not good:
            notes.append('source is a demo site' if demo else 'no real source found')
        if e.get('reach') and e['reach'] != 'all':
            notes.append(f"said in: {e['reach']}")
        quote = next((x.get('quote') for x in e.get('evidence') or [] if isinstance(x, dict) and x.get('quote')), '')
        if quote:
            notes.append(f'heard as: "{quote[:120]}"')
        fam = (e.get('fits') or ['other'])[0]
        groups[fam].append({'id': f'{lang}-p{n:03d}', 'text': e.get('expr', ''), 'kind': 'phrase', 'source': 'bank',
                            'evidence': evidence_note(e), 'tags': [] if e.get('confidence') == 'sure' else ['check'],
                            'notes': notes})
    out = []
    for fam in sorted(groups):
        items = groups[fam]
        for k, it in enumerate(items, 1):
            it['rank'] = k
        out.append({'id': f'bank-{fam}', 'lang': lang, 'kind': 'phrase', 'label': f'Phrases for: {fam}',
                    'note': 'Cross what does not sound like your language; ticks are optional', 'items': items})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('run')
    ap.add_argument('--job', choices=['write', 'inspect', 'bank'], required=True)
    ap.add_argument('--lang', action='append', default=[])
    ap.add_argument('--per-group', type=int, default=0, help='lines shown per group (at least 4; default 2x needed)')
    ap.add_argument('--meta')
    a = ap.parse_args()
    run = os.path.abspath(a.run)
    work = os.path.join(run, 'work')
    meta = load_meta(a.meta)
    langs = a.lang or sorted({m.group(1) for f in os.listdir(work)
                              for m in [re.match(r'(?:judged|gated|inspected|bank)\.(\w+)\.jsonl$', f)] if m})
    gmeta = meta.get('groups', {})
    groups, passed, all_rows = [], [], []
    for lang in langs:
        if a.job == 'bank':
            g, rows = bank_groups(work, lang), []
        elif a.job == 'write':
            g, rows = write_groups(work, lang, a.per_group, gmeta)
        else:
            g, p, rows = inspect_groups(work, lang, gmeta)
            passed += p
        groups += g
        all_rows += rows
    default_title = {'inspect': 'Texts to check', 'bank': 'Phrases to build on'}.get(a.job, 'Lines to check')
    P = {'run': os.path.basename(run), 'title': meta.get('title') or default_title,
         'job': a.job, 'depth': meta.get('depth', ''), 'lede': meta.get('lede', ''),
         'judge': judge_of(all_rows) if a.job != 'bank' else {},
         'calls': meta.get('calls', []), 'method': meta.get('method', []),
         'languages': meta.get('languages') or [{'code': l, 'name': LANG_NAMES.get(l, l)} for l in langs],
         'groups': groups, 'appendix': meta.get('appendix', [])}
    for rg in meta.get('rulings', []):
        P['groups'].append({'id': rg['id'], 'lang': rg.get('lang', langs[0] if langs else ''), 'kind': 'ruling',
                            'label': rg.get('label', rg['id']), 'note': rg.get('note', 'Tick what you agree with'),
                            'items': [{'id': it['id'], 'text': it['text'], 'kind': 'ruling', 'rank': k, 'source': 'ruling',
                                       'tags': [], 'notes': [it['note']] if it.get('note') else []}
                                      for k, it in enumerate(rg.get('items', []), 1)]})
    if passed:
        P['passed'] = passed
    name = 'proposals.bank.json' if a.job == 'bank' else 'proposals.json'
    with open(os.path.join(run, name), 'w', encoding='utf-8') as f:
        json.dump(P, f, ensure_ascii=False, indent=1)
    short = [f"{g['lang']}:{g['id']} ({len(g['items'])})" for g in groups if len(g['items']) < 4 and a.job == 'write']
    print(json.dumps({'proposals': os.path.join(run, name), 'groups': len(groups),
                      'items': sum(len(g['items']) for g in groups), 'passed': len(passed), 'judge': P['judge'],
                      'groups_under_4': short}, ensure_ascii=False))


if __name__ == '__main__':
    main()
