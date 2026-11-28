#!/usr/bin/env bash
#
# A Jetson OS update must keep the rootfs PARTUUID pins that provisioning put
# on the kernel command line.
#
# Observed on an Orin Nano: after provision /proc/cmdline carried
# avocado.root_partuuid= and avocado.root_partuuid_b=; after the first OS update
# it carried neither, because the update writes the build hook's boot.img to
# A_kernel/B_kernel and that image cannot know the pins. With no pin and no
# BootCurrent signal, avocado-tegra-init mounts the first APP to appear, which
# on a board with a provisioned SD card is the SD's.
#
# Checks two things:
#   1. every Jetson stone manifest whose update writes A_kernel/B_kernel runs
#      carry-root-pins.sh, verbatim, as an activate action before nvbootctrl
#      flips the slot;
#   2. that action, run against a fake /proc, /sys and /dev holding two disks
#      that both carry the slot labels, pins the boot.img header on the pinned
#      disk only, and refuses or skips the cases it cannot do safely.
# INIT_SH picks the shell (e.g. "busybox sh").

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STONE_DIR="$SCRIPT_DIR/../.."
CARRY="$SCRIPT_DIR/../carry-root-pins.sh"
INIT_SH="${INIT_SH:-sh}"
failures=0

pass() { printf '  ok   %s\n' "$1"; }
fail() {
  printf '  FAIL %s\n' "$1"
  failures=$((failures + 1))
}

echo "test-ota-carry-root-pins: $CARRY"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# The text the manifests embed: carry-root-pins.sh from its `set -euf` line on.
sed -n '/^set -euf$/,$p' "$CARRY" >"$work/body.sh"
[ -s "$work/body.sh" ] || {
  fail "no 'set -euf' line in $CARRY"
  exit 1
}

# --- 1. The manifests -------------------------------------------------------

python3 - "$STONE_DIR" "$work/body.sh" <<'EOF' || failures=$((failures + 1))
import glob, json, os, sys

stone_dir, body_path = sys.argv[1], sys.argv[2]
body = open(body_path).read()
want = ["sh", "-c", body, "carry-root-pins", "{inactive_slot}"]
checked = 0
bad = 0
for path in sorted(glob.glob(os.path.join(stone_dir, "stone-*.json"))):
    name = os.path.basename(path)
    update = json.load(open(path)).get("update") or {}
    parts = [p for a in (update.get("os_artifacts") or {}).values()
             for p in a.get("slot_partitions", [])]
    if "A_kernel" not in parts:
        continue
    checked += 1
    cmds = [a.get("command") for a in update.get("activate", [])
            if a.get("type") == "command"]
    flip = next((i for i, c in enumerate(cmds)
                 if c and c[0] == "nvbootctrl" and "set-active-boot-slot" in c), None)
    carry = next((i for i, c in enumerate(cmds) if c == want), None)
    if carry is None:
        stale = any(c and c[:2] == ["sh", "-c"] and "carry-root-pins" in c for c in cmds)
        why = "an out-of-date copy of carry-root-pins.sh" if stale else "no carry-root-pins action"
        print(f"  FAIL {name}: {why}")
        bad += 1
    elif flip is None or carry > flip:
        print(f"  FAIL {name}: carry-root-pins must run before nvbootctrl set-active-boot-slot")
        bad += 1
    else:
        print(f"  ok   {name}: carries the pins before the slot flip")
if checked == 0:
    print("  FAIL no stone manifest writes A_kernel/B_kernel; the glob is wrong")
    bad += 1
sys.exit(1 if bad else 0)
EOF

# --- 2. The action ----------------------------------------------------------

PA=49138F00-0C01-4B18-88A8-40E5D8E8DD54
PB=623AFD90-F9EA-4C59-A65E-9AF6306AC837
pa=$(echo "$PA" | tr 'A-F' 'a-f')
pb=$(echo "$PB" | tr 'A-F' 'a-f')
BSP_CMDLINE="root=/dev/mmcblk0p1 rw rootwait rootfstype=ext4 mminit_loglevel=4 console=ttyTCU0,115200 firmware_class.path=/etc/firmware fbcon=map:0 nospectre_bhb"

# Point the script's fixed paths into the scratch tree.
sed -e "s,/proc/,$work/root/proc/,g" \
  -e "s,/sys/class/block,$work/root/sys/class/block,g" \
  -e "s,/dev/,$work/root/dev/,g" \
  "$work/body.sh" >"$work/carry"
