#!/usr/bin/env python3
"""corpus_fetch.py: fill the shared corpus cache once per Mac, for any product (stdlib only).

Run:
  python3 -I corpus_fetch.py --status                      # what is cached, per language
  python3 -I corpus_fetch.py --lang es --lang en           # light set, minutes (about 40 MB a language)
  python3 -I corpus_fetch.py --lang es --deep              # + OpenSubtitles sample and the TUBELEX KenLM index
                                                           #   (about 1 hour and 1-2 GB a language; run it in the background)

Where: $VOICEWRIGHT_CORPORA or ~/.cache/voicewright/corpora/<lang>/ (see corpuslib.py for the file names).
Every source is public; nothing about the product or its owner is sent anywhere, only plain GETs.

Light set (any language the sources carry):
  top_sentences.csv   orgtre/top-open-subtitles-sentences (10k most common subtitle sentences, with counts)
  fw_full.txt         hermitdave/FrequencyWords 2018 (word counts)
  tubelex.tsv.xz      TUBELEX YouTube word frequencies (es, en, id, ja, zh only)
  tatoeba.txt         Tatoeba sentences (contributor-written; weak evidence, good for idioms)
  light_sentences.txt top sentences + Tatoeba, the fallback pool for exemplars.py
Deep set:
  opensubtitles.txt   distinct-line hash-sample of OPUS OpenSubtitles v2018 (the main attestation corpus)
  kenlm.{bi,tri}.idx  bigram/trigram presence index of the TUBELEX KenLM model (es, en, id, ja, zh only)

Lessons from the first run (2026-12): the OPUS server drops long downloads, so streams resume with
HTTP Range (stream_resume.py); a plain `curl | gunzip` silently truncated at 30-55%.
"""
import argparse
import bz2
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import corpuslib as C  # noqa: E402

TATOEBA = {'es': 'spa', 'en': 'eng', 'de': 'deu', 'fr': 'fra', 'nl': 'nld', 'pt': 'por', 'it': 'ita',
           'ja': 'jpn', 'zh': 'cmn', 'id': 'ind', 'pl': 'pol', 'tr': 'tur', 'ru': 'rus', 'ko': 'kor'}
TUBELEX_LANGS = {'es', 'en', 'id', 'ja', 'zh'}
# Hash-sample rate for OpenSubtitles: keep about 1 line in K so the sample stays near 0.5 GB.
OPUS_K = {'en': 12, 'es': 6}
URL = {
    'top': 'https://raw.githubusercontent.com/orgtre/top-open-subtitles-sentences/main/bld/top_sentences/{l}_top_sentences.csv',
    'fw': 'https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/{l}/{l}_full.txt',
    'tubelex': 'https://raw.githubusercontent.com/naist-nlp/tubelex/main/frequencies/tubelex-{l}.tsv.xz',
    'tatoeba': 'https://downloads.tatoeba.org/exports/per_language/{t}/{t}_sentences.tsv.bz2',
    'opus': 'https://object.pouta.csc.fi/OPUS-OpenSubtitles/v2018/mono/{l}.txt.gz',
    'kenlm': 'https://huggingface.co/naist-nlp/tubelex-kenlm/resolve/main/tubelex-{l}.arpa.xz',
}
UA = {'User-Agent': 'voicewright-corpus-fetch/1.0'}


def say(msg):
    print(msg, flush=True)


def get(url, dest):
    tmp = dest + '.part'
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f, 1 << 20)
    except Exception as e:  # noqa: BLE001
        if os.path.exists(tmp):
            os.remove(tmp)
        return f'failed ({type(e).__name__}: {e})'
    os.replace(tmp, dest)
    return f'ok ({os.path.getsize(dest) / 1e6:.1f} MB)'


