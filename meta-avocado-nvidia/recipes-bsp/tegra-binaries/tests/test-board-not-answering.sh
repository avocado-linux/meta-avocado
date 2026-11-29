#!/usr/bin/env bash
# Host test for a T234 board that does not answer over RCM at the signing step.
# The signing step starts by reading the board's chip ID, fuses and EEPROM over
# RCM. When that read failed (a USB fault, or a board wedged in recovery),
# initrd-flash.sh printed "ERR: signing failed", tegraflash.py's USB
# error stayed in the log file, and users went looking at their keys.
#
# The real tegra234-flash-helper.sh runs against stand-ins for tegrarcm_v2 and
# tegraflash.py. initrd-flash.sh is a script, not a library, so its functions
# and its signing step are extracted rather than sourced.
# ok() and bad() cannot fail, so `A && ok || bad` is an if-then-else here.
# shellcheck disable=SC2015
set -u
set -o pipefail
here=$(cd "$(dirname "$0")" && pwd)
scripts=$here/../tegra-helper-scripts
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

usb_error="ERROR: might be timeout in USB write."

# $1: what the stand-in tegraflash.py does: "usb-error" (prints the USB error
# and fails) or "no-chip-info" (succeeds without writing chip_info.bin_bak).
# $2: what the stand-in tegrarcm_v2 --uid prints.
setup() {
  rm -rf "$w/tools" "$w/work"
  mkdir -p "$w/tools" "$w/work"
  cp "$scripts/tegra234-flash-helper.sh" "$w/tools/"
  printf '#!/bin/sh\nexit 0\n' >"$w/tools/dtc"
  printf '#!/bin/sh\necho "%s"\n' "$2" >"$w/tools/tegrarcm_v2"
  # The recipe installs the helper executable; the checkout does not.
  chmod +x "$w/tools/dtc" "$w/tools/tegrarcm_v2" "$w/tools/tegra234-flash-helper.sh"
  case $1 in
    usb-error) printf 'import sys\nprint("%s")\nsys.exit(1)\n' "$usb_error" ;;
    no-chip-info) printf 'import sys\nsys.exit(0)\n' ;;
  esac >"$w/work/tegraflash.py"
  echo 'CHIPID=0x23' >"$w/work/flashvars"
}

run_helper() {
  (cd "$w/work" && PATH="$w/tools:$PATH" BOARDID="" FAB="" \
    "$w/tools/tegra234-flash-helper.sh" --no-flash --sign \
    flash.xml.in tegra.dtb emc.cfg 0x0 kernel.img rootfs.img)
}

echo "tegra234-flash-helper.sh"

setup usb-error "BR_CID: 0x88012345678901234567890123456789"
msg=$(CHIPREV=1 run_helper 2>&1)
rc=$?
[ $rc -eq 3 ] && ok "a failed board-info read exits 3" || bad "board-info read rc=$rc: $msg"
echo "$msg" | grep -q 'ERR: could not retrieve EEPROM board information' \
  && ok "it still names the board-info read" || bad "board-info message: $msg"

setup no-chip-info "BR_CID: 0x88012345678901234567890123456789"
msg=$(CHIPREV=1 run_helper 2>&1)
rc=$?
[ $rc -eq 3 ] && ok "a board-info read with no chip info exits 3" || bad "no chip info rc=$rc: $msg"

setup usb-error "$usb_error"
msg=$(CHIPREV="" run_helper 2>&1)
rc=$?
[ $rc -eq 3 ] && echo "$msg" | grep -q 'ERR: could not retrieve chip ID' \
  && ok "a chip ID read with no answer exits 3" || bad "chip ID rc=$rc: $msg"
out=$(CHIPREV="" run_helper 2>/dev/null)
echo "$out" | grep -qF "$usb_error" \
  && ok "it keeps tegrarcm_v2's error on stdout, for the log" || bad "chip ID stdout: $out"

echo "initrd-flash.sh"

script=$scripts/initrd-flash.sh
eval "$(awk '/^EXIT_BOARD_READ_FAILED=/' "$script")"
# report_signing_failure is new with the fix; without it the step fails on
# an unknown command, which the checks below catch.
for fn in sign_binaries_t234 report_signing_failure; do
  eval "$(awk -v f="$fn" '$0 ~ "^"f"\\(\\) \\{" {p=1} p {print} p && /^\}/ {exit}' "$script")"
done
if ! declare -f sign_binaries_t234 >/dev/null; then
  echo "FAIL - could not extract sign_binaries_t234 from $script"
  exit 1
fi
# The T234 signing step of the main flow, up to the boardvars.sh read after it.
step=$(awk '/step_banner "Signing binaries"/ {p=1} p && /^  if \[ -z "\$PRESIGNED" \]; then/ {exit} p {print}' "$script")
echo "$step" | grep -q sign_binaries_t234 || {
  echo "FAIL - could not extract the signing step from $script"
  exit 1
}

wait_for_rcm() { :; }
step_banner() { echo "== Step 1: $1 =="; }
copy_bootloader_files_t234() { :; }
create_rcm_boot_script() { :; }

# $1: the stand-in tegraflash.py mode; runs the extracted signing step in a
# subshell with the real helper, the way initrd-flash.sh does. The variables
# it sets are read by the extracted code, which shellcheck cannot see.
# shellcheck disable=SC2034
run_step() {
  setup "$1" "BR_CID: 0x88012345678901234567890123456789"
  (
    cd "$w/work" || exit 1
    here=$w/tools FLASH_HELPER=tegra234-flash-helper.sh PATH="$w/tools:$PATH"
    PRESIGNED="" BOARDID="" FAB="" CHIPREV=1 instance_args="" keyfile="" sbk_keyfile=""
    MACHINE=jetson-orin-nano BOARDSKU="" BOARDREV="" CHIP_SKU="" ODMDATA=0x0 serial_number=""
    DTBFILE=tegra.dtb EMC_BCT=emc.cfg LNXFILE=kernel.img ROOTFS_IMAGE=rootfs.img
    logfile=log.initrd-flash.test
    : >"$logfile"
    eval "$step"
    echo "step went on"
  )
}

msg=$(run_step usb-error 2>&1)
rc=$?
[ $rc -eq 3 ] && ok "the signing step exits 3 when the board does not answer" || bad "step rc=$rc: $msg"
echo "$msg" | grep -q 'ERR: could not read the board over RCM' \
  && echo "$msg" | grep -q 'power cycle it, put it in recovery mode again' \
  && ok "it names the failed board read and how to recover" || bad "step message: $msg"
! echo "$msg" | grep -q 'signing failed' \
  && ok "it does not call it a signing failure" || bad "still 'signing failed': $msg"
echo "$msg" | grep -q "| $usb_error" \
  && ok "it shows tegraflash.py's USB error from the log" || bad "no USB error: $msg"
! echo "$msg" | grep -q 'step went on' \
  && ok "the flash stops there" || bad "the flash went on: $msg"

sign_binaries_t234() { return 1; }
msg=$(
  cd "$w/work" || exit 1
  logfile=log.other
  : >"$logfile"
  eval "$step" 2>&1
)
rc=$?
[ $rc -eq 1 ] && echo "$msg" | grep -q 'ERR: signing failed' && ! echo "$msg" | grep -q 'could not read the board' \
  && ok "any other failure is still a signing failure, exit 1" || bad "other failure rc=$rc: $msg"

echo
echo "passed: $pass  failed: $fail"
[ $fail -eq 0 ]