for want in "$work/root/proc/cmdline" "$work/root/proc/self/mountinfo" "$work/root/sys/class/block" "$work/root/dev/disk/by-partuuid"; do
  grep -qF "$want" "$work/carry" || {
    fail "rewrite did not land: $want"
    exit 1
  }
done

# The Jetson rootfs runs a busybox dd built with only if=, of=, bs=, count=,
# skip= and seek= (no conv=: conv=notrunc failed the update on a Thor). The
# action runs with this dd first on PATH, so any other operand fails here too.
REAL_DD="$(command -v dd)"
mkdir -p "$work/bin"
cat >"$work/bin/dd" <<SHIM
#!/bin/sh
for a in "\$@"; do
  case "\$a" in
    if=* | of=* | bs=* | count=* | skip=* | seek=*) ;;
    *)
      echo "dd: unsupported operand '\$a' (minimal busybox dd)" >&2
      exit 1
      ;;
  esac
done
exec "$REAL_DD" "\$@"
SHIM
chmod +x "$work/bin/dd"

# bootimg <file> <cmdline>: a header-v0 boot.img: magic, the command line at
# 0x40, then a recognisable kernel payload from 0x800 that must survive.
bootimg() {
  python3 - "$1" "$2" <<'EOF'
import sys
path, cmd = sys.argv[1], sys.argv[2].encode()
hdr = bytearray(2048)
hdr[0:8] = b"ANDROID!"
hdr[0x40:0x40 + len(cmd)] = cmd
hdr[0x240:0x250] = b"name-after-cmdl!"
open(path, "wb").write(bytes(hdr) + b"KERNEL" * 1000)
EOF
}

# header_cmdline <file>: the NUL-stripped command line at 0x40.
header_cmdline() { dd if="$1" bs=64 skip=1 count=8 2>/dev/null | tr -d '\000'; }

# Everything outside the 512-byte command line field, as a digest.
outside_cmdline() {
  { head -c 64 "$1"; tail -c +577 "$1"; } | sha256sum | cut -d' ' -f1
}

# part <disk> <n> <PARTNAME> <partuuid> <controller>
part() {
  local disk=$1 n=$2 name=$3 uuid=$4 ctrl=$5 p major
  case "$disk" in
    nvme*) p=${disk}p$n major=259 ;;
    mmcblk*) p=${disk}p$n major=179 ;;
    *) p=$disk$n major=8 ;;
  esac
  local sys="$work/root/sys/devices/platform/bus@0/$ctrl/block/$disk/$p"
  mkdir -p "$sys" "$work/root/dev/disk/by-partuuid"
  printf 'MAJOR=%s\nMINOR=%s\nDEVNAME=%s\nDEVTYPE=partition\nPARTN=%s\nPARTNAME=%s\n' "$major" "$n" "$p" "$n" "$name" >"$sys/uevent"
  echo "$major:$n" >"$sys/dev"
  ln -sfn "$sys" "$work/root/sys/class/block/$p"
  : >"$work/root/dev/$p"
  [ -z "$uuid" ] || ln -sfn "$work/root/dev/$p" "$work/root/dev/disk/by-partuuid/$uuid"
}

