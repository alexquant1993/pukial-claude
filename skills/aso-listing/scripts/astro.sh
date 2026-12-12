#!/bin/bash
# One raw call to Astro's local MCP server. Used by aso_engine.py, which holds the machine-wide lock;
# never call this directly or in parallel (overlapping calls have received each other's answers).
#   astro.sh <tool> '<json args>'   -> the tool's answer (JSON) on stdout
#   astro.sh --list                 -> JSON list of the server's tool names (tools/list)
# Errors come back as JSON too: {"error": ..., "tool_error": true} for a tool's own error
# (e.g. "App not found"), {"error": ...} for a protocol or HTTP failure.
URL="${ASO_ASTRO_URL:-http://127.0.0.1:8089/mcp}"
if [ "$1" = "--list" ]; then
  BODY='{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
else
  BODY="{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"$1\",\"arguments\":${2:-{\}}}}"
fi
curl -s -m 60 -X POST "$URL" -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d "$BODY" | python3 -c '
import sys, json
raw = sys.stdin.read().strip()
if raw.startswith("event:") or raw.startswith("data:"):  # SSE framing: keep the last data line
    raw = [l[5:].strip() for l in raw.splitlines() if l.startswith("data:")][-1]
try:
    d = json.loads(raw)
except Exception:
    print(json.dumps({"error": "no JSON answer (is Astro open with its MCP server on?): " + raw[:200]}))
    sys.exit()
if "error" in d:
    print(json.dumps({"error": d["error"]}))
    sys.exit()
res = d.get("result", {})
if sys.argv[1:] == ["--list"]:
    print(json.dumps(sorted(t["name"] for t in res.get("tools", []))))
    sys.exit()
texts = [c.get("text", "") for c in res.get("content", []) if isinstance(c, dict)]
if res.get("isError"):
    print(json.dumps({"error": " ".join(texts)[:500], "tool_error": True}))
else:
    print("\n".join(texts))
' "$1"
