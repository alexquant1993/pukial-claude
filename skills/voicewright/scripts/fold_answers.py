#!/usr/bin/env python3
"""fold_answers.py: fold the owner's pasted answers into both taste layers (stdlib only).

Run:
  python3 -I fold_answers.py <run-dir> answers.txt [--voice voice/] [--proposals proposals.bank.json] [--dry-run]

answers.txt is what the review page's "Copy my answers" produced (format: references/review.md):
  voicewright answers <run> (N)
  <id> ✓ [reason]
  <id> ✗ [reason]
  <id> ✎ [reason] => <his version>
Free text after the list is kept as comments. --voice defaults to the run's grandparent folder (voice/runs/<run>).
--proposals defaults to whichever proposals*.json in the run holds the answered ids (a bank page and a lines page
can share a run). The answers are saved as answers.txt, or answers.<name>.txt for proposals.<name>.json.

Writes: <run>/answers.txt (copy), <run>/answers.json; appends to voice/taste/calibration.jsonl,
voice/taste/verdicts.<lang>.md and ~/.config/voicewright/verdicts.jsonl. Prints the rejected and edited lines
with reasons: turning those into principles and ban-list entries is the orchestrator's job (review.md).

Rulings (a group or item with "kind": "ruling", as a setup page has: register, loudness, a hard rule) are
decisions, not lines: they go to voice/taste/rulings.md only, never to the calibration set or the owner's
verdicts, so the judge is never tuned on them. The script prints which rulings to mark approved or to change.
Bank phrases ("kind": "phrase", from build_proposals.py --job bank) are not lines either: a crossed phrase goes
on the product's ban list (taste/banlist.<lang>.txt) and must be removed from the run's bank before writing.
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vwlib as V  # noqa: E402

LINE = re.compile(r'^(\S+)\s+([✓✗✎xXvV])\s*(.*)$')


def parse(text):
    marks, comments, header = {}, [], ''
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.lower().startswith('voicewright answers'):
            header = s
            continue
        m = LINE.match(s)
        if m:
            mid, sym, rest = m.groups()
            sym = {'x': '✗', 'X': '✗', 'v': '✓', 'V': '✓'}.get(sym, sym)
            reason, edit = rest, ''
            if '=>' in rest:
                reason, edit = [x.strip() for x in rest.split('=>', 1)]
                sym = '✎'
            marks[mid] = {'mark': sym, 'reason': reason.strip(), 'edit': edit}
        else:
            comments.append(s)
    return header, marks, comments


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('run')
    ap.add_argument('answers')
    ap.add_argument('--voice')
    ap.add_argument('--proposals')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    run = os.path.abspath(a.run)
    voice = os.path.abspath(a.voice) if a.voice else os.path.dirname(os.path.dirname(run))
    text = V.read_text(a.answers)
    header, marks, comments = parse(text)
    pname = a.proposals
    if not pname:  # the proposals file whose ids the answers use
        def hits(n):
            with open(os.path.join(run, n), encoding='utf-8') as f:
                ids = {it['id'] for g in json.load(f).get('groups', []) for it in g.get('items', [])}
            return len(ids & set(marks))
        cands = sorted(n for n in os.listdir(run) if re.fullmatch(r'proposals(\.\w+)?\.json', n))
        if not cands:
            sys.exit(f'no proposals*.json in {run}')
        pname = max(cands, key=hits)
    with open(os.path.join(run, pname), encoding='utf-8') as f:
        P = json.load(f)
    suffix = pname[len('proposals'):-len('.json')]  # '' or '.bank'
    ans_name, json_name = f'answers{suffix}.txt', f'answers{suffix}.json'
    st = V.settings(voice)
    product = st.get('product', os.path.basename(V.repo_root(voice)))
    today = time.strftime('%Y-%m-%d')
    items = {}
    for g in P.get('groups', []):
        for it in g.get('items', []):
            items[it['id']] = (g, it)
    unknown = [i for i in marks if i not in items]
    calib, owner, ledger = [], [], defaultdict(list)
    rulings, phrases = [], []
    counts = Counter()
    for iid, (g, it) in items.items():
        lang = g.get('lang', '')
        if it.get('kind', g.get('kind')) == 'phrase':
            m = marks.get(iid)
            if m and m['mark'] != '✓':
                phrases.append((lang, it['text'], m))
            continue
        if it.get('kind', g.get('kind')) == 'ruling':
            m = marks.get(iid)
            if m:
                v = {'✓': 'approved', '✗': 'rejected'}.get(m['mark'], 'edited')
                rulings.append((g, it, v, m))
                counts[('ruling', v)] += 1
            continue
        base = {'id': iid, 'lang': lang, 'kind': it.get('kind', g.get('kind', 'personality')), 'cell': g.get('id', ''),
                'cell_desc': g.get('label', ''), 'text': it['text'], 'source': P.get('run', os.path.basename(run)), 'date': today}
        m = marks.get(iid)
        if not m:
            calib.append(dict(base, verdict='not_struck', reason=''))
            counts[(lang, 'not_struck')] += 1
            continue
        if m['mark'] == '✓':
            v = 'approved'
        elif m['mark'] == '✗':
            v = 'rejected'
        else:
            v = 'edited'
        counts[(lang, v)] += 1
        row = dict(base, verdict=v, reason=m['reason'])
        if v == 'edited':
            row['edited_to'] = m['edit']
        calib.append(row)
        owner.append({'date': today, 'product': product, 'lang': lang, 'kind': base['kind'], 'cell': base['cell'],
                      'text': it['text'], 'verdict': v, 'reason': m['reason'], 'edited_to': m.get('edit', '')})
        if v == 'edited':
            calib.append(dict(base, id=iid + '-ed', text=m['edit'], verdict='approved', reason='owner edit'))
            owner.append({'date': today, 'product': product, 'lang': lang, 'kind': base['kind'], 'cell': base['cell'],
                          'text': m['edit'], 'verdict': 'approved', 'reason': 'owner edit', 'edited_to': ''})
        if v != 'approved':
            ledger[lang].append((g, it, v, m))
    summary = {'run': P.get('run'), 'proposals': pname, 'header': header, 'marked': len(marks), 'unknown_ids': unknown, 'rulings': len(rulings),
               'counts': {f'{l}:{v}': n for (l, v), n in sorted(counts.items())}, 'comments': comments}
    if a.dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return
    if os.path.abspath(a.answers) != os.path.join(run, ans_name):
        shutil.copyfile(a.answers, os.path.join(run, ans_name))
    with open(os.path.join(run, json_name), 'w', encoding='utf-8') as f:
        json.dump({'summary': summary, 'marks': marks}, f, ensure_ascii=False, indent=1)
    V.write_jsonl(os.path.join(voice, 'taste', 'calibration.jsonl'), calib, mode='a')
    os.makedirs(V.OWNER, exist_ok=True)
    V.write_jsonl(os.path.join(V.OWNER, 'verdicts.jsonl'), owner, mode='a')
    for lang, text, m in phrases:
        p = os.path.join(voice, 'taste', f'banlist.{lang}.txt')
        with open(p, 'a', encoding='utf-8') as f:
            f.write(f"# {today}, struck from the bank" + (f": {m['reason']}" if m['reason'] else '') + '\n' +
                    re.escape(V.nfc(text).lower()).replace('\\ ', ' ') + '\n')
    if rulings:
        p = os.path.join(voice, 'taste', 'rulings.md')
        new = not os.path.exists(p)
        with open(p, 'a', encoding='utf-8') as f:
            if new:
                f.write('# Owner rulings\n\nSetup decisions he approved, rejected or changed, newest last. Written by '
                        'fold_answers.py. Never calibration data.\n')
            f.write(f"\n## {today}, run {P.get('run')}\n\n| Ruling | Verdict | His reason | His version |\n|---|---|---|---|\n")
            for g, it, v, m in rulings:
                f.write(f"| {it['text'].replace('|', '/')} | {v} | {m['reason'].replace('|', '/')} | "
                        f"{m.get('edit', '').replace('|', '/')} |\n")
    langs = sorted({g.get('lang', '') for g, it in items.values() if it.get('kind', g.get('kind')) not in ('ruling', 'phrase')})
    for lang in langs:
        p = os.path.join(voice, 'taste', f'verdicts.{lang}.md')
        new = not os.path.exists(p)
        with open(p, 'a', encoding='utf-8') as f:
            if new:
                f.write(f'# Owner verdicts ({lang})\n\nOne section per review round, newest last. Written by fold_answers.py.\n')
            c = {v: counts[(lang, v)] for v in ('approved', 'rejected', 'edited', 'not_struck')}
            f.write(f"\n## {today}, run {P.get('run')}\n\nApproved {c['approved']}, rejected {c['rejected']}, edited {c['edited']}, "
                    f"not marked {c['not_struck']}.\n\n")
            if ledger[lang]:
                f.write('| Group | Line | Verdict | His reason | His version |\n|---|---|---|---|---|\n')
                for g, it, v, m in ledger[lang]:
                    cell = (g.get('label') or g.get('id', '')).replace('|', '/')
                    f.write(f"| {cell} | {it['text'].replace('|', '/')} | {v} | {m['reason'].replace('|', '/')} | "
                            f"{m.get('edit', '').replace('|', '/')} |\n")
            if comments:
                f.write('\nHis comments:\n' + '\n'.join(f'> {c}' for c in comments) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if phrases:
        print('\nPhrases struck from the bank (now on the ban list; remove them from work/bank.<lang>.jsonl before writing):')
        for lang, text, m in phrases:
            print(f"  [{lang}] {text}" + (f"  reason: {m['reason']}" if m['reason'] else ''))
    if rulings:
        print('\nRulings (update voice.md / the market cards: drop "provisional" on approved ones, change the rest):')
        for g, it, v, m in rulings:
            print(f"  {v}: {it['text']}" + (f"  reason: {m['reason']}" if m['reason'] else '') +
                  (f"  => {m['edit']}" if m.get('edit') else ''))
    if any(ledger.values()):
        print('\nTo fold into taste (your job, references/review.md):')
        for lang in langs:
            for g, it, v, m in ledger[lang]:
                print(f"  [{lang}] {v}: {it['text']}" + (f"  reason: {m['reason']}" if m['reason'] else '') +
                      (f"  => {m['edit']}" if m.get('edit') else ''))


if __name__ == '__main__':
    main()
