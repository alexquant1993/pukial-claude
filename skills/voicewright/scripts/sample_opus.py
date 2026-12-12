#!/usr/bin/env python3
"""Hash-sample a stream of subtitle lines from stdin. usage: sample_opus.py K [R] > out.txt
Keeps a line when crc32(line) % K == 0, so all copies of a line are in or out together
(after sort -u this is a uniform sample of DISTINCT lines)."""
import sys, zlib, re
K = int(sys.argv[1])
R = int(sys.argv[2]) if len(sys.argv) > 2 else 0  # residue: a different one draws a disjoint extra sample
seen = 0
kept = 0
out = sys.stdout
lead = re.compile(r'^[\-–—\s]+')
for raw in sys.stdin.buffer:
    seen += 1
    try:
        s = raw.decode('utf-8').strip()
    except UnicodeDecodeError:
        continue
    s = lead.sub('', s)
    if len(s) < 2 or len(s) > 300:
        continue
    if s[0] in '[(<{#' or '♪' in s or '<' in s or '{' in s or '\\' in s:
        continue
    if zlib.crc32(s.encode('utf-8')) % K != R:
        continue
    out.write(s + '\n')
    kept += 1
    if seen % 20000000 == 0:
        sys.stderr.write(f'seen {seen} kept {kept}\n'); sys.stderr.flush()
sys.stderr.write(f'DONE seen {seen} kept {kept}\n')
