#!/usr/bin/env python3
"""judge.py: the cross-family judge (stdlib only). See references/judge.md.

Run:
  python3 -I judge.py engine                                   # which judge this Mac has, and the warning if any
  python3 -I judge.py single    --voice voice/ --lang es --in gated.jsonl --out judged.jsonl
  python3 -I judge.py inspect   --voice voice/ --lang es --in gated.jsonl --out inspected.jsonl
  python3 -I judge.py calibrate --voice voice/ --lang es --run <run>/work [--extra guidance.md]
  python3 -I judge.py pairs     --voice voice/ --lang es --in gated.jsonl --phase 1|2
  python3 -I judge.py rank      --voice voice/ --lang es --in gated.jsonl

Input rows (JSONL): {id, lang, cell, text, cell_desc?, kind?: personality|interface, context?, survives?}.
Rows with "survives": false are skipped. Common options: --engine auto|codex|claude (or
VOICEWRIGHT_JUDGE_ENGINE; auto = Codex when installed), --lock DIR (mkdir lock around each Codex call, or
VOICEWRIGHT_CODEX_LOCK), --holder NAME, --model M, --fallback-model opus, --batch N, --effort high.

When Codex is out of quota or signed out, the run switches to the Claude fallback by itself, says so on stderr
and stamps every row it judges after that with the same-family warning. It exits 1 when every batch failed.
Output fields per row: judge_verdict, judge_reason, judge_weakest, judge_rank (single); judge_verdict,
judge_issue, judge_reason, judge_words (inspect); judge (engine:model) and judge_warning on every row.
"""
import argparse
import json
import math
import os
import random
import sys
import zlib
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vwlib as V  # noqa: E402

ROLE = ("You are the judge in a copy factory for a product. Writers proposed user-facing text; your job is to "
        "predict, line by line, what THE OWNER of the product would keep. His taste is in the documents below: read "
        "them first. In short: lines built on phrases people really say (said, not written); talking to the reader "
        "about now; the product's voice as a person with feelings, not a narrator; warm and clear beats clever; no "
        "machine-writing shapes (setup and twist, aphorisms, 'Not X. Y.', triples, objects as characters, literary "
        "phrasing, narrator mini-stories, formula openers, calques of another language); and every hard rule in the "
        "voice documents (a line breaking one must lose). Judge each language as a native of its market would.\n"
        "Judge the WHOLE line. Writers build each line on one real phrase, and that phrase is usually fine: the "
        "failures hide in the rest (the words glued around it, the second sentence, the closing question). Read every "
        "part and ask of each: would a native really say this part, here? A line is only as good as its weakest part. "
        "Also read it the way a stranger would on a lock screen: a vague 'it', 'lo', 'la', 'that thing' or 'with me' "
        "with no clear object can read as innuendo, flirting or something creepy ('¿Lo hacemos ahora?', 'want to do one "
        "tiny thing with me?'). Any double meaning like that loses, however warm the rest is.\n")
TIE = ("Tie-breakers in order: sounds like something people really say, in every part; talks to the reader about now; "
       "fits the moment and the personality; warmth or a small real laugh. Interface text is judged by a different "
       "question: is this how a native app or site in that market says it (clear, neutral, natural word order, "
       "consistent terms)? Brand text (a website, a store listing, a shop's own copy) by a third: would this business "
       "write it on its own site, in that market (plain, concrete, specific to it, no slogan shapes)?")
ISSUES = ['unnatural', 'unclear', 'translated', 'inconsistent', 'wrong register', 'rule', 'typo']


def args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('mode', choices=['engine', 'single', 'inspect', 'calibrate', 'pairs', 'rank'])
    ap.add_argument('--voice')
    ap.add_argument('--lang')
    ap.add_argument('--in', dest='inp')
    ap.add_argument('--out')
    ap.add_argument('--run', help='work folder for calibration outputs (default: next to --in, or ./work)')
    ap.add_argument('--phase', default='1')
    ap.add_argument('--batch', type=int)
    ap.add_argument('--extra', help='extra guidance file appended to the prompt (tuning rounds)')
    ap.add_argument('--lock', default=os.environ.get('VOICEWRIGHT_CODEX_LOCK'))
    ap.add_argument('--holder', default='voicewright')
    ap.add_argument('--engine', choices=['auto', 'codex', 'claude'])
    ap.add_argument('--model')
    ap.add_argument('--fallback-model', default='opus')
    ap.add_argument('--effort', default='high')
    ap.add_argument('--tag', default='', help='suffix for output files, e.g. t1 (a leading dash is added)')
    ap.add_argument('--examples', type=int, default=40, help='single: how many of the owner\'s past verdicts to show')
    a = ap.parse_args()
    a.tag = ('-' + a.tag.lstrip('-')) if a.tag else ''
    return a


