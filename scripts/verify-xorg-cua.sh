#!/usr/bin/env bash
# Gate: prove the Xorg + Cua Driver path still works, without involving an LLM.
#
# Lists windows, launches Chrome on the Raco profile, screenshots it, checks the
# PNG is a real non-empty image, then closes what it opened and deletes the
# captures. Leaves no residue: the daemon is only stopped if this script started
# it, and the temp directory is always removed.
#
# Exit 0 = the desktop automation path is healthy.
set -euo pipefail

export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/run/user/1000/gdm/Xauthority}"
CUA="${CUA_DRIVER_BIN:-$HOME/.local/bin/cua-driver}"
CHROME_WRAPPER="$HOME/.local/bin/google-chrome"

TMP="$(mktemp -d -t secretaria-xorg-gate-XXXXXX)"
STARTED_DAEMON=0
CHROME_PID=""

cleanup() {
  [ -n "$CHROME_PID" ] && kill "$CHROME_PID" 2>/dev/null || true
  [ -n "$CHROME_PID" ] && { sleep 2; kill -9 "$CHROME_PID" 2>/dev/null || true; }
  [ "$STARTED_DAEMON" -eq 1 ] && "$CUA" stop >/dev/null 2>&1 || true
  rm -rf "$TMP"
}
trap cleanup EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

[ -x "$CUA" ] || fail "cua-driver not found at $CUA"
[ -x "$CHROME_WRAPPER" ] || fail "chrome wrapper not found at $CHROME_WRAPPER (run scripts/install-chrome-user.sh)"

echo "== driver =="
"$CUA" --version

echo "== display =="
xdpyinfo >/dev/null 2>&1 || fail "cannot reach X display $DISPLAY with XAUTHORITY=$XAUTHORITY"
echo "X display $DISPLAY reachable ($(xdpyinfo | awk '/dimensions:/{print $2}'))"

echo "== daemon =="
if ! "$CUA" status >/dev/null 2>&1; then
  nohup "$CUA" serve >"$TMP/serve.log" 2>&1 &
  STARTED_DAEMON=1
  for _ in $(seq 1 20); do "$CUA" status >/dev/null 2>&1 && break; sleep 1; done
  "$CUA" status >/dev/null 2>&1 || fail "daemon did not come up; see $TMP/serve.log"
  echo "started daemon"
else
  echo "daemon already running (left alone)"
fi

echo "== health =="
"$CUA" call health_report '{}' | python3 -c '
import json,sys
d=json.load(sys.stdin)
bad=[c for c in d["checks"] if c["status"]=="fail"]
print("overall:", d["overall"])
for c in bad: print("  FAIL", c["name"], c["message"])
sys.exit(1 if bad or d["overall"]!="ok" else 0)
' || fail "health_report reported failures"

echo "== launch chrome on the Raco profile =="
"$CHROME_WRAPPER" --window-size=630,440 --window-position=0,0 about:blank \
  >"$TMP/chrome.log" 2>&1 &
CHROME_PID=$!
for _ in $(seq 1 30); do
  "$CUA" call list_windows '{}' 2>/dev/null | grep -q '"Google-chrome"' && break
  sleep 1
done

echo "== list_windows =="
"$CUA" call list_windows '{}' >"$TMP/windows.json" || fail "list_windows failed"
python3 - "$TMP/windows.json" <<'PY'
import json,sys
ws=json.load(open(sys.argv[1]))["windows"]
for w in ws: print(f"  {w['app_name']} | {w['title']} | pid={w['pid']}")
if not any(w["app_name"]=="Google-chrome" for w in ws):
    print("FAIL: no Chrome window in list_windows", file=sys.stderr); sys.exit(1)
PY

echo "== screenshot chrome =="
CW=$(python3 -c '
import json
ws=json.load(open("'"$TMP"'/windows.json"))["windows"]
w=[x for x in ws if x["app_name"]=="Google-chrome"][0]
print(w["window_id"], w["pid"])
')
set -- $CW
"$CUA" call get_window_state \
  "{\"window_id\":$1,\"pid\":$2,\"include_accessibility_tree\":false,\"screenshot_out_file\":\"$TMP/chrome.png\"}" \
  >/dev/null || fail "get_window_state screenshot failed"

# A capture that is present but blank is a failure, not a pass: check the PNG
# decodes, has real dimensions, and is not a single flat colour.
python3 - "$TMP/chrome.png" <<'PY'
import struct, sys, zlib
p = sys.argv[1]
raw = open(p, "rb").read()
if raw[:8] != b"\x89PNG\r\n\x1a\n": print("FAIL: not a PNG", file=sys.stderr); sys.exit(1)
w, h = struct.unpack(">II", raw[16:24])
if w < 100 or h < 100: print(f"FAIL: implausible size {w}x{h}", file=sys.stderr); sys.exit(1)
if len(raw) < 2000: print(f"FAIL: PNG only {len(raw)} bytes — likely blank", file=sys.stderr); sys.exit(1)
# A uniformly black frame compresses to almost nothing; require real entropy.
ratio = len(raw) / float(w * h)
print(f"  PNG ok: {w}x{h}, {len(raw)} bytes, {ratio:.4f} bytes/px")
if ratio < 0.01: print("FAIL: capture looks blank (compression ratio too low)", file=sys.stderr); sys.exit(1)
PY

echo
echo "PASS: Xorg + Cua Driver verified (windows listed, Chrome captured)."
