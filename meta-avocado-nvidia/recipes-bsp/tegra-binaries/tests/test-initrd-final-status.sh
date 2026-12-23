#!/usr/bin/env bash
# Host test for the final-status read in initrd-flash.sh: a flash is reported as
# finished only when the device's flashpkg/status holds SUCCESS. Any other
# status, or no status file, must make get_final_status_t234 fail so the main
# flow prints its error and exits non-zero instead of "Successfully finished".
#
# The function is extracted rather than sourced: initrd-flash.sh is a script,
# not a library, and sourcing it would run the flash. The USB and mount helpers
# it calls are stand-ins that point at a directory the test builds.

# ok and bad only echo and increment, so `cond && ok || bad` cannot run both.
# The globals below are read by the extracted function, not by this file.
# shellcheck disable=SC2015,SC2034
set -u
set -o pipefail
here=$(cd "$(dirname "$0")" && pwd)
script=$here/../tegra-helper-scripts/initrd-flash.sh
w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT
pass=0
fail=0
ok() {
  echo "  ok   - $1"
  pass=$((pass + 1))
}
bad() {
  echo "  FAIL - $1"
  fail=$((fail + 1))
}

fn=get_final_status_t234
eval "$(awk -v f="$fn" '$0 ~ "^"f"\\(\\) \\{" {p=1} p {print} p && /^\}/ {exit}' "$script")"
if ! declare -f "$fn" >/dev/null; then
  echo "FAIL - could not extract $fn from $script"
  exit 1
fi

session_id=s
usb_instance=
# shellcheck disable=SC2329
wait_for_usb_storage() { echo /dev/stub; }
# shellcheck disable=SC2329
mount_partition() { echo "$MNT"; }
# shellcheck disable=SC2329
unmount_and_release() { return 0; }

# $1 label, $2 status file content or "-" for no file, $3 expected exit (0 or nonzero)
run_case() {
  local label="$1" content="$2" want="$3" out rc
  MNT=$w/mnt-$RANDOM
  mkdir -p "$MNT/flashpkg"
  [ "$content" = "-" ] || printf '%s\n' "$content" >"$MNT/flashpkg/status"
  out=$(cd "$w" && get_final_status_t234 stamp 2>&1)
  rc=$?
  if [ "$want" = 0 ]; then
    [ "$rc" -eq 0 ] && ok "$label: exits 0" || bad "$label: expected 0, got $rc"
    case "$out" in *"Final status: SUCCESS"*) ok "$label: prints Final status: SUCCESS" ;; *) bad "$label: no 'Final status: SUCCESS' in: $out" ;; esac
  else
    [ "$rc" -ne 0 ] && ok "$label: exits non-zero" || bad "$label: expected non-zero, got 0 (out: $out)"
  fi
}

run_case "status SUCCESS" "SUCCESS" 0
run_case "status FAILED" "FAILED" nonzero
run_case "status with an error code" "FAILED: -22" nonzero
run_case "status file missing" "-" nonzero

echo "final-status: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
