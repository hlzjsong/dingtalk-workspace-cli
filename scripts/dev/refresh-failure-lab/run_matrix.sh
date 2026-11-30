#!/usr/bin/env bash
# Batch refresh-failure matrix for the DWSH-7229 diagnostic-log branch.
#
# Prereqs (one-time):
#   make build
#   DWS_CONFIG_DIR=/tmp/dws-refresh-lab ./dws auth login   # real login, isolated dir
#
# Run:  ./scripts/dev/refresh-failure-lab/run_matrix.sh
# Out:  $LAB_DIR/matrix-results/<scenario>.refresh.jsonl + summary.tsv
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
LAB_DIR="${LAB_DIR:-/tmp/dws-refresh-lab}"
PORT="${MOCK_PORT:-8765}"
DWS="$ROOT/dws"
export DWS_CONFIG_DIR="$LAB_DIR"
OUT="$LAB_DIR/matrix-results"
LOG="$LAB_DIR/logs/dws.log"
mkdir -p "$OUT"

[[ -x "$DWS" ]] || { echo "ERROR: $DWS missing, run make build first" >&2; exit 1; }
[[ -f "$LAB_DIR/mcp_url" ]] && cp "$LAB_DIR/mcp_url" "$OUT/mcp_url.bak"

cd "$ROOT"
python3 scripts/dev/refresh-failure-lab/mock_refresh_server.py "$PORT" >"$OUT/mock.log" 2>&1 &
MOCK_PID=$!
trap 'kill "$MOCK_PID" 2>/dev/null || true; rm -f "$LAB_DIR/mcp_url"' EXIT
sleep 0.5

run_scenario() {
  local name="$1" base="$2"
  printf '%s' "$base" > "$LAB_DIR/mcp_url"
  go run ./scripts/dev/refresh-failure-lab/expire-token >/dev/null
  local before=0
  [[ -f "$LOG" ]] && before=$(wc -l < "$LOG")
  "$DWS" auth status -f json > "$OUT/$name.stdout.json" 2> "$OUT/$name.stderr" || true
  if [[ -f "$LOG" ]]; then
    tail -n +"$((before + 1))" "$LOG" | grep '"auth\.refresh' > "$OUT/$name.refresh.jsonl" || true
  fi
  echo "[done] $name"
}

for s in http_500 http_504 http_408 http_429 http_401 \
         biz_invalid_grant biz_rejected biz_unknown bad_json missing_token slow reset; do
  run_scenario "$s" "http://127.0.0.1:$PORT/$s"
done
# Nothing listening on port 9 -> client_connection_refused.
run_scenario conn_refused "http://127.0.0.1:9"

# Restore: drop the mock override and let a real refresh heal the access token.
rm -f "$LAB_DIR/mcp_url"
go run ./scripts/dev/refresh-failure-lab/expire-token >/dev/null
"$DWS" auth status > "$OUT/restore.stdout" 2>&1 || true

python3 - "$OUT" <<'EOF'
import json, pathlib, sys
out = pathlib.Path(sys.argv[1])
rows = []
for f in sorted(out.glob("*.refresh.jsonl")):
    seen = set()
    for line in f.read_text().splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "reason" not in rec:
            continue
        key = (rec.get("reason"), rec.get("failure_domain"), rec.get("business_code", "-"), rec.get("stage"))
        if key in seen:
            continue
        seen.add(key)
        rows.append((f.name.removesuffix(".refresh.jsonl"), *key))
with (out / "summary.tsv").open("w") as fh:
    fh.write("scenario\treason\tfailure_domain\tbusiness_code\tstage\n")
    for row in rows:
        fh.write("\t".join(str(c) for c in row) + "\n")
print((out / "summary.tsv").read_text())
EOF
echo "Results: $OUT"