A = args()
ENG = V.engine(A.fallback_model, A.model, A.engine)
FAILED, DONE = [], []
EXTRA = V.read_text(A.extra) if A.extra else ''


def work_dir():
    d = A.run or (os.path.join(os.path.dirname(os.path.abspath(A.inp)), '') if A.inp else os.path.abspath('work'))
    os.makedirs(d, exist_ok=True)
    return d


def ctx(held_out=(), brief_ids=None):
    c = V.context(A.voice, A.lang, held_out, brief_ids)
    if EXTRA:
        c += '\n\n===== EXTRA GUIDANCE =====\n' + EXTRA
    return c


def desc(r):
    k = r.get('kind', 'personality')
    d = r.get('cell_desc') or r.get('cell') or ''
    return f"{d}; {k} text" if d else f'{k} text'


def load_rows():
    rows = [r for r in V.read_jsonl(A.inp) if r.get('survives', True) is not False]
    if A.lang:
        rows = [r for r in rows if r.get('lang', A.lang) == A.lang]
    return rows


def call(prompt, schema, path):
    """One judge call; on an unavailable Codex, switch to the Claude fallback once and retry.
    Returns the parsed answer, or None when the batch failed (recorded in FAILED)."""
    global ENG
    for _ in range(2):
        try:
            res, dt = V.call_judge(ENG, prompt, schema, path, A.lock, A.holder, A.effort)
            DONE.append(path)
            return res, dt
        except V.JudgeUnavailable as e:
            if ENG['engine'] != 'codex' or A.engine == 'codex':
                FAILED.append(f'{os.path.basename(path)}: {e}')
                sys.stderr.write(f'JUDGE FAILED: {e}\n')
                return None, 0
            ENG = V.claude_engine(A.fallback_model, None, f'Codex could not judge ({e}); switched to Claude')
            sys.stderr.write(f'SWITCHED JUDGE: {e}\nNow judging with {ENG["engine"]}:{ENG["model"]}. ' + ENG['warning'] + '\n')
            if ENG['engine'] == 'none':
                FAILED.append(f'{os.path.basename(path)}: {e}')
                return None, 0
        except (RuntimeError, ValueError, OSError) as e:
            FAILED.append(f'{os.path.basename(path)}: {e}')
            sys.stderr.write(f'JUDGE BATCH FAILED: {e}\n')
            return None, 0
    return None, 0


def finish():
    """Report failures; exit 1 when nothing was judged."""
    if FAILED:
        sys.stderr.write(f'{len(FAILED)} judge batch(es) failed:\n  ' + '\n  '.join(FAILED) + '\n')
        if not DONE:
            sys.exit(1)


def warn_banner():
    if ENG['warning']:
        sys.stderr.write('WARNING: ' + ENG['warning'] + '\n')


def stamp(row):
    row['judge'] = f"{ENG['engine']}:{ENG['model']}"
    if ENG['warning']:
        row['judge_warning'] = 'same-family judge'
    return row


# ---------- single pass: keep or cut, rank among kept ----------

KEEP_BAR = ("The owner approves more than a strict reader would: in testing he kept every line this pass wanted to cut "
            "for being merely a little plain or a little long. Cut only for a clear failure: a part no native would say "
            "there, a double meaning, a broken hard rule, a wrong fact, or the wrong moment. When in doubt, keep it and "
            "name its weakest part: he decides.")


