#!/usr/bin/env bash
# Host test for nvpmodel_conf_for() in nvpmodel-select.sh: every P3767 module
# DTB must map to the conf NVIDIA's nvpower.sh links for it, so an 8GB Orin NX
# stops getting the 16GB power model and a non-super DTB gets a non-super
# table. The inputs are the root compatibles of the L4T 39.2 DTBs, joined the
# way the script reads /proc/device-tree/compatible (NULs dropped).

# ok and bad only echo and increment, so `cond && ok || bad` cannot run both.
# shellcheck disable=SC2015
set -u
here=$(cd "$(dirname "$0")" && pwd)
script=$here/../tegra-nvpmodel-base/nvpmodel-select.sh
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

eval "$(awk '/^nvpmodel_conf_for\(\) \{/,/^\}/' "$script")"
if ! declare -f nvpmodel_conf_for >/dev/null; then
  echo "FAIL - could not extract nvpmodel_conf_for from $script"
  exit 1
fi

check() {
  local got
  got=$(nvpmodel_conf_for "$1")
  [ "$got" = "$2" ] && ok "'$1' -> '$2'" || bad "'$1' -> '$got', want '$2'"
}

check 'nvidia,p3768-0000+p3767-0000-supernvidia,p3767-0000nvidia,tegra234' nvpmodel_p3767_0000_super
check 'nvidia,p3768-0000+p3767-0000nvidia,p3767-0000nvidia,tegra234' nvpmodel_p3767_0000
check 'nvidia,p3768-0000+p3767-0001-supernvidia,p3767-0001nvidia,tegra234' nvpmodel_p3767_0001_super
check 'nvidia,p3768-0000+p3767-0001nvidia,p3767-0001nvidia,tegra234' nvpmodel_p3767_0001
check 'nvidia,p3768-0000+p3767-0003-supernvidia,p3767-0003nvidia,tegra234' nvpmodel_p3767_0003_super
check 'nvidia,p3768-0000+p3767-0003nvidia,p3767-0003nvidia,tegra234' nvpmodel_p3767_0003
check 'nvidia,p3768-0000+p3767-0004-supernvidia,p3767-0004nvidia,tegra234' nvpmodel_p3767_0004_super
check 'nvidia,p3768-0000+p3767-0004nvidia,p3767-0004nvidia,tegra234' nvpmodel_p3767_0004
check 'nvidia,p3768-0000+p3767-0005-supernvidia,p3767-0005nvidia,tegra234' nvpmodel_p3767_0003_super
check 'nvidia,p3768-0000+p3767-0005nvidia,p3767-0005nvidia,tegra234' nvpmodel_p3767_0003
# Not a P3767 board, or no compatible read: no pick, so the script keeps the
# machine default.
check 'nvidia,p3737-0000+p3701-0000nvidia,p3701-0000nvidia,tegra234' ''
check '' ''

# nvpower.sh's GPU udev handler runs nvpmodel.sh before the first GPU power-on,
# without nvpmodel.service, so the installed wrapper must pick the conf itself.
# Run the bbappend's do_install:append on a stand-in wrapper, then run it.
bbappend="$here/../tegra-nvpmodel-base_%.bbappend"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
append=$(awk '/^do_install:append\(\) \{/{f=1;next} f&&/^\}/{exit} f' "$bbappend")

wrapper_order() (
  # These are the variables BitBake sets for the append.
  # shellcheck disable=SC2034
  {
    TEGRA_BOARDID=$1 NVPMODEL_CONFIG_DEFAULT='' NVPMODEL=nvpmodel_p3767_0000
    D='' B=$work/$1/b UNPACKDIR=$here/../tegra-nvpmodel-base
    sysconfdir=$work/$1/etc libexecdir=$work/$1/libexec
    systemd_system_unitdir=$work/$1/units nonarch_libdir=$work/$1/lib
  }
  mkdir -p "$B/etc/nvpmodel" "$sysconfdir/nvpmodel" "$libexecdir"
  touch "$B/etc/nvpmodel/nvpmodel_p3767_0000.conf"
  printf '#!/bin/bash\necho apply\n' >"$libexecdir/nvpmodel.sh"
  chmod 755 "$libexecdir/nvpmodel.sh"
  eval "$append" || exit 1
  # Replace the installed pick, which reads this host's device tree.
  printf '#!/bin/sh\necho select\n' >"$libexecdir/nvpmodel-select"
  chmod 755 "$libexecdir/nvpmodel-select"
  "$libexecdir/nvpmodel.sh" | tr '\n' ' '
)

got=$(wrapper_order 3767)
[ "$got" = 'select apply ' ] && ok "P3767 nvpmodel.sh selects, then applies" || bad "P3767 nvpmodel.sh ran '$got', want 'select apply '"
got=$(wrapper_order 3701)
[ "$got" = 'apply ' ] && ok "other modules keep nvpmodel.sh as shipped" || bad "P3701 nvpmodel.sh ran '$got', want 'apply '"

echo "checks: $((pass + fail)) run, $pass passed, $fail failed"
[ "$fail" -eq 0 ]
