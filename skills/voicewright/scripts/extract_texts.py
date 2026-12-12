#!/usr/bin/env python3
"""extract_texts.py: pull user-facing texts out of string files (stdlib only).

Run:
  python3 -I extract_texts.py app_es.arb --lang es -o texts.es.jsonl [--source app_en.arb]
         [--kind-rules "mascot|voice|celebrat|nudge=personality"] [--keys "^(onb|home)"] [--sample 80 --seed 1] [--git]

Reads: ARB and JSON (flat or nested; @key descriptions become context), Apple .strings, gettext .po,
Android strings.xml, HTML (visible text of headings, paragraphs, buttons, links, labels, list items, title,
alt, placeholder), Markdown (paragraphs and headings).
Writes JSONL rows: {id, lang, text, kind, context, source_text?, file}.
kind is a guess: personality when a key or description matches --kind-rules; brand for a website's or store
listing's own copy (headings and paragraphs of HTML and Markdown, keys like hero, tagline, about, listing);
interface otherwise. Fix it by reading the keys. --sample picks a spread across key prefixes (areas), not the
first N.
--git adds `history` to each row: the last commit that added or changed that exact text (date, hash, subject),
from `git log -S`. Read it before flagging: a text changed on purpose ("owner's wording", "approved", a review
round) needs a stronger reason to flag than one nobody looked at.
"""
import argparse
import html.parser
import json
import os
import random
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

DEFAULT_PERSONALITY = r'mascot|voice|celebrat|milestone|nudge|streak|joke|tease|roast|personality|motivat'
DEFAULT_BRAND = r'hero|tagline|slogan|headline|about|listing|promo|marketing|subtitle_store|store_desc'
BRAND_TAGS = {'h1', 'h2', 'h3', 'h4', 'p', 'li', 'title', 'heading', 'paragraph', 'blockquote'}


def flat_json(d, prefix=''):
    out = {}
    for k, v in d.items():
        key = f'{prefix}.{k}' if prefix else k
        if isinstance(v, dict) and not k.startswith('@'):
            out.update(flat_json(v, key))
        elif isinstance(v, str) and not k.startswith('@'):
            out[key] = v
    return out


def read_json(path):
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    texts = flat_json(d)
    ctx = {}
    for k, v in d.items():
        if k.startswith('@') and not k.startswith('@@') and isinstance(v, dict) and v.get('description'):
            ctx[k[1:]] = v['description']
    return [(k, t, ctx.get(k, '')) for k, t in texts.items() if not k.startswith('@@')]


def read_strings(path):
    raw = open(path, 'rb').read()
    txt = raw.decode('utf-16') if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else raw.decode('utf-8')
    out, comment = [], ''
    for m in re.finditer(r'/\*(.*?)\*/|"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;', txt, re.S):
        if m.group(1) is not None:
            comment = m.group(1).strip()
        else:
            out.append((m.group(2), m.group(3).encode().decode('unicode_escape', 'ignore') if '\\u' in m.group(3) else m.group(3).replace('\\"', '"').replace('\\n', '\n'), comment))
            comment = ''
    return out


def read_po(path):
    out, ctx, msgid, msgstr, cur = [], '', None, None, None
    for line in open(path, encoding='utf-8'):
        line = line.rstrip('\n')
        if line.startswith('#.'):
            ctx = line[2:].strip()
        elif line.startswith('msgid '):
            if msgid is not None and msgstr:
                out.append((msgid, msgstr, ctx))
                ctx = ''
            msgid, msgstr, cur = json.loads(line[6:]), '', 'id'
        elif line.startswith('msgstr '):
            msgstr, cur = json.loads(line[7:]), 'str'
        elif line.startswith('"') and cur:
            if cur == 'id':
                msgid += json.loads(line)
            else:
                msgstr += json.loads(line)
    if msgid and msgstr:
        out.append((msgid, msgstr, ctx))
    return out


def read_android(path):
    root = ET.parse(path).getroot()
    out = []
    for el in root:
        name = el.get('name', '')
        if el.tag == 'string' and el.get('translatable') != 'false':
            out.append((name, ''.join(el.itertext()).strip().replace("\\'", "'"), ''))
        elif el.tag == 'plurals':
            for it in el:
                out.append((f"{name}.{it.get('quantity')}", ''.join(it.itertext()).strip(), 'plural'))
        elif el.tag == 'string-array':
            for i, it in enumerate(el):
                out.append((f'{name}[{i}]', ''.join(it.itertext()).strip(), ''))
    return out