def past_verdicts(texts):
    """Up to --examples of the owner's labelled lines in this language (this product first, then others)."""
    own = V.read_jsonl(os.path.join(A.voice, 'taste', 'calibration.jsonl')) if A.voice else []
    other = V.read_jsonl(os.path.join(V.OWNER, 'verdicts.jsonl'))
    seen, out = {V.norm(t) for t in texts}, []
    for r in own + other:
        if r.get('lang') != A.lang or r.get('verdict') not in ('approved', 'rejected') or r.get('kind') in ('ruling', 'phrase'):
            continue
        k = V.norm(r.get('text', ''))
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(r)
    app = [r for r in out if r['verdict'] == 'approved'][:A.examples // 2]
    rej = [r for r in out if r['verdict'] == 'rejected'][:A.examples - len(app)]
    return app + rej


def single():
    rows = load_rows()
    by_cell = defaultdict(list)
    for r in rows:
        by_cell[r.get('cell', '')].append(r)
    batch = A.batch or 60
    chunks, cur = [], []
    for cell in sorted(by_cell):
        if cur and len(cur) + len(by_cell[cell]) > batch:
            chunks.append(cur)
            cur = []
        cur.extend(by_cell[cell])
    if cur:
        chunks.append(cur)
    base = ctx(brief_ids=list(by_cell))
    past = past_verdicts([r['text'] for r in rows]) if A.examples else []
    if past:
        base += ("\n\n===== THE OWNER'S PAST VERDICTS IN THIS LANGUAGE (how he really judges) =====\n" +
                 '\n'.join(f"- [{'KEPT' if r['verdict'] == 'approved' else 'CUT'}] {r['text']}" +
                           (f"  (his reason: {r['reason']})" if r.get('reason') else '') for r in past))
    item = {'type': 'object', 'additionalProperties': False,
            'properties': {'id': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['keep', 'cut']},
                           'reason': {'type': 'string'}, 'weakest': {'type': 'string'}, 'rank': {'type': 'integer'}},
            'required': ['id', 'verdict', 'reason', 'weakest', 'rank']}
    schema = {'type': 'object', 'additionalProperties': False,
              'properties': {'items': {'type': 'array', 'items': item}}, 'required': ['items']}
    out = []
    for n, ch in enumerate(chunks):
        # Blind: opaque ids in a shuffled order, so the judge cannot tell an original, an incumbent or a draft
        # number from its id or its place.
        rnd = random.Random(f'single-{n}')
        alias, back = {}, {}
        body = []
        for cell in sorted({r.get('cell', '') for r in ch}):
            cr = [r for r in ch if r.get('cell', '') == cell]
            rnd.shuffle(cr)
            body.append(f'## Group {cell}: {desc(cr[0])}' + (f"\nContext: {cr[0]['context']}" if cr[0].get('context') else ''))
            for r in cr:
                a = f'L{len(alias) + 1:03d}'
                alias[r['id']], back[a] = a, r['id']
                body.append(f"{a}: {r['text']}" + (f"   [gate flags: {', '.join(f for f in r.get('flags', []) if not f.startswith('approved:'))}]"
                                                    if r.get('flags') else ''))
        prompt = (ROLE + '\n' + base + '\n\n===== TASK: KEEP OR CUT =====\n'
                  'For every line, quote its weakest part (the words a native would be least likely to say there; empty '
                  'only if every part is natural), then say whether the owner would keep it (ship as written) or cut it, '
                  'with a short reason in plain English (name the words at fault when you cut). Then rank the kept lines within each group, 1 = '
                  'best; give cut lines rank 0. Prefer variety within a group: two kept lines on the same idea or opener '
                  'should not both rank high. Gate flags are hints, not verdicts. ' + KEEP_BAR + ' ' + TIE + '\n\n' + '\n'.join(body) +
                  '\n\nAnswer with JSON only: {"items":[{"id","verdict","reason","weakest","rank"}...]}, covering every id.')
        res, dt = call(prompt, schema, os.path.join(work_dir(), 'judge_runs', f'single-{A.lang}{A.tag}-{n:03d}.json'))
        got = {back.get(x['id'], x['id']): x for x in (res or {}).get('items', [])}
        for r in ch:
            g = got.get(r['id'], {})
            r.update(judge_verdict=g.get('verdict', 'missing'), judge_reason=g.get('reason', ''),
                     judge_weakest=g.get('weakest', ''), judge_rank=g.get('rank', 0))
            out.append(stamp(r) if res else r)
        print(f'single batch {n + 1}/{len(chunks)}: {len(ch)} lines, ' + (f'{dt:.0f}s' if res else 'FAILED'), flush=True)
    V.write_jsonl(A.out, out)
    kept = sum(1 for r in out if r['judge_verdict'] == 'keep')
    missing = sum(1 for r in out if r['judge_verdict'] == 'missing')
    print(json.dumps({'lines': len(out), 'kept': kept, 'cut': len(out) - kept - missing, 'missing': missing, 'judge': ENG},
                     ensure_ascii=False))


# ---------- inspect: ok or flag with an issue ----------

