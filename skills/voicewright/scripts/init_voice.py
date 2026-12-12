#!/usr/bin/env python3
"""init_voice.py: scaffold a product's voice/ folder and seed the owner layer if missing (stdlib only).

Run:
  python3 -I init_voice.py <dir> --product "Bakery site" --lang en --lang es [--source en] [--brief hero --brief hours]

Creates <dir>/voice/ (voice.md, briefs/, markets/<lang>.md, taste/{taste.md, calibration.jsonl}, runs/,
.gitignore with `runs/*/work/`) from assets/templates/, and creates ~/.config/voicewright/owner-taste.md from
assets/owner-taste.seed.md when it does not exist. Never overwrites a file that exists.
Defaults: --product from package.json, pubspec.yaml or app.json, else the folder name (said so in the output);
owner_language from an `owner_language:` line in owner-taste.md, else the language of most of his verdicts, else
--source. Run folders go in <dir>/voice/runs/<yyyy-mm-dd>-<job>-<slug>/.
"""
import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vwlib as V  # noqa: E402

T = os.path.join(V.SKILL, 'assets', 'templates')


def put(path, text, made):
    if os.path.exists(path):
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    made.append(path)


def tpl(name, **kw):
    t = V.read_text(os.path.join(T, name))
    for k, v in kw.items():
        t = t.replace('{{' + k + '}}', v)
    return t


def guess_product(d):
    for name, rx in (('package.json', None), ('app.json', None), ('pubspec.yaml', r'^name:\s*(\S+)')):
        p = os.path.join(d, name)
        if not os.path.exists(p):
            continue
        if rx:
            m = re.search(rx, V.read_text(p), re.M)
            if m:
                return m.group(1), name
        else:
            try:
                j = json.loads(V.read_text(p))
            except ValueError:
                continue
            n = j.get('displayName') or j.get('name') or (j.get('expo') or {}).get('name')
            if n:
                return n, name
    return os.path.basename(os.path.abspath(d)), 'the folder name'


def owner_language(default):
    m = re.search(r'^owner_language:\s*(\w+)', V.read_text(os.path.join(V.OWNER, 'owner-taste.md')), re.M)
    if m:
        return m.group(1), 'owner-taste.md'
    langs = Counter(r.get('lang') for r in V.read_jsonl(os.path.join(V.OWNER, 'verdicts.jsonl')) if r.get('lang'))
    if langs:
        return langs.most_common(1)[0][0], 'the language of most of his verdicts'
    return default, 'the source language (no owner verdicts yet)'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('dir')
    ap.add_argument('--product', default='')
    ap.add_argument('--lang', action='append', default=[])
    ap.add_argument('--source')
    ap.add_argument('--brief', action='append', default=[])
    a = ap.parse_args()
    langs = a.lang or ['en']
    source = a.source or langs[0]
    notes = []
    if a.product:
        product = a.product
    else:
        product, where = guess_product(a.dir)
        notes.append(f'product name "{product}" taken from {where}: fix it in voice.md if wrong')
    olang, owhere = owner_language(source)
    notes.append(f'owner_language {olang} (from {owhere})')
    v = os.path.join(os.path.abspath(a.dir), 'voice')
    made = []
    put(os.path.join(v, 'voice.md'), tpl('voice.md', PRODUCT=product, LANGS=', '.join(langs), SOURCE=source,
                                         OWNER_LANG=olang), made)
    for b in a.brief:
        put(os.path.join(v, 'briefs', f'{b}.md'), tpl('brief.md', ID=b), made)
    os.makedirs(os.path.join(v, 'briefs'), exist_ok=True)
    for lang in langs:
        put(os.path.join(v, 'markets', f'{lang}.md'), tpl('market-card.md', LANG=lang), made)
    put(os.path.join(v, 'taste', 'taste.md'), tpl('taste.md', PRODUCT=product), made)
    put(os.path.join(v, 'taste', 'calibration.jsonl'), '', made)
    os.makedirs(os.path.join(v, 'runs'), exist_ok=True)
    put(os.path.join(v, '.gitignore'), '# voicewright: bulky work files of each run (drafts, judgments, scratch)\nruns/*/work/\n', made)
    if not a.brief:
        notes.append('no briefs yet: add one per moment or surface (--brief <id>, or by hand from assets/templates/brief.md)')
    ot = os.path.join(V.OWNER, 'owner-taste.md')
    if not os.path.exists(ot):
        os.makedirs(V.OWNER, exist_ok=True)
        shutil.copyfile(os.path.join(V.SKILL, 'assets', 'owner-taste.seed.md'), ot)
        made.append(ot + ' (seed: tell the owner)')
    print('\n'.join(made) if made else 'nothing to create: everything exists')
    for n in notes:
        print('note: ' + n)


if __name__ == '__main__':
    main()
