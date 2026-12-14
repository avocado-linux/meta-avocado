#!/usr/bin/env bash

# Standalone test for the QCS6490 stone manifests' OTA path.
#
# update.commit (`avocado-bls bless`) runs from the new rootfs before any
# extension is merged, so avocado-bls has to be in the rootfs package group,
# not only in the BSP extension. And slot detection has to work on a device
# whose image predates that: with avocado-bls absent it falls back to the
# root= partition on the kernel cmdline.
# Runs on any host with jq and sh. Not packaged into any recipe.

set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
layer="$here/../.."
rootfs_pg="$layer/recipes-avocado/packagegroups/packagegroup-avocado-rootfs.bbappend"

pass=0
fail=0
ok() {
  printf '  ok   - %s\n' "$1"
  pass=$((pass + 1))
}
bad() {
  printf '  FAIL - %s\n' "$1"
  fail=$((fail + 1))
}

command -v jq >/dev/null 2>&1 || {
  echo "SKIP: host missing jq"
  exit 0
}

if grep -Eq '^RDEPENDS:\$\{PN\}:append:qcm6490 = ".*\bavocado-bls\b' "$rootfs_pg"; then
  ok "avocado-bls is in the qcm6490 rootfs package group"
else
  bad "avocado-bls is missing from the qcm6490 rootfs package group"
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/empty" "$tmp/stub"
cat >"$tmp/stub/avocado-bls" <<'STUB'
#!/bin/sh
[ "$1" = current-slot ] && echo a
STUB
chmod +x "$tmp/stub/avocado-bls"

# Run a manifest's slot-detection command with the given PATH prefix and a
# cmdline file in place of /proc/cmdline. Prints stdout; returns its status.
detect() {
  local manifest="$1" path="$2" cmdline="$3" script
  script="$(jq -r '.update.slot_detection.command[2]' "$manifest")"
  printf '%s\n' "$cmdline" >"$tmp/cmdline"
  script="${script//\/proc\/cmdline/$tmp/cmdline}"
  PATH="$path:/usr/bin:/bin" sh -c "$script"
}

for m in "$layer"/stone/stone-rb3gen2.json "$layer"/stone/stone-rubikpi3.json; do
  name="$(basename "$m")"
  out="$(detect "$m" "$tmp/empty" "console=ttyMSM0 root=/dev/disk/by-partlabel/system_b rw" || true)"
  [ "$out" = b ] && ok "$name: no avocado-bls, slot b from cmdline" || bad "$name: expected b from cmdline, got '$out'"

  out="$(detect "$m" "$tmp/empty" "root=/dev/disk/by-partlabel/system_a" || true)"
  [ "$out" = a ] && ok "$name: no avocado-bls, slot a from cmdline at end of line" || bad "$name: expected a, got '$out'"

  if out="$(detect "$m" "$tmp/empty" "root=/dev/mmcblk0p1 rw")"; then
    bad "$name: unrecognised root= must fail slot detection, got '$out'"
  else
    ok "$name: unrecognised root= fails slot detection"
  fi

  out="$(detect "$m" "$tmp/stub" "root=/dev/disk/by-partlabel/system_b" || true)"
  [ "$out" = a ] && ok "$name: avocado-bls present, its answer wins" || bad "$name: expected avocado-bls answer a, got '$out'"
done

echo
echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