def inspect():
    rows = load_rows()
    batch = A.batch or 60
    base = ctx()
    item = {'type': 'object', 'additionalProperties': False,
            'properties': {'id': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['ok', 'flag']},
                           'issue': {'type': 'string', 'enum': ISSUES + ['none']}, 'reason': {'type': 'string'},
                           'words': {'type': 'string'}},
            'required': ['id', 'verdict', 'issue', 'reason', 'words']}
    schema = {'type': 'object', 'additionalProperties': False,
              'properties': {'items': {'type': 'array', 'items': item}}, 'required': ['items']}
    out = []
    for n in range(0, len(rows), batch):
        ch = rows[n:n + batch]
        body = '\n'.join(
            f"{r['id']} [{r.get('kind', 'interface')}]" + (f" (context: {r['context']})" if r.get('context') else '') +
            (f" (source text: {r['source_text']})" if r.get('source_text') else '') +
            (" (owner approved)" if any(str(f).startswith('approved:') for f in r.get('flags', [])) else '') +
            f"\n  {r['text']}" + (f"\n  gate flags: {', '.join(r.get('flags', []))}" if r.get('flags') else '') for r in ch)
        prompt = (ROLE + '\n' + base + '\n\n===== TASK: INSPECT EXISTING TEXT =====\n'
                  'These texts are already in the product. For each, answer ok or flag. Interface text: flag it only when a '
                  'native app or site in this market would clearly say it differently (unnatural word order, a calque, a '
                  'term the big products do not use, unclear meaning, inconsistent with the other texts, wrong register) '
                  'or it breaks a rule or has a typo. Plain but correct interface text is ok. Personality text: flag it when '
                  'a friend would not send it (machine shapes, invented combinations, literary words, a double meaning). '
                  'Brand text: flag it when the business would not write it on its own site. A text marked "owner '
                  'approved" was already approved by the owner: flag it only for a broken rule, a typo or a clear error '
                  'of meaning, and say so in the reason. For a flag give the '
                  f'issue ({", ".join(ISSUES)}), a one-line reason in plain English, and the words at fault; for ok give '
                  'issue none and empty reason and words. Placeholders like {name} are fine as they are.\n\n' + body +
                  '\n\nAnswer with JSON only: {"items":[{"id","verdict","issue","reason","words"}...]}, covering every id.')
        res, dt = call(prompt, schema, os.path.join(work_dir(), 'judge_runs', f'inspect-{A.lang}{A.tag}-{n:05d}.json'))
        got = {x['id']: x for x in (res or {}).get('items', [])}
        for r in ch:
            g = got.get(r['id'], {})
            r.update(judge_verdict=g.get('verdict', 'missing'), judge_issue=g.get('issue', ''),
                     judge_reason=g.get('reason', ''), judge_words=g.get('words', ''))
            out.append(stamp(r) if res else r)
        print(f'inspect batch {n // batch + 1}: {len(ch)} texts, ' + (f'{dt:.0f}s' if res else 'FAILED'), flush=True)
    V.write_jsonl(A.out, out)
    flags = [r for r in out if r['judge_verdict'] == 'flag']
    by = defaultdict(int)
    for r in flags:
        by[r['judge_issue']] += 1
    print(json.dumps({'texts': len(out), 'flagged': len(flags), 'by_issue': by, 'judge': ENG}, ensure_ascii=False))


# ---------- calibration gate ----------

def calib_rows():
    own = [r for r in V.read_jsonl(os.path.join(A.voice, 'taste', 'calibration.jsonl')) if r.get('lang') == A.lang] if A.voice else []
    for r in own:
        r.setdefault('origin', 'product')
    app = [r for r in own if r['verdict'] == 'approved']
    rej = [r for r in own if r['verdict'] in ('rejected', 'edited')]
    borrowed = False
    if len(app) < 8 or len(rej) < 8:
        prod = V.settings(A.voice).get('product', '') if A.voice else ''
        texts = {V.norm(r['text']) for r in own}
        extra = [dict(r, origin='borrowed', id=f"b{zlib.crc32(r['text'].encode()):08x}")
                 for r in V.read_jsonl(os.path.join(V.OWNER, 'verdicts.jsonl'))
                 if r.get('lang') == A.lang and r.get('product') != prod and V.norm(r['text']) not in texts
                 and r.get('verdict') in ('approved', 'rejected', 'edited')]
        if extra:
            borrowed = True
            own += extra
    for i, r in enumerate(own):
        r.setdefault('id', f'c{i:04d}')
    return own, borrowed