# Two disks provisioned from the same build: every label twice. The NVMe has
# the pinned PARTUUIDs; the SD card its own. / runs from ROOT_MM (default the
# NVMe's APP, 259:1), the way /proc/self/mountinfo reports it.
fresh() {
  rm -rf "$work/root"
  mkdir -p "$work/root/proc" "$work/root/sys/class/block" "$work/root/dev"
  head -c 4096 /dev/zero >"$work/root/dev/zero"
  local d
  for d in nvme0n1:14160000.pcie mmcblk0:3400000.mmc; do
    mkdir -p "$work/root/sys/devices/platform/bus@0/${d#*:}/block/${d%%:*}"
    ln -sfn "$work/root/sys/devices/platform/bus@0/${d#*:}/block/${d%%:*}" "$work/root/sys/class/block/${d%%:*}"
  done
  part nvme0n1 1 APP "$pa" 14160000.pcie
  part nvme0n1 2 APP_b "$pb" 14160000.pcie
  part nvme0n1 3 A_kernel "" 14160000.pcie
  part nvme0n1 4 B_kernel "" 14160000.pcie
  part mmcblk0 1 APP "$pa-sd" 3400000.mmc
  part mmcblk0 2 APP_b "$pb-sd" 3400000.mmc
  part mmcblk0 3 A_kernel "" 3400000.mmc
  part mmcblk0 4 B_kernel "" 3400000.mmc
  local k
  for k in nvme0n1p3 nvme0n1p4 mmcblk0p3 mmcblk0p4; do
    bootimg "$work/root/dev/$k" "$BSP_CMDLINE"
  done
  echo "${1-}" >"$work/root/proc/cmdline"
  mkdir -p "$work/root/proc/self"
  printf '%s\n' \
    "20 1 ${ROOT_MM:-259:1} / / ro,relatime shared:1 - erofs /dev/root ro" \
    "21 20 0:20 / /proc rw,nosuid shared:2 - proc proc rw" \
    "22 20 259:16 / /var rw,relatime shared:3 - btrfs /dev/nvme0n1p16 rw" \
    >"$work/root/proc/self/mountinfo"
}

# As avocadoctl runs it: sh -c <text> carry-root-pins <slot>.
run() {
  out=$(PATH="$work/bin:$PATH" $INIT_SH -c "$(cat "$work/carry")" carry-root-pins "$1" 2>&1)
  rc=$?
}

PINS="avocado.root_partuuid=$PA avocado.root_partuuid_b=$PB"

# Running slot A (pinned by provision), the update wrote slot B on the NVMe.
fresh "$BSP_CMDLINE $PINS"
before=$(outside_cmdline "$work/root/dev/nvme0n1p4")
sd_before=$(sha256sum <"$work/root/dev/mmcblk0p4")
run 1
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "$BSP_CMDLINE $PINS" ]; then
  pass "slot 1: the B_kernel boot.img on the pinned disk gets the running pins"
else
  fail "slot 1: rc=$rc header='$(header_cmdline "$work/root/dev/nvme0n1p4")': $out"
fi
if [ "$(outside_cmdline "$work/root/dev/nvme0n1p4")" = "$before" ]; then
  pass "only the 512-byte command line field changes"
else
  fail "bytes outside the command line field changed"
fi
if [ "$(sha256sum <"$work/root/dev/mmcblk0p4")" = "$sd_before" ] \
  && [ "$(header_cmdline "$work/root/dev/nvme0n1p3")" = "$BSP_CMDLINE" ]; then
  pass "the SD card's B_kernel and the running A_kernel are untouched"
else
  fail "a partition other than the pinned disk's B_kernel changed"
fi

fresh "$BSP_CMDLINE $PINS"
run 0
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p3")" = "$BSP_CMDLINE $PINS" ] \
  && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "$BSP_CMDLINE" ]; then
  pass "slot 0: A_kernel gets the pins"
else
  fail "slot 0: rc=$rc: $out"
fi

# A boot.img that already carries pins (from an older bundle, or another
# provision) has them replaced, not duplicated.
fresh "$PINS"
bootimg "$work/root/dev/nvme0n1p4" "$BSP_CMDLINE avocado.root_partuuid=OLD-A quiet avocado.root_partuuid_b=OLD-B"
run 1
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "$BSP_CMDLINE quiet $PINS" ]; then
  pass "stale pins in the new boot.img are replaced"
else
  fail "stale pins: rc=$rc header='$(header_cmdline "$work/root/dev/nvme0n1p4")'"
fi

# Quoted values keep their bytes: only the pin words are replaced.
fresh "$PINS"
bootimg "$work/root/dev/nvme0n1p4" 'console=ttyTCU0 init.msg="two  spaces" avocado.root_partuuid=OLD-A quiet'
run 1
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "console=ttyTCU0 init.msg=\"two  spaces\" quiet $PINS" ]; then
  pass "text other than the pins keeps its whitespace"
else
  fail "quoted whitespace: rc=$rc header='$(header_cmdline "$work/root/dev/nvme0n1p4")'"
fi

# Pin-like text inside a quoted value is part of that value, not a pin.
fresh "$PINS"
bootimg "$work/root/dev/nvme0n1p4" 'init.msg="keep avocado.root_partuuid=example" quiet avocado.root_partuuid_b=OLD-B'
run 1
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "init.msg=\"keep avocado.root_partuuid=example\" quiet $PINS" ]; then
  pass "pin-like text inside quotes is kept"
