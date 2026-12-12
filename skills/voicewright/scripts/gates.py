#!/usr/bin/env python3
"""gates.py: automatic checks before any judge (stdlib only).

Run:
  python3 -I gates.py --voice voice/ IN.jsonl -o OUT.jsonl [--attest] [--inspect] [--max-chars N]
                      [--bank work/bank.es.jsonl ...]

IN rows: {id, lang, cell?, text, kind?: personality|brand|interface, bank_expr?, source?}.
OUT rows: the row plus cuts[], flags[], loud, survives, and attest ("ok", "rare" or "untestable" with --attest).
  Cuts (write runs): form (length over the brief's `Max chars` or voice.md max_chars, digits or money signs when
  voice.md says `digits: cut`, straight quotes if the product cuts them, missing inverted marks in Spanish,
  metaphor emoji when emoji is reaction-only), the market card's cutting fence lists, the product's and the
  owner's ban lists, and the project's validator (voice.md `validator:`).
  Flags (kept, for the judge and the owner):
    S1 S3 S4 S8 S9 S13 S14   shapes (references/shapes.md); S1 skips a closing question ("¿Vamos?" is not a twist)
    missing_fact:            a fact the brief's `Must say:` line requires is not in the line (checked in every language)
    no_source: / demo_source: with --bank: the line's bank phrase is not in the bank, has no real evidence, or its
                             only evidence is a template or demo site. Flags, not cuts: the owner decides
    approved:<date>          the owner already approved this exact text (inspect: flag it only for a rule or a typo)
    rare:                    with --attest, word pairs or triples absent from both corpora. Placeholders, ICU
                             syntax and brand names are removed first. Never cuts: it did not separate approved
                             from rejected lines
  --inspect turns every cut into a flag (`rule:` prefix): existing text is reported, not removed.
Works without a voice folder (owner layer and generic checks only).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vwlib as V  # noqa: E402

CUT_LISTS = {'blocked', 'gender', 'partner', 'money', 'hard_ground', 'swearing', 'ban', 'fixed'}
EMOJI_RE = re.compile('[\U0001F300-\U0001FAFF☀-➿⭐❤]')
REACTION = set('😀😃😄😁😆😅😂🤣😊😇🙂🙃😉😌😍🥰😎🤩🥳😏😬🤭🤗🫠😳🥹🥲😮😯😲🤯🤨🫡🫶💛❤💚💙💜🧡👏🙌✨🎉👀🤝🙈💪👍')
LETTER = r'[^\W\d_]'


def has(text, pats):
    t = ' ' + re.sub(r'[^\w’\'\- ]', ' ', V.nfc(text).lower()) + ' '
    t = re.sub(r'\s+', ' ', t)
    hits = []
    for p in pats:
        try:
            if re.search(r'(?<!\w)' + p + r'(?!\w)', t):
                hits.append(p)
        except re.error:
            if p.lower() in t:
                hits.append(p)
    return hits


def form(r, st, max_chars):
    text, lang = r['text'], r.get('lang', '')
    cuts, flags = [], []
    plain = re.sub(r'\{[^{}]*\}', 'X', text)  # placeholders count as one character
    if max_chars and len(plain) > max_chars:
        cuts.append(f'length:{len(plain)}>{max_chars}')
    if r.get('kind', 'personality') != 'interface' and st.get('digits', 'allow') == 'cut' and \
            (re.search(r'\d', plain) or re.search(r'[$€£¥]', plain)):
        cuts.append('digit_or_money_sign')
    if st.get('straight_quotes', 'allow') == 'cut' and re.search(r'["\']', re.sub(r'\{[^{}]*\}', '', text)):
        cuts.append('straight_quote')
    if re.search(r'\s[-–—]\s', text):
        flags.append('spaced_dash')
    if lang == 'es':
        if '?' in text and text.count('¿') < text.count('?'):
            cuts.append('missing_¿')
        if '!' in text and text.count('¡') < text.count('!'):
            cuts.append('missing_¡')
    emo = [e for e in EMOJI_RE.findall(text)]
    pol = st.get('emoji', 'any')
    if emo and pol == 'none':
        cuts.append('emoji')
    elif pol == 'reaction-only':
        for e in emo:
            if e not in REACTION:
                cuts.append(f'emoji_metaphor:{e}')
    return cuts, flags


def is_loud(text):
    # Three capitals or more is shouting; two is usually an acronym ("IA", "OK", "PDF" excepted below).
    caps = [w for w in re.findall(r'\b[A-ZÁÉÍÓÚÑ]{3,}\b', re.sub(r'\{[^{}]*\}', '', text)) if w not in ACRONYMS]
    return bool(EMOJI_RE.findall(text)) or '!' in text or bool(caps)


ACRONYMS = {'PDF', 'URL', 'USD', 'EUR', 'PEN', 'MXN', 'COP', 'ARS', 'CLP', 'GPS', 'SMS', 'FAQ', 'API', 'NFC', 'QR', 'IVA',
            'RUC', 'DNI', 'ATM', 'PIN', 'APP', 'ONG', 'EEUU', 'USA', 'UK'}


def words(s):
    return re.findall(LETTER + r"+(?:['’]" + LETTER + r'+)*', V.nfc(s).lower())


def shapes(text, lang):
    f = []
    text = EMOJI_RE.sub('', text).strip()  # an emoji after the full stop is not a second sentence
    sents = [s.strip() for s in re.split(r'(?<=[.!?…])\s+', text.strip()) if s.strip()]
    if len(sents) >= 2 and len(words(sents[-1])) <= 3 and len(words(text)) > 5 and not sents[-1].rstrip('.…').endswith('?'):
        f.append('S1:short_final_sentence')  # a closing question ("¿Vamos?", "Shall we?") is an invitation, not a twist
    low = text.strip().lower()
    if re.match(r'^(no|not|it\'s not|it wasn\'t|this isn\'t|nicht|pas|ce n\'est pas)\b[^.]*\.\s+\S', low):
        f.append('S3:not_x_y')
    w = words(text)
    for i in range(len(w) - 2):
        if len(w[i]) >= 4 and w[i] == w[i + 2]:
            f.append('S4:repetition')
            break
    if re.search(r'(\b\w+\b)[^.]*\.\s*(y|and|et|und|en) otra|again\. and again', low):
        f.append('S4:triple')
    if lang == 'es':
        if re.search(r'\b(tú|ti)[.!?…]*\s*\S{0,3}$', low):
            f.append('S9:stressed_tú_end')
        if re.match(r'^[¡¿]?eso\b', low) and not re.match(r'^¡eso!', low):
            f.append('S9:eso_subject')
    for pat in VAGUE.get(lang, []) + VAGUE['*']:
        m = re.search(pat, low)
        if m:
            f.append(f'S13:vague_object "{m.group(0).strip()}"')
            break
    return f


# A verb with an "it" that has no object in the line reads as innuendo or nonsense on a lock screen.
VAGUE = {
    'es': [r'\b(?:lo|la) (?:hacemos|hago|haces|hacés|hagamos|hacemos juntos)\b', r'\bhag[aá]moslo\b', r'\bhacerlo\b',
           r'\bl(?:o|a) que (?:t[uú]|ya) sabes\b', r'\bconmigo\b.*\b(?:algo|cosita)\b', r'\b(?:algo|una cosita) conmigo\b'],
    'en': [r'\b(?:do|doing|did) it\b(?! (?:again|later|today|tomorrow|now|right))', r"\blet'?s do it\b",
           r'\b(?:a|one) (?:tiny |little |small |quick )?thing with me\b', r'\bwith me\b.*\bthing\b'],
    '*': [],
}


def repeated_phrases(rows, n_min=3, share=0.25):
    """S14: a 3-to-5-word phrase used in many lines of one group (a coined phrase the writer leaned on)."""
    hits = {}
    lines = [(r, words(r['text'])) for r in rows]
    for n in (5, 4, 3):
        count = Counter()
        for r, w in lines:
            count.update({' '.join(w[i:i + n]) for i in range(len(w) - n + 1)})
        for g, c in count.items():
            if not any(len(x) >= 4 for x in g.split()):
                continue  # only function words ("si ya lo"): not a coinage
            if c >= max(n_min, int(len(rows) * share + 0.999)) and not any(g in h for h in hits):
                hits[g] = c
    return hits


def opener(text):
    w = words(text)
    return ' '.join(w[:2]) if len(w) >= 2 else ''


def run_validator(cmd, rows, root):
    if not cmd:
        return {}
    with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as tf:
        for r in rows:
            tf.write(json.dumps({k: r.get(k) for k in ('id', 'lang', 'cell', 'text')}, ensure_ascii=False) + '\n')
        path = tf.name
    try:
        p = subprocess.run(cmd.replace('{file}', path), shell=True, cwd=root, capture_output=True, text=True, timeout=900)
    finally:
        os.unlink(path)
    out = {}
    for line in p.stdout.splitlines():
        try:
            o = json.loads(line)
            out[o['id']] = o
        except (ValueError, KeyError):
            continue
    if p.returncode != 0 and not out:
        sys.stderr.write(f'validator failed (rc={p.returncode}); its checks were skipped:\n{p.stderr[-1500:]}\n')
    return out


def attest_flags(rows):
    here = os.path.dirname(os.path.abspath(__file__))
    with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as tf:
        for r in rows:
            tf.write(json.dumps({'id': r['id'], 'text': r['text'], 'lang': r.get('lang', 'en')}, ensure_ascii=False) + '\n')
        inp = tf.name
    outp = inp + '.out'
    subprocess.run([sys.executable, '-I', os.path.join(here, 'attest.py'), inp, '-o', outp], capture_output=True, text=True)
    res = {o['id']: o for o in V.read_jsonl(outp)} if os.path.exists(outp) else {}
    for p in (inp, outp):
        if os.path.exists(p):
            os.unlink(p)
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inp')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--voice')
    ap.add_argument('--attest', action='store_true')
    ap.add_argument('--inspect', action='store_true')
    ap.add_argument('--max-chars', type=int)
    ap.add_argument('--bank', action='append', default=[], help='bank JSONL(s); enables the source checks')
    a = ap.parse_args()
    rows = V.read_jsonl(a.inp)
    st = V.settings(a.voice) if a.voice else {}
    max_chars = a.max_chars if a.max_chars is not None else int(st.get('max_chars', 0) or 0)
    root = V.repo_root(a.voice) if a.voice else os.getcwd()
    val = run_validator(st.get('validator', ''), rows, root)
    brands = V.brand_names(a.voice) if a.voice else []
    att = attest_flags([dict(r, text=V.attest_text(r['text'], brands)) for r in rows]) if a.attest else {}
    metas = V.brief_meta(a.voice)
    bank = {}
    for b in a.bank:
        for e in V.read_jsonl(b):
            bank[(e.get('lang', ''), V.norm(e.get('expr', '')))] = e
    approved = {}
    fences = {}
    bans = {}
    for r in rows:
        lang = r.get('lang', '')
        if lang not in fences:
            fences[lang] = V.fence_lists(a.voice, lang)
            bans[lang] = V.banlist(a.voice, lang)
            approved[lang] = V.approved_texts(a.voice, lang)
        cell = r.get('cell', '')
        meta = V.meta_for(cell, metas)
        cap = a.max_chars if a.max_chars is not None else meta.get('max_chars', max_chars)
        cuts, flags = form(r, st, None if r.get('kind') == 'interface' and not a.max_chars and 'max_chars' not in meta else cap)
        for fact in meta.get('must_say', []):
            if not re.search(fact, V.nfc(r['text']), re.I):
                flags.append(f'missing_fact:{fact}')
        if V.norm(r['text']) in approved[lang]:
            flags.append(f"approved:{approved[lang][V.norm(r['text'])] or 'yes'}")
        if a.bank and r.get('bank_expr'):
            e = bank.get((lang, V.norm(r['bank_expr'])))
            good, demo = V.evidence_strength(e) if e else (0, [])
            if demo and not good:
                flags.append(f"demo_source:{r['bank_expr']} (only {re.sub(r'^https?://', '', demo[0])[:60]})")
            elif not good:
                flags.append(f"no_source:{r['bank_expr']}" + ('' if e else ' (not in the bank)'))
        for name, (pats, cells, mode) in fences[lang].items():
            if cells and not any(cell.startswith(c) for c in cells):
                continue
            hit = has(r['text'], pats)
            if hit:
                cut = mode == 'cut' or (mode is None and name in CUT_LISTS)
                (cuts if cut else flags).append(f'{name}:{hit[0]}')
        hit = has(r['text'], bans[lang])
        if hit:
            cuts.append(f'ban:{hit[0]}')
        if r['id'] in val and not val[r['id']].get('ok', True):
            cuts += [f'validator:{p}' for p in val[r['id']].get('problems', ['failed'])]
        if r.get('kind', 'personality') != 'interface':
            flags += shapes(r['text'], lang)
        if r['id'] in att:
            rare = att[r['id']].get('yt_unattested_both') or []
            if r.get('kind', 'personality') == 'personality':  # on interface and brand copy it is noise (names, hours)
                for g in rare:
                    flags.append(f'rare:{g}')
            r['attest'] = 'untestable' if att[r['id']].get('testable') is False else ('rare' if rare else 'ok')
        if a.inspect:
            flags = [f'rule:{c}' for c in cuts] + flags
            cuts = []
        r.update(cuts=cuts, flags=flags, loud=is_loud(r['text']), survives=not cuts)
    # A repeated opener in a cell is a flag on every row that shares it (S8).
    by, cells = defaultdict(list), defaultdict(list)
    for r in rows:
        if r.get('kind', 'personality') != 'interface':
            by[(r.get('lang'), r.get('cell'), opener(r['text']))].append(r)
        if r.get('kind', 'personality') == 'personality':  # brand copy repeats its facts on purpose
            cells[(r.get('lang'), r.get('cell'))].append(r)
    for (lang, cell, op), group in by.items():
        if op and len(group) >= 3:
            for r in group:
                r['flags'].append(f'S8:opener "{op}" x{len(group)}')
    # A phrase repeated across a group (S14): the writer leaned on a coinage ("today's small step" in 12 of 24).
    # Wording the brief or voice.md asks for (a stand-in like "tu hábito") is meant to repeat.
    asked = ' ' + ' '.join(words(V.briefs_text(a.voice) + ' ' + V.read_text(os.path.join(a.voice, 'voice.md')))) + ' ' \
        if a.voice else ' '
    for key, group in cells.items():
        reps = sorted(((g, c) for g, c in repeated_phrases(group).items() if f' {g} ' not in asked),
                      key=lambda x: (-x[1], -len(x[0])))
        for r in group:
            w = ' ' + ' '.join(words(r['text'])) + ' '
            hit = next(((g, c) for g, c in reps if f' {g} ' in w), None)
            if hit:
                r['flags'].append(f'S14:repeated "{hit[0]}" x{hit[1]}/{len(group)}')
    V.write_jsonl(a.out, rows)
    cut_reasons = Counter(c.split(':')[0] for r in rows for c in r['cuts'])
    flag_reasons = Counter(f.split(':')[0] for r in rows for f in r['flags'])
    print(json.dumps({'rows': len(rows), 'survive': sum(r['survives'] for r in rows), 'cut_reasons': cut_reasons,
                      'flag_reasons': flag_reasons, 'validator': bool(st.get('validator')), 'attest': a.attest},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
