#!/usr/bin/env python3
"""writer_pack.py: the one document a writer gets, with nothing in it a writer must not see (stdlib only).

Run:
  python3 -I writer_pack.py --voice voice/ --lang es --run voice/runs/<run> --cells evening-default,evening-tired \
      [--exemplars work/exemplars.jsonl] [--fits invite] [--slice 1/2] -o work/writer.es.<slice>.md

--fits keeps the bank phrases for this writer's moments; --slice k/n splits what is left between n writers, so
no two writers build on the same phrases (the research's main source of range).

It assembles, in this order: the brief rendered into the target language (work/brief.<lang>.md, else the
master briefs for the cells, marked as such), who speaks and the personality core and hard rules from voice.md
(no Settings), the market card without its fence lists, the product's taste principles and "what approved lines
share" (sections 1-2 of taste.md), the owner's principles (owner-taste.md), the shapes to avoid, the bank
slice for these cells, and real examples: the bank's message quotes (tweets, forum posts) FIRST, then real shops'
and apps' own site wording (for brand copy), then corpus sentences (subtitles) as a fallback. Quotes and film
lines with swearing are left out.

What is taken out: every rejected or edited-away line. Sections about rejected lines go whole (`## 3. Why each
rejected line fails`, `## 4. Weak signals`, any heading with "rejected"); on other lines, the text after
"Rejected:" / "Negative:" / "Rechazad" up to the next "Approved:" / "Positive:", and "rejected `X` vs approved
`Y`" becomes "approved `Y`". Writers seeing a rejected line copy its shape; that is why. Write negatives in
taste files after one of those markers so this script can find them (voice-folder.md).
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vwlib as V  # noqa: E402

NEG_HEAD = re.compile(r'reject|rechaz|why each|weak signal|cut lines|calibration', re.I)
NEG_START = re.compile(r'(?:\(?\b(?:Rejected|Negative|Rechazad[oa]s?|Bad|Not approved)\b\)?\s*:)', re.I)
POS_START = re.compile(r'\b(?:Approved|Positive|Aprobad[oa]s?|Good)\b\s*:', re.I)
PAIR = re.compile(r'rejected\s+`[^`]*`\s+vs\.?\s+approved\s+(`[^`]*`)', re.I)
MESSAGE_SOURCES = ('tweet', 'hn', 'forum', 'post', 'reddit', 'whatsapp', 'chat', 'review', 'comment')
SITE_SOURCES = ('site', 'web', 'shop', 'store', 'listing', 'menu')
# Quotes and film lines with swearing or slurs never reach a writer (they set the register, and they leak).
PROFANE = re.compile(r'\b(?:mierda|puta|puto|put[ao]s|carajo|coño|joder|pendej[ao]s?|cabr[oó]n|verga|chingad[ao]|chinga|'
                     r'culero|weón|huev[oó]n|concha|marica|maricón|gilipollas|fuck\w*|shit\w*|bitch\w*|asshole|dick|'
                     r'cunt|bastard|damn|wtf|nigg\w*|fag\w*|retard\w*)\b', re.I)


def strip_negatives(md):
    out, skip_level = [], None
    for line in md.splitlines():
        h = re.match(r'^(#+)\s+(.*)', line)
        if h:
            level = len(h.group(1))
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if skip_level is None and NEG_HEAD.search(h.group(2)):
                skip_level = level
                continue
        if skip_level is not None:
            continue
        line = PAIR.sub(r'approved \1', line)
        m = NEG_START.search(line)
        while m:
            rest = line[m.end():]
            p = POS_START.search(rest)
            line = line[:m.start()].rstrip() + ((' ' + rest[p.start():]) if p else '')
            m = NEG_START.search(line)
        if re.match(r'^\s*\|', line) and re.search(r'\b(rejected|edited|✗)\b', line, re.I):
            continue
        out.append(line)
    text = '\n'.join(out)
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def section(md, pattern, drop=False):
    """Keep (or drop) `## ` sections whose heading matches."""
    parts = re.split(r'(?m)^(?=## )', md)
    keep = [p for p in parts if bool(re.match(r'## .*(' + pattern + ')', p, re.I)) != drop or not p.startswith('## ')]
    return ''.join(keep)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--voice', required=True)
    ap.add_argument('--lang', required=True)
    ap.add_argument('--run', required=True)
    ap.add_argument('--cells', required=True, help='comma-separated cell ids for this writer')
    ap.add_argument('--exemplars', help='exemplars.py --batch output; keys <lang>-<cell> or <cell>')
    ap.add_argument('--bank', help='default: <run>/work/bank.<lang>.jsonl')
    ap.add_argument('--fits', help='only bank phrases whose `fits` include one of these (comma-separated)')
    ap.add_argument('--slice', help='k/n: this writer gets every n-th phrase starting at k (1-based), so writers differ')
    ap.add_argument('-o', '--out', required=True)
    a = ap.parse_args()
    cells = [c.strip() for c in a.cells.split(',') if c.strip()]
    work = os.path.join(a.run, 'work')
    docs = []
    brief = V.read_text(os.path.join(work, f'brief.{a.lang}.md'))
    if brief:
        docs.append(('THE BRIEF', brief))
    else:
        docs.append(('THE BRIEF (master language: understand the meaning, never copy wording)', V.briefs_text(a.voice, cells)))
    voice = section(V.read_text(os.path.join(a.voice, 'voice.md')), 'settings', drop=True)
    docs.append(('WHO SPEAKS, THE PERSONALITY, THE HARD RULES', strip_negatives(voice)))
    mk = section(V.read_text(os.path.join(a.voice, 'markets', f'{a.lang}.md')), 'fence lists', drop=True)
    if mk:
        docs.append((f'HOW THE PRODUCT SOUNDS IN THIS LANGUAGE ({a.lang})', strip_negatives(mk)))
    taste = V.read_text(os.path.join(a.voice, 'taste', 'taste.md'))
    if taste:
        docs.append(("THE OWNER'S TASTE FOR THIS PRODUCT", strip_negatives(taste)))
    owner = V.read_text(os.path.join(V.OWNER, 'owner-taste.md'))
    if owner:
        docs.append(("THE OWNER'S TASTE FOR ANY PRODUCT", strip_negatives(owner)))
    shapes = V.read_text(os.path.join(V.SKILL, 'references', 'shapes.md'))
    docs.append(('SHAPES NOT TO DEFAULT TO', section(shapes, 'how to use', drop=True)))
    bank = [e for e in V.read_jsonl(a.bank or os.path.join(work, f'bank.{a.lang}.jsonl')) if V.evidence_strength(e)[0]]
    if a.fits:  # a phrase with no real source is never offered to writers (above); here, only this writer's moments
        want = {x.strip() for x in a.fits.split(',') if x.strip()}
        bank = [e for e in bank if not e.get('fits') or want & set(e['fits'])]
    if a.slice:
        k, n = (int(x) for x in a.slice.split('/'))
        bank = [e for i, e in enumerate(bank) if i % n == k - 1]
    msgs, sites, rows = [], [], []
    for e in bank:
        ev = [x for x in e.get('evidence') or [] if isinstance(x, dict)]
        rows.append(f"- {e.get('expr')}: {e.get('meaning', '')}" + (f" (reach: {e['reach']})" if e.get('reach') else ''))
        for x in ev:
            q = x.get('quote') or x.get('text') or ''
            src = (x.get('source') or '').lower()
            if not q or PROFANE.search(q) or (x.get('url') and V.DEMO_SITE.search(x['url'])):
                continue
            if any(t in src for t in MESSAGE_SOURCES):
                msgs.append(f'- {q}')
            elif any(t in src for t in SITE_SOURCES):
                sites.append(f'- {q}')
    docs.append(('PHRASE BANK (build every line on one of these, and name it)', '\n'.join(rows) or '(empty: harvest first)'))
    if sites:
        docs.append(('HOW REAL SHOPS AND APPS WRITE THIS ON THEIR OWN SITES (register and plainness, never wording to copy)',
                     '\n'.join(list(dict.fromkeys(sites))[:30])))
    ex = []
    if a.exemplars:
        for r in V.read_jsonl(a.exemplars):
            k = r.get('key', '')
            if r.get('lang', a.lang) == a.lang and any(k in (c, f'{a.lang}-{c}') for c in cells):
                ex += [x for x in r.get('exemplars', []) if not PROFANE.search(x)]
    if msgs or ex:
        docs.append(('HOW PEOPLE REALLY SAY THINGS (real messages first, then film dialogue: tone and rhythm only, '
                     'never content to copy)', '\n'.join(list(dict.fromkeys(msgs))[:30] + [f'- {x}' for x in dict.fromkeys(ex)][:30])))
    out = '\n\n'.join(f'===== {t} =====\n{d.strip()}' for t, d in docs if d and d.strip())
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(out + '\n')
    print(json.dumps({'out': a.out, 'chars': len(out), 'bank_phrases': len(rows), 'message_quotes': len(msgs),
                      'site_quotes': len(sites),
                      'corpus_examples': len(ex)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