class HTMLText(html.parser.HTMLParser):
    KEEP = {'title', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'button', 'a', 'label', 'li', 'figcaption', 'summary',
            'th', 'td', 'blockquote', 'span', 'small', 'strong', 'em'}
    SKIP = {'script', 'style', 'noscript', 'svg', 'code', 'pre'}

    def __init__(self):
        super().__init__()
        self.stack, self.out, self.buf, self.skip = [], [], [], 0

    def flush(self):
        t = re.sub(r'\s+', ' ', ''.join(self.buf)).strip()
        if t and self.stack:
            self.out.append((self.stack[-1], t))
        self.buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ('alt', 'placeholder', 'aria-label', 'title'):
            if a.get(k):
                self.out.append((f'{tag}@{k}', a[k]))
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.KEEP and tag not in ('span', 'strong', 'em', 'small', 'a'):
            self.flush()
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.KEEP and tag not in ('span', 'strong', 'em', 'small', 'a') and self.stack:
            self.flush()
            self.stack.pop()

    def handle_data(self, data):
        if not self.skip and self.stack:
            self.buf.append(data)


def read_html(path):
    p = HTMLText()
    p.feed(open(path, encoding='utf-8').read())
    p.flush()
    return [(f'{tag}#{i}', t, tag) for i, (tag, t) in enumerate(p.out)]


def read_md(path):
    out, i = [], 0
    for block in re.split(r'\n\s*\n', open(path, encoding='utf-8').read()):
        b = block.strip()
        if not b or b.startswith(('```', '<!--', '|', '---')):
            continue
        tag = 'heading' if b.startswith('#') else 'paragraph'
        b = re.sub(r'^#+\s*', '', b)
        b = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', b)
        b = re.sub(r'[*_`]', '', b)
        out.append((f'{tag}#{i}', re.sub(r'\s+', ' ', b), tag))
        i += 1
    return out


def read_any(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.arb', '.json'):
        return read_json(path)
    if ext == '.strings':
        return read_strings(path)
    if ext in ('.po', '.pot'):
        return read_po(path)
    if ext == '.xml':
        return read_android(path)
    if ext in ('.html', '.htm'):
        return read_html(path)
    if ext in ('.md', '.markdown', '.txt'):
        return read_md(path)
    sys.exit(f'unsupported file type: {path}')


def history(path, text):
    """The last commit that added or removed this exact text in this file, or '' outside git."""
    import subprocess
    d = os.path.dirname(os.path.abspath(path))
    try:
        p = subprocess.run(['git', '-C', d, 'log', '-1', '--date=short', '--format=%ad %h %s', '-S', text, '--',
                            os.path.abspath(path)], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return p.stdout.strip() if p.returncode == 0 else ''


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--lang', required=True)
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--source', help='the source-language file with the same keys (meaning reference only)')
    ap.add_argument('--kind-rules', default=f'{DEFAULT_PERSONALITY}=personality')
    ap.add_argument('--keys', help='regex: keep only matching keys')
    ap.add_argument('--sample', type=int)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--git', action='store_true', help='add the last commit that touched each text')
    a = ap.parse_args()
    src_rows = read_any(a.source) if a.source else []
    src = {k: t for k, t, _ in src_rows}
    src_ctx = {k: c for k, _, c in src_rows if c}
    pat, _, kind = a.kind_rules.rpartition('=')
    kind_re = re.compile(pat or DEFAULT_PERSONALITY, re.I)
    rows = []
    for path in a.files:
        for key, text, ctx in read_any(path):
            ctx = ctx or src_ctx.get(key, '')
            if not text or not re.search(r'[^\W\d_]', text):
                continue
            if a.keys and not re.search(a.keys, key):
                continue
            web = path.lower().endswith(('.html', '.htm', '.md', '.markdown'))
            if kind_re.search(key + ' ' + ctx):
                k = kind or 'personality'
            elif re.search(DEFAULT_BRAND, key + ' ' + ctx, re.I) or (web and ctx in BRAND_TAGS):
                k = 'brand'
            else:
                k = 'interface'
            r = {'id': key, 'lang': a.lang, 'text': text, 'kind': k, 'context': ctx, 'file': os.path.basename(path),
                 '_path': path}
            if key in src:
                r['source_text'] = src[key]
            rows.append(r)
    if a.sample and len(rows) > a.sample:
        rnd = random.Random(a.seed)
        areas = defaultdict(list)
        for r in rows:
            areas[re.match(r'[a-z]+|[^A-Z._\[#]+', r['id']).group(0) if re.match(r'[a-z]+', r['id']) else r['id'][:4]].append(r)
        for v in areas.values():
            rnd.shuffle(v)
        picked, i = [], 0
        while len(picked) < a.sample:
            took = False
            for v in areas.values():
                if i < len(v) and len(picked) < a.sample:
                    picked.append(v[i])
                    took = True
            if not took:
                break
            i += 1
        rows = picked
    for r in rows:
        path = r.pop('_path')
        if a.git:
            r['history'] = history(path, r['text'])
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    kinds = defaultdict(int)
    for r in rows:
        kinds[r['kind']] += 1
    print(json.dumps({'texts': len(rows), 'kinds': kinds, 'out': a.out}, ensure_ascii=False))


if __name__ == '__main__':
    main()
