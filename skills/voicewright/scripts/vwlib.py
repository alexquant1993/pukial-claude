"""Shared helpers for voicewright scripts (stdlib only): the voice folder, the owner layer, the judge engine."""
import glob
import json
import os
import re
import shutil
import subprocess
import time
import unicodedata

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER = os.environ.get('VOICEWRIGHT_HOME') or os.path.expanduser('~/.config/voicewright')
RULES_CAP = 40000


# ---------- text helpers ----------

def nfc(s):
    return unicodedata.normalize('NFC', s or '')


def norm(s):
    s = nfc(s).lower()
    s = re.sub(r'[‘’“”"\'`¿?¡!.,:;()…\-]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def read_text(path, cap=None):
    try:
        with open(path, encoding='utf-8') as f:
            t = f.read()
    except FileNotFoundError:
        return ''
    return t[:cap] if cap else t


def read_jsonl(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        return [json.loads(l) for l in f if l.strip()]


def write_jsonl(path, rows, mode='w'):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    with open(path, mode, encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


# ---------- the voice folder ----------

def settings(voice_dir):
    """`key: value` lines under `## Settings` in voice.md (comments after # dropped)."""
    out = {}
    if not voice_dir:
        return out
    t = read_text(os.path.join(voice_dir, 'voice.md'))
    m = re.search(r'^## Settings\s*$(.*?)(?=^## |\Z)', t, re.M | re.S)
    if not m:
        return out
    for line in m.group(1).splitlines():
        line = line.strip().strip('`')
        if not line or line.startswith(('```', '<!--')):
            continue
        line = re.sub(r'\s+#.*$', '', line)
        if ':' in line:
            k, v = line.split(':', 1)
            if re.fullmatch(r'[a-z_]+', k.strip()):
                out[k.strip()] = v.strip()
    return out


def repo_root(voice_dir):
    """The project root the voice folder belongs to (rules_files and validators are relative to it)."""
    d = os.path.abspath(voice_dir)
    cur = d
    while cur != os.path.dirname(cur):
        if os.path.exists(os.path.join(cur, '.git')):
            return cur
        cur = os.path.dirname(cur)
    return os.path.dirname(d)


def fence_lists(voice_dir, lang):
    """Parse `## Fence lists` in markets/<lang>.md -> {name: (patterns, cells or None, mode)}.
    A heading may carry modifiers in brackets: `### milestone_time (cells: m7,m30; cut)`. mode is 'cut', 'flag' or
    None (None: the list's name decides, see gates.CUT_LISTS)."""
    out = {}
    if not voice_dir:
        return out
    t = read_text(os.path.join(voice_dir, 'markets', f'{lang}.md'))
    m = re.search(r'^## Fence lists\s*$(.*?)(?=^## |\Z)', t, re.M | re.S)
    if not m:
        return out
    name = None
    for line in m.group(1).splitlines():
        h = re.match(r'^###\s+([a-z_]+)\s*(?:\(([^)]*)\))?', line.strip())
        if h:
            name, cells, mode = h.group(1), None, None
            for part in re.split(r'[;]', h.group(2) or ''):
                part = part.strip()
                if part.startswith('cells:'):
                    cells = tuple(c.strip() for c in part[6:].split(',') if c.strip())
                elif part in ('cut', 'flag'):
                    mode = part
            out[name] = ([], cells, mode)
            continue
        s = line.strip()
        if name and s and not s.startswith(('#', '```', '<!--')):
            s = re.sub(r'\s+#.*$', '', s).strip('`').strip()
            if s:
                out[name][0].append(s)
    return out


def banlist(voice_dir, lang):
    pats = []
    for p in ([os.path.join(voice_dir, 'taste', f'banlist.{lang}.txt')] if voice_dir else []) + \
             [os.path.join(OWNER, f'banlist.{lang}.txt')]:
        for line in read_text(p).splitlines():
            s = line.strip()
            if s and not s.startswith('#'):
                pats.append(s)
    return pats


def briefs_text(voice_dir, ids=None):
    if not voice_dir:
        return ''
    parts = []
    for p in sorted(glob.glob(os.path.join(voice_dir, 'briefs', '*.md'))):
        bid = os.path.splitext(os.path.basename(p))[0]
        text = read_text(p)
        # A brief covers the cells named on a `Cells:` line near its top, else cells starting with its file name.
        m = re.search(r'^\**Cells:?\**:?\s*(.+)$', '\n'.join(text.splitlines()[:15]), re.M | re.I)
        prefixes = [c.strip(' `*') for c in m.group(1).split(',')] if m else [bid]
        if ids and not any(i == pre or i.startswith(pre + '-') for i in ids for pre in prefixes if pre):
            continue
        parts.append(f'--- brief {bid} ---\n' + text)
    return '\n\n'.join(parts)


def brief_meta(voice_dir):
    """Per-brief settings from the lines near each brief's top: [(prefixes, {'max_chars': int, 'must_say': [regex]})].
    `Max chars: 60` caps that brief's cells (over voice.md max_chars); `Must say: 7; 8; martes|Tuesday` lists the
    facts every line of those cells must carry, in any language (one regex per item, `;` between items)."""
    out = []
    if not voice_dir:
        return out
    for p in sorted(glob.glob(os.path.join(voice_dir, 'briefs', '*.md'))):
        bid = os.path.splitext(os.path.basename(p))[0]
        head = '\n'.join(read_text(p).splitlines()[:20])
        m = re.search(r'^\**Cells:?\**:?\s*(.+)$', head, re.M | re.I)
        prefixes = [c.strip(' `*') for c in m.group(1).split(',') if c.strip(' `*')] if m else [bid]
        meta = {}
        m = re.search(r'^\**Max chars:?\**:?\s*(\d+)', head, re.M | re.I)
        if m:
            meta['max_chars'] = int(m.group(1))
        m = re.search(r'^\**Must say:?\**:?\s*(.+)$', head, re.M | re.I)
        if m:
            meta['must_say'] = [x.strip(' `') for x in m.group(1).split(';') if x.strip(' `')]
        if meta:
            out.append((prefixes, meta))
    return out


def meta_for(cell, metas):
    """The settings of the brief whose prefix matches the cell most closely (hero-sub-1 goes to hero-sub, not hero)."""
    best, out = -1, {}
    for prefixes, meta in metas:
        for p in prefixes:
            if (cell == p or cell.startswith(p + '-')) and len(p) > best:
                best, out = len(p), meta
    return out


def brand_names(voice_dir):
    st = settings(voice_dir)
    names = [x.strip() for x in st.get('brand_names', '').split(',') if x.strip()]
    if st.get('product'):
        names.append(st['product'])
    return sorted(set(names), key=len, reverse=True)


def _icu_other(text):
    """Replace each ICU plural/select block with its `other` branch (or its first branch)."""
    out, i = [], 0
    pat = re.compile(r'\{\s*\w+\s*,\s*(?:plural|select|selectordinal)\s*,', re.I)
    while True:
        m = pat.search(text, i)
        if not m:
            out.append(text[i:])
            return ''.join(out)
        out.append(text[i:m.start()])
        depth, j = 1, m.end()
        while j < len(text) and depth:
            depth += {'{': 1, '}': -1}.get(text[j], 0)
            j += 1
        body = text[m.end():j - 1]
        branches = re.findall(r'(=?\w+)\s*\{((?:[^{}]|\{[^{}]*\})*)\}', body)
        pick = dict(branches).get('other') or (branches[0][1] if branches else '')
        out.append(' ' + pick.replace('#', ' . ') + ' ')
        i = j


def attest_text(text, brands=()):
    """The words of a line as a corpus would see them: ICU blocks reduced to one branch, placeholders and brand
    names turned into breaks (so no word pair is built across them)."""
    t = _icu_other(nfc(text))
    t = re.sub(r'\{[^{}]*\}|%(?:\d\$)?[sd@]|\$\w+|<[^>]+>', ' . ', t)
    for b in brands:
        t = re.sub(r'(?<!\w)' + re.escape(b) + r'(?!\w)', ' . ', t, flags=re.I)
    return re.sub(r'\s+', ' ', t).strip()


def approved_texts(voice_dir, lang):
    """{normalised text: date} of texts the owner approved: the product's calibration set and, for this product,
    the owner layer's verdicts."""
    out = {}
    prod = settings(voice_dir).get('product', '') if voice_dir else ''
    rows = read_jsonl(os.path.join(voice_dir, 'taste', 'calibration.jsonl')) if voice_dir else []
    rows += [r for r in read_jsonl(os.path.join(OWNER, 'verdicts.jsonl')) if prod and r.get('product') == prod]
    for r in rows:
        if r.get('lang') == lang and r.get('verdict') == 'approved' and r.get('text'):
            out[norm(r['text'])] = r.get('date', '')
    return out


# Template, demo and builder sites: a phrase seen only there is not evidence that people write it.
DEMO_SITE = re.compile(r'(?:\.vercel\.app|\.netlify\.app|\.github\.io|\.pages\.dev|\.herokuapp\.com|\.glitch\.me|'
                       r'\.wixsite\.com|\.webflow\.io|\.framer\.(?:website|app)|\.squarespace\.com|\.carrd\.co|'
                       r'\.myshopify\.com|\.wordpress\.com|\.blogspot\.|\.onrender\.com|\.repl\.co|\.replit\.app|'
                       r'\.surge\.sh|\.web\.app|\.firebaseapp\.com|themeforest|envato|templatemonster|codepen\.io|'
                       r'dribbble\.com|behance\.net|\bdemo\b|\btemplate|lorem|localhost)', re.I)


def evidence_strength(entry):
    """(usable evidence count, demo-only sources) for one bank entry. A count of 0, a missing url and quote, or a
    template/demo site does not count."""
    good, demo = 0, []
    for e in entry.get('evidence') or []:
        if not isinstance(e, dict):
            continue
        url = e.get('url', '') or ''
        if url and DEMO_SITE.search(url):
            demo.append(url)
            continue
        if e.get('count') not in (None, 0, '0') or e.get('present') is True or e.get('quote') or url:
            good += 1
    return good, demo


def redact(text, held_out):
    """Remove held-out lines (and backticked fragments of them) from a document."""
    if not held_out:
        return text
    held_norm = [norm(h) for h in held_out]
    for h in held_out:
        text = text.replace(h, '[held out]')

    def sub(m):
        frag = norm(m.group(1))
        if len(frag) >= 6 and any(frag in h for h in held_norm):
            return '`[held out]`'
        return m.group(0)

    text = re.sub(r'`([^`\n]+)`', sub, text)
    return '\n'.join(l for l in text.split('\n') if not ('[held out]' in l and l.lstrip().startswith('|')))


def context(voice_dir, lang, held_out=(), brief_ids=None, kind='personality'):
    """The documents the judge reads, as one string."""
    docs = []
    if voice_dir:
        st = settings(voice_dir)
        root = repo_root(voice_dir)
        docs.append(('THE VOICE (voice.md)', read_text(os.path.join(voice_dir, 'voice.md'))))
        for rf in [x.strip() for x in st.get('rules_files', '').split(',') if x.strip()]:
            p = rf if os.path.isabs(rf) else os.path.join(root, rf)
            t = read_text(p, RULES_CAP)
            if t:
                docs.append((f'PRODUCT RULES FILE {rf} (first {RULES_CAP} characters)', t))
        b = briefs_text(voice_dir, brief_ids)
        if b:
            docs.append(('BRIEFS', b))
        mk = read_text(os.path.join(voice_dir, 'markets', f'{lang}.md'))
        if mk:
            docs.append((f'MARKET CARD ({lang})', mk))
        tf = read_text(os.path.join(voice_dir, 'taste', 'taste.md'))
        if tf:
            docs.append(("THE OWNER'S TASTE FOR THIS PRODUCT", tf))
    ot = read_text(os.path.join(OWNER, 'owner-taste.md'))
    if ot:
        docs.append(("THE OWNER'S TASTE FOR ANY PRODUCT", ot))
    docs.append(('MACHINE-WRITING SHAPES TO KEEP OUT', read_text(os.path.join(SKILL, 'references', 'shapes.md'))))
    return '\n\n'.join(f'===== {t} =====\n{redact(d, list(held_out))}' for t, d in docs)


# ---------- judge engine ----------

def codex_model():
    """Newest gpt-<version>-sol in ~/.codex/models_cache.json; never astra."""
    forced = os.environ.get('VOICEWRIGHT_JUDGE_MODEL')
    if forced:
        return forced
    p = os.path.expanduser('~/.codex/models_cache.json')
    try:
        with open(p) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    items = d.get('models', d) if isinstance(d, dict) else d
    best = None
    for m in items if isinstance(items, list) else []:
        slug = (m.get('slug') or m.get('id') or m.get('model') or '') if isinstance(m, dict) else str(m)
        mm = re.fullmatch(r'gpt-(\d+(?:\.\d+)*)-sol', slug)
        if mm:
            v = tuple(int(x) for x in mm.group(1).split('.'))
            if best is None or v > best[0]:
                best = (v, slug)
    return best[1] if best else None


SAME_FAMILY = ('The judge is a Claude model, like the writer, so it shares the writer\'s blind spots: '
               'expect it to pass lines a native would cut. The owner\'s review carries more weight this time.')


def claude_engine(fallback_model='opus', model=None, why=''):
    if not shutil.which('claude'):
        return {'engine': 'none', 'model': None, 'warning': 'No judge available: the claude CLI is not on PATH.',
                'why': why or 'nothing to call'}
    return {'engine': 'claude', 'model': model or fallback_model, 'warning': SAME_FAMILY,
            'why': why or 'falling back to a different Claude model than the writer'}


def engine(fallback_model='opus', model=None, choice=None):
    """Pick the judge. choice: auto (default) | codex | claude, or VOICEWRIGHT_JUDGE_ENGINE."""
    choice = (choice or os.environ.get('VOICEWRIGHT_JUDGE_ENGINE') or 'auto').lower()
    if choice == 'claude':
        return claude_engine(fallback_model, model if model and 'gpt' not in model else None,
                             'Claude engine chosen (--engine claude or VOICEWRIGHT_JUDGE_ENGINE)')
    if shutil.which('codex'):
        m = model or codex_model()
        if m and 'astra' not in m:
            return {'engine': 'codex', 'model': m, 'warning': '',
                    'why': 'Codex CLI found; newest sol model from ~/.codex/models_cache.json',
                    'fallback_model': fallback_model}
    if choice == 'codex':
        return {'engine': 'none', 'model': None, 'warning': 'Codex was asked for, but no codex CLI or sol model was found.',
                'why': 'nothing to call'}
    return claude_engine(fallback_model, None, 'Codex CLI not found (or no sol model); falling back to a different '
                                               'Claude model than the writer')


# Codex errors that mean "this engine cannot answer now", not "this prompt failed".
UNAVAILABLE = re.compile(r'usage limit|rate.?limit|quota|too many requests|\b429\b|\b401\b|\b403\b|unauthori[sz]ed|'
                         r'not logged in|log ?in again|please log ?in|login required|authenticat|expired token|'
                         r'token (?:has )?expired|insufficient', re.I)
ERRLINE = re.compile(r'error|limit|quota|denied|unauthori|login|logged|fail|expired|invalid|refus', re.I)


class JudgeUnavailable(RuntimeError):
    """The engine itself cannot answer (out of quota, signed out): switch engines, do not retry the prompt."""


def real_error(*streams):
    """The lines of a CLI's output that carry the error, not the echoed prompt."""
    lines = [l.strip() for s in streams for l in (s or '').splitlines() if l.strip()]
    hits = [l for l in lines if ERRLINE.search(l) and len(l) < 600]
    return ' | '.join(dict.fromkeys(hits[-4:])) if hits else (' | '.join(lines[-3:])[-500:] or 'no output')


class Lock:
    def __init__(self, path, holder='voicewright', max_wait=3600):
        self.path, self.holder, self.max_wait = path, holder, max_wait

    def __enter__(self):
        if not self.path:
            return self
        t0 = time.time()
        while True:
            try:
                os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
                os.mkdir(self.path)
                with open(os.path.join(self.path, 'holder'), 'w') as f:
                    f.write(f'{self.holder} pid {os.getpid()} {time.strftime("%Y-%m-%d %H:%M:%S")}\n')
                return self
            except FileExistsError:
                if time.time() - t0 > self.max_wait:
                    raise RuntimeError(f'lock {self.path} busy for {self.max_wait}s')
                time.sleep(15)

    def __exit__(self, *a):
        if not self.path:
            return
        try:
            os.remove(os.path.join(self.path, 'holder'))
        except FileNotFoundError:
            pass
        try:
            os.rmdir(self.path)
        except OSError:
            pass


def _parse_json(txt):
    txt = re.sub(r'^```(json)?|```$', '', txt.strip(), flags=re.M).strip()
    try:
        return json.loads(txt)
    except ValueError:
        i, j = txt.find('{'), txt.rfind('}')
        return json.loads(txt[i:j + 1])


def call_judge(eng, prompt, schema, out_path, lock=None, holder='voicewright', effort='high', timeout=1800):
    """One judge call. Returns (parsed JSON, seconds). Saves prompt, output and a log next to out_path."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path + '.prompt.txt', 'w', encoding='utf-8') as f:
        f.write(prompt)
    if os.path.exists(out_path):
        os.remove(out_path)  # never read a stale answer from an earlier call
    t0 = time.time()
    if eng['engine'] == 'codex':
        scratch = os.path.join(os.path.dirname(os.path.abspath(out_path)), 'codex_scratch')
        os.makedirs(scratch, exist_ok=True)
        schema_path = out_path + '.schema.json'
        with open(schema_path, 'w') as f:
            json.dump(schema, f)
        with Lock(lock, holder):
            r = subprocess.run(
                ['codex', 'exec', '-m', eng['model'], '-c', f'model_reasoning_effort="{effort}"',
                 '-s', 'read-only', '--skip-git-repo-check', '--ephemeral', '-C', scratch,
                 '--output-schema', schema_path, '-o', out_path, '-'],
                input=prompt, text=True, capture_output=True, timeout=timeout)
        txt = read_text(out_path)
    elif eng['engine'] == 'claude':
        full = prompt + '\n\nReply with the JSON object only, no prose, matching this JSON schema:\n' + json.dumps(schema)
        r = subprocess.run(['claude', '-p', '--model', eng['model'], '--output-format', 'text'],
                           input=full, text=True, capture_output=True, timeout=timeout)
        txt = r.stdout
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(txt)
    else:
        raise RuntimeError('no judge engine')
    dt = time.time() - t0
    with open(out_path + '.log', 'w') as f:
        f.write(f'engine={eng["engine"]} model={eng["model"]} rc={r.returncode} secs={dt:.0f}\n'
                f'--stderr--\n{(r.stderr or "")[-4000:]}\n--stdout--\n{(r.stdout or "")[-2000:]}')
    if r.returncode != 0 and not txt.strip():
        err = real_error(r.stderr, r.stdout)
        if UNAVAILABLE.search(err) or UNAVAILABLE.search((r.stderr or '')[-3000:]):
            raise JudgeUnavailable(f'{eng["engine"]} cannot judge now: {err}')
        raise RuntimeError(f'{eng["engine"]} judge call failed (exit {r.returncode}): {err}')
    try:
        return _parse_json(txt), dt
    except ValueError as e:
        raise RuntimeError(f'{eng["engine"]} answered, but not with JSON ({e}); see {out_path}') from None
