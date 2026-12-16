#!/usr/bin/env bash
#
# Regression test for the erase flags in stone-provision-tegraflash.sh.
#
# ERASE_NVME, ERASE_EMMC and ERASE_ONLY are declared `"type": "boolean"` in
# the stone manifests, and the Desktop sends every boolean field as `true` or
# `false`. The script used to turn a flag on only for the exact string `1`, so
# a checked "Erase NVMe before flash" box did nothing, with no message.
#
# The rule (the same one the wrynose engine uses):
#   - 1 or true (any case)                 -> on
#   - unset, empty, 0 or false (any case)  -> off
#   - anything else                        -> the run stops, naming the
#     variable, the value and the accepted values
# and the check happens before any work, so a bad value never reaches a board.
#
# The test lifts the parser, the three assignments and the flash-argument lines
# out of the script and runs them, so it needs no board, BSP, SDK or root.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET="${TARGET:-$SCRIPT_DIR/../stone-provision-tegraflash.sh}"
failures=0

pass() { printf '  ok   %s\n' "$1"; }
fail() {
  printf '  FAIL %s\n' "$1"
  failures=$((failures + 1))
}

[ -f "$TARGET" ] || {
  echo "target script not found: $TARGET" >&2
  exit 1
}

echo "test-erase-flags: $TARGET"

parser=$(awk '/^erase_flag\(\) \{/{f=1} f{print} f&&/^\}/{exit}' "$TARGET")
assigns=$(grep -E '^erase_(nvme|emmc|only)=' "$TARGET")
# shellcheck disable=SC2016 # literal $flash_args in the pattern
args=$(grep -E '^\[ .*\] && flash_args="\$flash_args --erase-(nvme|emmc|only)"$' "$TARGET")

[ -n "$args" ] || {
  fail "could not locate the --erase-* flash argument lines"
  echo "test-erase-flags: FAIL ($failures)"
  exit 1
}

# Run the lifted code under the script's own shell options. Prints the
# flash arguments on success; stderr carries any refusal.
run() {
  env -i "$@" "$(command -v bash)" -c "
    set -euo pipefail
    $parser
    $assigns
    flash_args=''
    $args
    echo \"\$flash_args\"
  "
}

declare -A FLAG=([ERASE_NVME]=--erase-nvme [ERASE_EMMC]=--erase-emmc [ERASE_ONLY]=--erase-only)

for name in ERASE_NVME ERASE_EMMC ERASE_ONLY; do
  flag=${FLAG[$name]}

  for value in 1 true TRUE True; do
    out=$(run "$name=$value" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && [[ " $out " == *" $flag "* ]]; then
      pass "$name=$value adds $flag"
    else
      fail "$name=$value: want $flag, got: $out"
    fi
  done

  for value in "" 0 false FALSE False; do
    out=$(run "$name=$value" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && [[ " $out " != *" $flag "* ]]; then
      pass "$name='$value' leaves $flag off"
    else
      fail "$name='$value': want no $flag and success, got: $out"
    fi
  done

  for value in yes no on off 2 " 1" "1 " 01 " true"; do
    out=$(run "$name=$value" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ] && [[ "$out" == *"$name"* ]] && [[ "$out" == *"'$value'"* ]] &&
      [[ "$out" == *true* ]] && [[ "$out" != *--erase-* ]]; then
      pass "$name='$value' is refused, naming the variable and value"
    else
      fail "$name='$value': want a refusal naming $name and '$value', got rc=$rc: $out"
    fi
  done
done

# Unset entirely: no flags, no error.
out=$(run 2>&1)
rc=$?
if [ "$rc" -eq 0 ] && [[ "$out" != *--erase-* ]]; then
  pass "all unset: no erase flags"
else
  fail "all unset: want no flags and success, got: $out"
fi

# The flags are independent.
out=$(run ERASE_EMMC=true ERASE_NVME=false 2>&1)
rc=$?
if [ "$rc" -eq 0 ] && [[ "$out" == *--erase-emmc* ]] && [[ "$out" != *--erase-nvme* ]] && [[ "$out" != *--erase-only* ]]; then
  pass "ERASE_EMMC=true ERASE_NVME=false gives only --erase-emmc"
else
  fail "independence: got: $out"
fi

# The check must run before any work: before the build directory is created
# and the BSP copied, long before initrd-flash touches the board.
check_line=$(grep -nE '^erase_nvme=' "$TARGET" | head -1 | cut -d: -f1)
# shellcheck disable=SC2016 # literal $build_dir in the pattern
work_line=$(grep -nE '^mkdir -p "\$build_dir"|^mkdir -p "\$AVOCADO_STONE_BUILD_DIR' "$TARGET" | head -1 | cut -d: -f1)
if [ -n "$check_line" ] && [ -n "$work_line" ] && [ "$check_line" -lt "$work_line" ]; then
  pass "the erase flags are checked before any work (line $check_line < $work_line)"
else
  fail "the erase flags are not checked before the build directory is created (check '${check_line:-none}', work '${work_line:-none}')"
fi

echo
if [ "$failures" -eq 0 ]; then
  echo "test-erase-flags: PASS"
  exit 0
fi
echo "test-erase-flags: FAIL ($failures)"
exit 1
