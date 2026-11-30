#!/usr/bin/env bash
# Real-production refresh chain test for the DWSH-7229 diagnostic-log branch.
# No mock: every refresh POST hits https://mcp.dingtalk.com/oauth2/refreshToken.
#
# Prereqs (one-time):
#   make build
#   DWS_CONFIG_DIR=/tmp/dws-refresh-lab ./dws auth login
#
# Modes:
#   ./run_production.sh loop [N]     N rounds of expire -> real refresh (default 5)
#   ./run_production.sh stale-replay rotate once, restore the pre-rotation token
#                                    snapshot, refresh again -> observe how the
#                                    real server rejects an already-used token
#
# Out: $LAB_DIR/production-results/<round>.refresh.jsonl + summary.tsv
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
MODE="${1:-loop}"
ROUNDS="${2:-5}"
LAB_DIR="${LAB_DIR:-/tmp/dws-refresh-lab}"
export DWS_CONFIG_DIR="$LAB_DIR"
DWS="$ROOT/dws"
OUT="$LAB_DIR/production-results"
LOG="$LAB_DIR/logs/dws.log"
mkdir -p "$OUT"
cd "$ROOT"

[[ -x "$DWS" ]] || { echo "ERROR: $DWS missing, run make build first" >&2; exit 1; }

# Production endpoint guard: no override, or override must be production.
if [[ -f "$LAB_DIR/mcp_url" ]]; then
  url="$(tr -d '[:space:]' < "$LAB_DIR/mcp_url")"
  if [[ "$url" != "https://mcp.dingtalk.com" ]]; then
    echo "ERROR: $LAB_DIR/mcp_url points to '$url', not production; remove it first" >&2
    exit 1
  fi
fi

if ! "$DWS" auth status --readonly -f json 2>/dev/null | grep -q '"authenticated"[[:space:]]*:[[:space:]]*true'; then
  echo "ERROR: not logged in; run: DWS_CONFIG_DIR=$LAB_DIR $DWS auth login" >&2
  exit 1
fi

expire() { go run ./scripts/dev/refresh-failure-lab/expire-token >/dev/null; }
fingerprint() { go run ./scripts/dev/refresh-failure-lab/token-fingerprint; }

# run_round <label>: expire, refresh against production, capture new log lines.
run_round() {
  local label="$1"
  local fp_before fp_after
  fp_before=$(fingerprint)
  expire
  local before=0
  [[ -f "$LOG" ]] && before=$(wc -l < "$LOG")
  "$DWS" auth status -f json > "$OUT/$label.stdout.json" 2> "$OUT/$label.stderr" || true
  fp_after=$(fingerprint)
  printf '%s\n%s\n' "$fp_before" "$fp_after" > "$OUT/$label.fingerprint.jsonl"
  if [[ -f "$LOG" ]]; then
    tail -n +"$((before + 1))" "$LOG" | grep '"auth\.refresh' > "$OUT/$label.refresh.jsonl" || true
  fi
  if grep -q '"auth.refresh.completed"' "$OUT/$label.refresh.jsonl" 2>/dev/null; then
    echo "[ok]   $label: refresh completed"
  else
    echo "[fail] $label: see $OUT/$label.refresh.jsonl"
  fi
}

case "$MODE" in
  loop)
    for i in $(seq 1 "$ROUNDS"); do
      run_round "round-$(printf '%02d' "$i")"
    done
    ;;
  stale-replay)
    # Snapshot the whole credential dir (same-path restore keeps DEK/keychain
    # references valid). Logs are excluded so evidence keeps accumulating.
    SNAP="$OUT/token-snapshot"
    rm -rf "$SNAP"
    mkdir -p "$SNAP"
    (cd "$LAB_DIR" && tar --exclude='./logs' --exclude='./production-results' -cf - .) | (cd "$SNAP" && tar -xf -)
    run_round "replay-1-rotate"   # real refresh rotates refresh_token server-side
    (cd "$SNAP" && tar -cf - .) | (cd "$LAB_DIR" && tar -xf -)
    run_round "replay-2-stale"    # replay the already-used refresh_token
    echo "NOTE: if replay-2 succeeded, the server allows reuse; if it failed,"
    echo "      business_code/reason in replay-2-stale.refresh.jsonl is the real rejection."
    echo "Restore a usable login afterwards: DWS_CONFIG_DIR=$LAB_DIR $DWS auth login"
    ;;
  *)
    echo "usage: $0 [loop [N] | stale-replay]" >&2
    exit 1
    ;;
esac

python3 - "$OUT" <<'EOF'
import json, pathlib, sys
out = pathlib.Path(sys.argv[1])
def rotated(label):
    f = out / (label + ".fingerprint.jsonl")
    if not f.exists():
        return "-"
    lines = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
    if len(lines) != 2:
        return "-"
    return "yes" if lines[0]["refresh_fp"] != lines[1]["refresh_fp"] else "NO"

rows = []
for f in sorted(out.glob("*.refresh.jsonl")):
    label = f.name.removesuffix(".refresh.jsonl")
    for line in f.read_text().splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = rec.get("msg", "")
        if msg in ("auth.refresh.completed", "auth.refresh.failed", "auth.refresh.http_failed",
                   "auth.refresh.attempt_failed", "auth.refresh.fallback_failed"):
            rows.append((label, msg, rec.get("reason", "-"),
                         rec.get("business_code", "-"), rec.get("http_status", "-"),
                         rotated(label) if msg == "auth.refresh.completed" else "-",
                         rec.get("trace_id", "-")))
with (out / "summary.tsv").open("w") as fh:
    fh.write("round\tevent\treason\tbusiness_code\thttp_status\trefresh_rotated\ttrace_id\n")
    for row in rows:
        fh.write("\t".join(str(c) for c in row) + "\n")
print((out / "summary.tsv").read_text())
EOF
echo "Results: $OUT"