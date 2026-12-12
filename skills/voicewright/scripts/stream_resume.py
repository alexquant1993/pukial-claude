#!/usr/bin/env python3
"""Stream a URL to stdout, resuming with HTTP Range after any dropped connection."""
import sys, time, urllib.request
url = sys.argv[1]
off = 0
total = None
out = sys.stdout.buffer
fails = 0
while total is None or off < total:
    req = urllib.request.Request(url, headers={'Range': f'bytes={off}-'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            if total is None:
                cr = r.headers.get('Content-Range')
                total = int(cr.split('/')[-1]) if cr else int(r.headers['Content-Length'])
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                out.write(b)
                off += len(b)
                fails = 0
    except Exception as e:
        fails += 1
        sys.stderr.write(f'resume at {off}/{total} after {type(e).__name__}: {e}\n'); sys.stderr.flush()
        if fails > 30:
            sys.exit(1)
        time.sleep(3)
sys.stderr.write(f'stream complete {off}/{total}\n')