def calibrate():
    rows, borrowed = calib_rows()
    lab = lambda r: 'approved' if r['verdict'] == 'approved' else ('not_struck' if r['verdict'] == 'not_struck' else 'rejected')  # noqa: E731
    n_app = sum(1 for r in rows if lab(r) == 'approved')
    n_rej = sum(1 for r in rows if lab(r) == 'rejected')
    if n_app < 2 or n_rej < 2:
        print(json.dumps({'status': 'skipped', 'why': f'too few labels in {A.lang}: {n_app} approved, {n_rej} rejected',
                          'judge': ENG}))
        return
    # Folds balanced by cell: alternate within each cell's sorted rows.
    fold = {}
    by_cell = defaultdict(list)
    for r in rows:
        by_cell[(r.get('cell', ''), lab(r))].append(r)
    k = 0
    for key in sorted(by_cell):
        for r in sorted(by_cell[key], key=lambda x: x['id']):
            fold[r['id']] = 'AB'[k % 2]
            k += 1
    results = {}
    item_p = {'type': 'object', 'additionalProperties': False,
              'properties': {'id': {'type': 'string'}, 'winner': {'type': 'string', 'enum': ['A', 'B']}}, 'required': ['id', 'winner']}
    item_k = {'type': 'object', 'additionalProperties': False,
              'properties': {'id': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['keep', 'cut']}}, 'required': ['id', 'verdict']}
    schema = {'type': 'object', 'additionalProperties': False,
              'properties': {'pairs': {'type': 'array', 'items': item_p}, 'keep': {'type': 'array', 'items': item_k}},
              'required': ['pairs', 'keep']}
    for f in 'AB':
        held = [r for r in rows if fold[r['id']] == f]
        train = [r for r in rows if fold[r['id']] != f]
        rnd = random.Random(42 + ord(f))
        app = [r for r in held if lab(r) == 'approved']
        rej = [r for r in held if lab(r) == 'rejected']
        ns = [r for r in held if lab(r) == 'not_struck']
        combos = [(a, b) for a in app for b in rej]
        rnd.shuffle(combos)
        combos = combos[:90]
        pairs, n = [], 0
        for a, b in combos:
            for left, right in ((a, b), (b, a)):
                n += 1
                pairs.append((f'p{f}{n:03d}', left, right, 'main'))
        soft = [(a, s) for a in app for s in ns]
        rnd.shuffle(soft)
        for a, s in soft[:30]:
            n += 1
            pairs.append((f'p{f}{n:03d}',) + ((a, s) if rnd.random() < .5 else (s, a)) + ('soft',))
        rnd.shuffle(pairs)
        singles = [(f's{f}{j:03d}', r) for j, r in enumerate(app + rej + ns)]
        rnd.shuffle(singles)
        train_txt = '\n'.join(f"- [{ {'approved': 'KEPT', 'rejected': 'CUT', 'not_struck': 'not struck (weak)'}[lab(r)] }] ({desc(r)}) "
                              f"{r['text']}" + (f"  (his reason: {r['reason']})" if r.get('reason') else '') for r in train)
        ptxt = '\n'.join(f"{pid}:\n  A ({desc(a)}): {a['text']}\n  B ({desc(b)}): {b['text']}" for pid, a, b, _ in pairs)
        stxt = '\n'.join(f"{sid} ({desc(r)}): {r['text']}" for sid, r in singles)
        prompt = (ROLE + '\n' + ctx(held_out=[r['text'] for r in held]) +
                  "\n\n===== THE OWNER'S PAST VERDICTS YOU MAY LEARN FROM =====\n" + train_txt +
                  '\n\n===== TASK 1: PAIRS =====\nEach pair shows two lines, each with its own moment (they may differ). '
                  'Answer which line the owner would rather keep, each judged against its own moment. ' + TIE + '\n\n' + ptxt +
                  '\n\n===== TASK 2: KEEP OR CUT =====\nFor each single line, would the owner keep it as written, or cut it? '
                  'He is strict: keep only lines you are confident he would approve.\n\n' + stxt +
                  '\n\nAnswer with JSON only: {"pairs":[{"id","winner"}...], "keep":[{"id","verdict"}...]}, covering every id.')
        res, dt = call(prompt, schema, os.path.join(work_dir(), 'calib', f'calib-{A.lang}{A.tag}-{f}.json'))
        if res is None:
            continue
        win = {p['id']: p['winner'] for p in res.get('pairs', [])}
        kp = {s['id']: s['verdict'] for s in res.get('keep', [])}
        r_ = dict(secs=round(dt), main_ok=0, main_n=0, soft_ns=0, soft_n=0, tp=0, n_app=len(app), tn=0, n_rej=len(rej), wrong=[])
        for pid, a, b, kind in pairs:
            if pid not in win:
                continue
            w = a if win[pid] == 'A' else b
            if kind == 'main':
                r_['main_n'] += 1
                r_['main_ok'] += lab(w) == 'approved'
            else:
                r_['soft_n'] += 1
                r_['soft_ns'] += lab(w) == 'not_struck'
        for sid, r in singles:
            if lab(r) == 'approved':
                r_['tp'] += kp.get(sid) == 'keep'
                if kp.get(sid) != 'keep':
                    r_['wrong'].append(('approved but cut', r['text']))
            elif lab(r) == 'rejected':
                r_['tn'] += kp.get(sid) == 'cut'
                if kp.get(sid) != 'cut':
                    r_['wrong'].append(('rejected but kept', r['text']))
        results[f] = r_
    if not results:
        return
    t = {k: sum(results[f][k] for f in results) for k in ('main_ok', 'main_n', 'soft_ns', 'soft_n', 'tp', 'n_app', 'tn', 'n_rej')}
    tpr, tnr = t['tp'] / max(1, t['n_app']), t['tn'] / max(1, t['n_rej'])
    pw = t['main_ok'] / max(1, t['main_n'])
    bal = (tpr + tnr) / 2
    summary = dict(lang=A.lang, judge=ENG, borrowed=borrowed, labels={'approved': n_app, 'rejected': n_rej},
                   pairwise=round(pw, 3), balanced=round(bal, 3), approved_kept=round(tpr, 3), rejected_cut=round(tnr, 3),
                   soft_not_struck_beats_approved=round(t['soft_ns'] / max(1, t['soft_n']), 3),
                   passed=pw >= .85 and bal >= .85 and tnr >= .9, folds=results)
    p = os.path.join(work_dir(), 'calib', f'calibration-{A.lang}{A.tag}.json')
    with open(p, 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in summary.items() if k != 'folds'}, ensure_ascii=False, indent=1))
    print(f'full report: {p}')


