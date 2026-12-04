#!/usr/bin/env bash
# Host test for running_build_id() in avocado-bls. `avocado-bls bless` runs in
# the initrd, where /etc/os-release is the initramfs's own file with the
# initramfs's own build id, which no UKI's .osrel carries. The rootfs identity
# there lives under /sysroot, so the function must read that when
# /etc/initrd-release exists, and /etc and /usr/lib otherwise.
#
# The function is extracted from the real script and evaluated; the fixture tree
# is reached through AVOCADO_BLS_ROOT, the seam the script provides for it.

# ok and bad only echo and increment, so `cond && ok || bad` cannot run both.
# shellcheck disable=SC2015
set -u
here=$(cd "$(dirname "$0")" && pwd)
script=$here/../files/avocado-bls
pass=0
fail=0
total=0
ok() {
  echo "  ok   - $1"
  pass=$((pass + 1))
  total=$((total + 1))
}
bad() {
  echo "  FAIL - $1"
  fail=$((fail + 1))
  total=$((total + 1))
}

eval "$(sed -n '/^running_build_id()/,/^}/p' "$script")"

tmp=$(mktemp -d)
trap 'rm -r "$tmp"' EXIT
mkdir -p "$tmp/etc" "$tmp/usr/lib" "$tmp/sysroot/etc" "$tmp/sysroot/usr/lib"
export AVOCADO_BLS_ROOT="$tmp"

echo 'AVOCADO_OS_BUILD_ID="initramfs-A"' >"$tmp/etc/os-release"
echo 'AVOCADO_OS_BUILD_ID="rootfs-B"' >"$tmp/sysroot/etc/os-release"

got=$(running_build_id)
[ "$got" = "initramfs-A" ] \
  && ok "outside the initrd the id comes from /etc/os-release" || bad "outside initrd: '$got'"

touch "$tmp/etc/initrd-release"
got=$(running_build_id)
[ "$got" = "rootfs-B" ] \
  && ok "in the initrd the id comes from /sysroot/etc/os-release" || bad "initrd: '$got'"

rm "$tmp/sysroot/etc/os-release"
echo 'AVOCADO_OS_BUILD_ID=rootfs-C' >"$tmp/sysroot/usr/lib/os-release"
got=$(running_build_id)
[ "$got" = "rootfs-C" ] \
  && ok "in the initrd it falls back to /sysroot/usr/lib/os-release" || bad "initrd fallback: '$got'"

rm "$tmp/sysroot/usr/lib/os-release"
got=$(running_build_id)
rc=$?
[ -z "$got" ] && [ "$rc" -ne 0 ] \
  && ok "in the initrd it does not fall back to the initramfs's own id" || bad "no sysroot file: '$got' rc=$rc"

rm "$tmp/etc/initrd-release" "$tmp/etc/os-release"
echo 'AVOCADO_OS_BUILD_ID=usrlib-D' >"$tmp/usr/lib/os-release"
got=$(running_build_id)
[ "$got" = "usrlib-D" ] \
  && ok "outside the initrd it falls back to /usr/lib/os-release" || bad "usr/lib fallback: '$got'"

rm "$tmp/usr/lib/os-release"
echo 'PRETTY_NAME=x' >"$tmp/etc/os-release"
got=$(running_build_id)
rc=$?
[ -z "$got" ] && [ "$rc" -ne 0 ] \
  && ok "no file carrying the key gives an empty result and a non-zero exit" || bad "no key: '$got' rc=$rc"

echo
expected=6
echo "checks: $total/$expected run (passed: $pass  failed: $fail)"
[ $fail -eq 0 ] && [ "$total" -eq "$expected" ]