def manifest(lang):
    p = os.path.join(C.lang_dir(lang), 'manifest.json')
    if os.path.exists(p):
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_manifest(lang, m):
    with open(os.path.join(C.lang_dir(lang), 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(m, f, indent=1)


def light(lang, force=False):
    d = C.lang_dir(lang)
    os.makedirs(d, exist_ok=True)
    m = manifest(lang)
    jobs = [('top_sentences.csv', URL['top'].format(l=lang)), ('fw_full.txt', URL['fw'].format(l=lang))]
    if lang in TUBELEX_LANGS:
        jobs.append(('tubelex.tsv.xz', URL['tubelex'].format(l=lang)))
    for name, url in jobs:
        dest = os.path.join(d, name)
        if os.path.exists(dest) and not force:
            say(f'  {lang}/{name}: cached')
            continue
        res = get(url, dest)
        m[name] = {'url': url, 'result': res, 'date': time.strftime('%Y-%m-%d')}
        say(f'  {lang}/{name}: {res}')
    # Tatoeba: keep the sentence text only.
    tat = os.path.join(d, 'tatoeba.txt')
    if lang in TATOEBA and (force or not os.path.exists(tat)):
        url = URL['tatoeba'].format(t=TATOEBA[lang])
        raw = tat + '.bz2'
        res = get(url, raw)
        if res.startswith('ok'):
            with bz2.open(raw, 'rt', encoding='utf-8', errors='replace') as src, open(tat, 'w', encoding='utf-8') as out:
                for line in src:
                    parts = line.rstrip('\n').split('\t')
                    if len(parts) >= 3 and parts[2].strip():
                        out.write(parts[2].strip() + '\n')
            os.remove(raw)
        m['tatoeba.txt'] = {'url': url, 'result': res, 'date': time.strftime('%Y-%m-%d')}
        say(f'  {lang}/tatoeba.txt: {res}')
    # The light sentence pool for exemplars.
    seen = set()
    out_p = os.path.join(d, 'light_sentences.txt')
    with open(out_p, 'w', encoding='utf-8') as out:
        top = os.path.join(d, 'top_sentences.csv')
        if os.path.exists(top):
            import csv
            with open(top, encoding='utf-8', newline='') as f:
                r = csv.reader(f)
                next(r, None)
                for row in r:
                    if row and row[0] not in seen:
                        seen.add(row[0])
                        out.write(row[0] + '\n')
        if os.path.exists(tat):
            with open(tat, encoding='utf-8') as f:
                for line in f:
                    s = line.strip()
                    if s and s not in seen:
                        seen.add(s)
                        out.write(s + '\n')
    m['light_sentences.txt'] = {'sentences': len(seen), 'date': time.strftime('%Y-%m-%d')}
    save_manifest(lang, m)
    say(f'  {lang}/light_sentences.txt: {len(seen)} sentences')


def deep(lang, force=False):
    d = C.lang_dir(lang)
    os.makedirs(d, exist_ok=True)
    m = manifest(lang)
    py = sys.executable
    dest = os.path.join(d, 'opensubtitles.txt')
    if force or not os.path.exists(dest):
        k = OPUS_K.get(lang, 4)
        url = URL['opus'].format(l=lang)
        say(f'  {lang}: streaming OpenSubtitles (1 in {k} distinct lines); this takes a while')
        tmp = dest + '.unsorted'
        cmd = (f'{py} -I {HERE}/stream_resume.py {url} | gunzip -c | {py} -I {HERE}/sample_opus.py {k} > {tmp} '
               f'&& LC_ALL=C sort -u -S 2G {tmp} -o {dest} && rm -f {tmp}')
        r = subprocess.run(['bash', '-o', 'pipefail', '-c', cmd])
        m['opensubtitles.txt'] = {'url': url, 'k': k, 'rc': r.returncode, 'date': time.strftime('%Y-%m-%d')}
        say(f'  {lang}/opensubtitles.txt: rc={r.returncode}')
    else:
        say(f'  {lang}/opensubtitles.txt: cached')
    if lang in TUBELEX_LANGS:
        bi = os.path.join(d, 'kenlm.bi.idx')
        if force or not os.path.exists(bi):
            url = URL['kenlm'].format(l=lang)
            say(f'  {lang}: streaming the TUBELEX KenLM model into a presence index (2-3 grams only)')
            cmd = (f'{py} -I {HERE}/stream_resume.py {url} | xz -dc | {py} -I {HERE}/build_kenlm_index.py {d} {lang} '
                   f'&& mv {d}/{lang}.bi.idx {d}/kenlm.bi.idx && mv {d}/{lang}.tri.idx {d}/kenlm.tri.idx')
            r = subprocess.run(['bash', '-o', 'pipefail', '-c', cmd])
            m['kenlm'] = {'url': url, 'rc': r.returncode, 'date': time.strftime('%Y-%m-%d')}
            say(f'  {lang}/kenlm.*.idx: rc={r.returncode}')
        else:
            say(f'  {lang}/kenlm.*.idx: cached')
    save_manifest(lang, m)


def status():
    root = C.CORPORA
    if not os.path.isdir(root):
        say(f'No cache yet at {root}.')
        return
    for lang in sorted(os.listdir(root)):
        d = os.path.join(root, lang)
        if not os.path.isdir(d):
            continue
        files = {f: os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if not f.endswith('.json')}
        level = 'deep' if 'opensubtitles.txt' in files else ('light' if 'light_sentences.txt' in files else 'partial')
        say(f'{lang}: {level}  ' + ', '.join(f'{f} {s / 1e6:.0f}MB' for f, s in sorted(files.items())))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--lang', action='append', default=[])
    ap.add_argument('--deep', action='store_true')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--status', action='store_true')
    a = ap.parse_args()
    if a.status or not a.lang:
        status()
        return
    for lang in a.lang:
        say(f'{lang}: light set')
        light(lang, a.force)
        if a.deep:
            say(f'{lang}: deep set')
            deep(lang, a.force)
    status()


if __name__ == '__main__':
    main()