# ---------- tournament ----------

def tfile():
    return os.path.join(work_dir(), f'tournament.{A.lang}.jsonl')


def cells_of(rows):
    cells = defaultdict(list)
    for r in rows:
        cells[r.get('cell', '')].append(r['id'])
    return cells


def bt(ids, judg):
    idset = set(ids)
    wins, games = defaultdict(float), defaultdict(float)
    rec = defaultdict(lambda: [0, 0])
    for j in judg:
        if j['a'] not in idset or j['b'] not in idset:
            continue
        w, l = (j['a'], j['b']) if j['winner'] == 'A' else (j['b'], j['a'])
        wins[w] += 1
        games[frozenset((w, l))] += 1
        rec[w][0] += 1
        rec[j['a']][1] += 1
        rec[j['b']][1] += 1
    p = {i: 1.0 for i in ids}
    for _ in range(200):
        newp = {}
        for i in ids:
            denom = 1.0 / (p[i] + 1.0)
            for pair, n in games.items():
                if i in pair:
                    (o,) = tuple(pair - {i})
                    denom += n / (p[i] + p[o])
            newp[i] = (wins[i] + 0.5) / denom
        g = math.exp(sum(math.log(v) for v in newp.values()) / len(newp))
        p = {i: v / g for i, v in newp.items()}
    return {i: (math.log(p[i]), rec[i][0], rec[i][1]) for i in ids}