else
  fail "quoted pin-like text: rc=$rc header='$(header_cmdline "$work/root/dev/nvme0n1p4")'"
fi

# The initrd booted the SD by fallback, and the pinned NVMe enumerated later:
# the pins resolve, but they do not name the running install. Skip, and
# touch neither disk.
ROOT_MM=179:2 fresh "$BSP_CMDLINE $PINS"
nv_before=$(sha256sum <"$work/root/dev/nvme0n1p4")
sd_before=$(sha256sum <"$work/root/dev/mmcblk0p4")
run 1
if [ "$rc" -eq 0 ] && [ "$(sha256sum <"$work/root/dev/nvme0n1p4")" = "$nv_before" ] \
  && [ "$(sha256sum <"$work/root/dev/mmcblk0p4")" = "$sd_before" ] \
  && echo "$out" | grep -q "do not name the running install"; then
  pass "pins that name another disk than / are not carried"
else
  fail "fallback root: rc=$rc: $out"
fi

# Running from slot B: / on APP_b still names the pinned install.
ROOT_MM=259:2 fresh "$BSP_CMDLINE $PINS"
run 0
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p3")" = "$BSP_CMDLINE $PINS" ]; then
  pass "running from APP_b, A_kernel gets the pins"
else
  fail "slot B root: rc=$rc: $out"
fi

# No pins on the running command line: nothing to carry, and not an error.
fresh "$BSP_CMDLINE"
run 1
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "$BSP_CMDLINE" ] \
  && echo "$out" | grep -q "has no rootfs pins"; then
  pass "an unpinned running system leaves the boot.img as built"
else
  fail "unpinned: rc=$rc: $out"
fi

# Pins that name no partition here: the initrd booted by fallback. Skip.
fresh "$BSP_CMDLINE avocado.root_partuuid=00000000-0000-0000-0000-000000000001 avocado.root_partuuid_b=00000000-0000-0000-0000-000000000002"
run 1
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "$BSP_CMDLINE" ] \
  && echo "$out" | grep -q "WARNING"; then
  pass "pins that resolve to nothing are not carried"
else
  fail "absent pins: rc=$rc: $out"
fi

# Pins split across the two disks do not describe one install. Skip.
fresh "$BSP_CMDLINE avocado.root_partuuid=$PA avocado.root_partuuid_b=${PB}-SD"
run 1
if [ "$rc" -eq 0 ] && [ "$(header_cmdline "$work/root/dev/nvme0n1p4")" = "$BSP_CMDLINE" ] \
  && [ "$(header_cmdline "$work/root/dev/mmcblk0p4")" = "$BSP_CMDLINE" ]; then
  pass "pins on two different disks are not carried"
else
  fail "split pins: rc=$rc: $out"
fi

# A command line that would not fit fails the update before the slot flip.
long=$(printf 'x%.0s' $(seq 1 420))
fresh "$PINS"
bootimg "$work/root/dev/nvme0n1p4" "$long"
before=$(sha256sum <"$work/root/dev/nvme0n1p4")
run 1
if [ "$rc" -ne 0 ] && [ "$(sha256sum <"$work/root/dev/nvme0n1p4")" = "$before" ] \
  && echo "$out" | grep -q "boot.img holds 511"; then
  pass "a command line past 511 bytes fails without writing"
else
  fail "overlong: rc=$rc: $out"
fi

# Not a boot image: fail rather than scribble on it.
fresh "$PINS"
printf 'not a boot image' >"$work/root/dev/nvme0n1p4"
run 1
if [ "$rc" -ne 0 ] && [ "$(cat "$work/root/dev/nvme0n1p4")" = "not a boot image" ]; then
  pass "a partition without the ANDROID! magic is refused"
else
  fail "no magic: rc=$rc: $out"
fi

# An unknown slot number is an error.
fresh "$PINS"
run 2
if [ "$rc" -ne 0 ] && echo "$out" | grep -q "unknown Tegra slot"; then
  pass "an unknown slot is refused"
else
  fail "unknown slot: rc=$rc: $out"
fi

echo
if [ "$failures" -eq 0 ]; then
  echo "test-ota-carry-root-pins: PASS"
  exit 0
fi
echo "test-ota-carry-root-pins: FAIL ($failures)"
exit 1
