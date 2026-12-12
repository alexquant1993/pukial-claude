#!/usr/bin/env python3
"""Stream the TUBELEX KenLM ARPA (xz) from stdin and write compact presence indexes.
usage: curl ... | xz -dc | build_kenlm_index.py OUTDIR LANG
Writes OUTDIR/LANG.bi.idx and LANG.tri.idx: sorted 6-byte records
(5-byte blake2b key of the n-gram + 1 byte quantised conditional log10 prob).
Only the 2- and 3-gram sections are read; reading stops at \\4-grams."""
import sys, hashlib, array, os
outdir, lang = sys.argv[1], sys.argv[2]
b2 = hashlib.blake2b
NB = 256
def key40(s):
    return int.from_bytes(b2(s.encode('utf-8'), digest_size=5).digest(), 'big')
def quant(lp):
    # lp is log10 prob (<= 0). 0..-12 -> 0..240 (higher = more likely)
    q = int(round(-lp * 20))
    return 255 - min(q, 255)
buckets = {2: [array.array('Q') for _ in range(NB)], 3: [array.array('Q') for _ in range(NB)]}
order = 0
n = {2: 0, 3: 0}
skipped = 0
for line in sys.stdin:
    if line.startswith('\\'):
        if line.startswith('\\2-grams'): order = 2
        elif line.startswith('\\3-grams'): order = 3
        elif line.startswith('\\4-grams'): break
        else: order = 0
        continue
    if not order:
        continue
    parts = line.rstrip('\n').split('\t')
    if len(parts) < 2:
        continue
    g = parts[1]
    if '<s>' in g or '</s>' in g or '<unk>' in g:
        skipped += 1
        continue
    try:
        lp = float(parts[0])
    except ValueError:
        continue
    k = key40(g)
    buckets[order][k >> 32].append((k << 8) | quant(lp))
    n[order] += 1
    if (n[2] + n[3]) % 10000000 == 0:
        sys.stderr.write(f'{n} skipped {skipped}\n'); sys.stderr.flush()
for order, name in ((2, 'bi'), (3, 'tri')):
    path = os.path.join(outdir, f'{lang}.{name}.idx')
    total = 0
    with open(path, 'wb') as f:
        for b in buckets[order]:
            vals = sorted(set(b))  # same key twice -> keep (sorted) both is harmless; set drops exact dups
            if not vals:
                continue
            arr = array.array('Q', vals)
            arr.byteswap()
            raw = arr.tobytes()
            out = bytearray(6 * len(vals))
            for i in range(6):
                out[i::6] = raw[i + 2::8]
            f.write(out)
            total += len(vals)
    sys.stderr.write(f'wrote {path} records {total}\n')
sys.stderr.write(f'DONE {n} skipped {skipped}\n')