def pairs():
    rows = load_rows()
    by_id = {r['id']: r for r in rows}
    cells = cells_of(rows)
    judg = V.read_jsonl(tfile())
    done = {frozenset((j['a'], j['b'])) for j in judg}
    sched = []
    for cell, ids in cells.items():
        if len(ids) < 2:
            continue
        if A.phase == '1':
            rnd = random.Random('p1-' + cell)
            for _ in range(2):
                order = ids[:]
                rnd.shuffle(order)
                for i in range(len(order)):
                    a, b = order[i], order[(i + 1) % len(order)]
                    if a != b and frozenset((a, b)) not in done:
                        done.add(frozenset((a, b)))
                        sched.append((cell, a, b))
        else:
            s = bt(ids, judg)
            top = sorted(ids, key=lambda i: -s[i][0])[:16]
            cand = [(top[i], top[i + 1]) for off in (0, 1) for i in range(off, len(top) - 1, 2)]
            cand += [(top[x], top[y]) for x in range(min(6, len(top))) for y in range(x + 1, min(6, len(top)))]
            for a, b in cand:
                if frozenset((a, b)) not in done:
                    done.add(frozenset((a, b)))
                    sched.append((cell, a, b))
    items = [(c, a, b) for c, a, b in sched] + [(c, b, a) for c, a, b in sched]
    random.Random(7).shuffle(items)
    batch = A.batch or 120
    base = ctx(brief_ids=list(cells))
    schema = {'type': 'object', 'additionalProperties': False,
              'properties': {'pairs': {'type': 'array', 'items': {
                  'type': 'object', 'additionalProperties': False,
                  'properties': {'id': {'type': 'string'}, 'winner': {'type': 'string', 'enum': ['A', 'B']}},
                  'required': ['id', 'winner']}}}, 'required': ['pairs']}
    for start in range(0, len(items), batch):
        chunk = sorted(items[start:start + batch], key=lambda it: it[0])
        ids = {f'q{n:03d}': it for n, it in enumerate(chunk)}
        body = '\n'.join(f"{q} [{desc(by_id[a])}]\n  A: {by_id[a]['text']}\n  B: {by_id[b]['text']}" for q, (c, a, b) in ids.items())
        prompt = (ROLE + '\n' + base + '\n\n===== TASK: PAIRS =====\nEach item shows the moment, then two candidate lines for '
                  'it. Answer which one the owner would rather keep. Judge each pair on its own. A line that breaks a hard rule '
                  'loses. ' + TIE + '\n\n' + body + '\n\nAnswer with JSON only: {"pairs":[{"id","winner"}...]}, covering every id.')
        res, dt = call(prompt, schema, os.path.join(work_dir(), 'judge_runs', f'pairs-{A.lang}-p{A.phase}-{start:05d}.json'))
        if res is None:
            print(f'phase {A.phase}: batch at {start} FAILED (see stderr); rerun to retry it, finished pairs are kept', flush=True)
            continue
        V.write_jsonl(tfile(), [{'cell': ids[p['id']][0], 'a': ids[p['id']][1], 'b': ids[p['id']][2], 'winner': p['winner'],
                                 'phase': A.phase, 'judge': f"{ENG['engine']}:{ENG['model']}"}
                                for p in res.get('pairs', []) if p['id'] in ids], mode='a')
        print(f'phase {A.phase}: {min(start + batch, len(items))}/{len(items)} judgments ({dt:.0f}s)', flush=True)
    rank()


def rank():
    rows = load_rows()
    cells = cells_of(rows)
    judg = V.read_jsonl(tfile())
    out = []
    for cell in sorted(cells):
        s = bt(cells[cell], judg)
        for rk, i in enumerate(sorted(cells[cell], key=lambda i: -s[i][0]), 1):
            out.append({'id': i, 'cell': cell, 'rank': rk, 'bt': round(s[i][0], 3), 'wins': s[i][1], 'games': s[i][2]})
    V.write_jsonl(os.path.join(work_dir(), f'ranking.{A.lang}.jsonl'), out)
    by_pair = defaultdict(dict)
    for j in judg:
        by_pair[frozenset((j['a'], j['b']))][(j['a'], j['b'])] = j['a'] if j['winner'] == 'A' else j['b']
    both = [v for v in by_pair.values() if len(v) == 2]
    agree = sum(1 for v in both if len(set(v.values())) == 1)
    print(json.dumps({'judgments': len(judg), 'pairs_both_orders': len(both),
                      'order_agreement': round(agree / max(1, len(both)), 3),
                      'ranking': os.path.join(work_dir(), f'ranking.{A.lang}.jsonl'), 'judge': ENG}, ensure_ascii=False))


if A.mode == 'engine':
    print(json.dumps(ENG, ensure_ascii=False, indent=1))
else:
    if ENG['engine'] == 'none':
        sys.exit(ENG['warning'])
    warn_banner()
    {'single': single, 'inspect': inspect, 'calibrate': calibrate, 'pairs': pairs, 'rank': rank}[A.mode]()
    finish()
