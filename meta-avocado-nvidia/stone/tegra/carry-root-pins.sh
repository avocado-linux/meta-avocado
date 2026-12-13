# shellcheck shell=sh
# Carry the rootfs PARTUUID pins across a Jetson OS update.
#
# Provisioning makes two random PARTUUIDs for APP and APP_b and appends them to
# the command line in the boot.img it repacks, as avocado.root_partuuid= and
# avocado.root_partuuid_b=. avocado-tegra-init mounts the partition they name,
# which is what keeps a second provisioned medium (an SD card that enumerates
# before the NVMe) from supplying the rootfs. The boot.img an OS update writes
# to A_kernel/B_kernel comes from the build hook, which cannot know the pins:
# every provision makes new ones. Without this step the first update drops
# them, and a boot with no BootCurrent signal mounts the first APP to appear.
#
# This is not a file on the device. The stone manifests embed it verbatim as
# the first update `activate` action, `sh -c <this> carry-root-pins
# {inactive_slot}`, so it runs from the bundle on any rootfs the update starts
# from, including one shipped before this step existed. avocadoctl runs it
# after the kernel partition is written and before nvbootctrl flips the slot,
# so a failure here aborts the update with the running slot still active.
# test-ota-carry-root-pins.sh checks the manifests carry this exact text.
#
# $1 is the slot the update wrote, as nvbootctrl numbers it: 0 = A_kernel,
# 1 = B_kernel. Only sh, cat, dd, tr, wc and readlink, and dd only with
# if=, of=, bs=, count=, skip= and seek=: the Jetson rootfs runs a busybox
# dd built without conv=, so conv=notrunc fails there.
set -euf

case "${1:-}" in
  0) kpart=A_kernel ;;
  1) kpart=B_kernel ;;
  *)
    echo "carry-root-pins: unknown Tegra slot '${1:-}'" >&2
    exit 1
    ;;
esac

pin_a=""
pin_b=""
read -r cmdline </proc/cmdline
# shellcheck disable=SC2086 # the command line is a word list
for w in $cmdline; do
  case "$w" in
    avocado.root_partuuid=*) pin_a=${w#*=} ;;
    avocado.root_partuuid_b=*) pin_b=${w#*=} ;;
  esac
done
if [ -z "$pin_a" ] || [ -z "$pin_b" ]; then
  # Provisioned before the pins existed, or from a prebuilt boot.img. There
  # is nothing to carry, and the update keeps today's behaviour.
  echo "carry-root-pins: the running command line has no rootfs pins; $kpart left as built"
  exit 0
fi

# The pins must name the install this system is running: avocadoctl wrote
# $kpart on the disk behind /, so that is the disk to patch. udev keeps
# PARTUUIDs lower-cased.
part_of() {
  link=/dev/disk/by-partuuid/$(echo "$1" | tr 'A-F' 'a-f')
  [ -e "$link" ] || return 0
  part=$(readlink -f "$link")
  echo "${part##*/}"
}
disk_of() {
  sys=$(readlink -f "/sys/class/block/$1")
  sys=${sys%/*}
  echo "${sys##*/}"
}
# The device behind /, as major:minor: the last mount on / in mountinfo.
rootmm=""
while read -r _ _ mm _ mp _; do
  [ "$mp" != / ] || rootmm=$mm
done </proc/self/mountinfo
part_a=$(part_of "$pin_a")
part_b=$(part_of "$pin_b")
disk=""
if [ -n "$part_a" ] && [ -n "$part_b" ]; then
  disk=$(disk_of "$part_a")
  [ "$(disk_of "$part_b")" = "$disk" ] || disk=""
fi
running=""
for p in $part_a $part_b; do
  [ "$(cat "/sys/class/block/$p/dev")" != "$rootmm" ] || running=yes
done
if [ -z "$disk" ] || [ -z "$running" ]; then
  # The pins name partitions that are gone, not on one disk, or not the one
  # / runs from: the initrd booted by fallback, and the pins describe some
  # other install. Patching that disk would leave this update unpinned and
  # rewrite the other install's kernel.
  echo "carry-root-pins: WARNING: the pinned rootfs PARTUUIDs do not name the running install;"
  echo "carry-root-pins:          $kpart left as built. Re-provision to restore the pins."
  exit 0
fi

dev=""
set +f
for ue in /sys/class/block/"$disk"/*/uevent; do
  while read -r line; do
    [ "$line" = "PARTNAME=$kpart" ] || continue
    [ -z "$dev" ] || {
      echo "carry-root-pins: two partitions named $kpart on $disk" >&2
      exit 1
    }
    dev=${ue%/uevent}
    dev=/dev/${dev##*/}
  done <"$ue"
done
set -f
[ -n "$dev" ] || {
  echo "carry-root-pins: no partition named $kpart on $disk" >&2
  exit 1
}

# Android boot image header v0-v2: magic "ANDROID!" at 0, the command line in
# 512 bytes at 0x40, NUL-padded. Nothing in the header checksums it.
magic=$(dd if="$dev" bs=8 count=1 2>/dev/null)
[ "$magic" = "ANDROID!" ] || {
  echo "carry-root-pins: $dev holds no Android boot image" >&2
  exit 1
}
old=$(dd if="$dev" bs=64 skip=1 count=8 2>/dev/null | tr -d '\000')
# Drop only whole pin words outside double quotes, as the kernel parses them,
# and keep every other byte: a quoted value keeps its repeated spaces and any
# pin-like text inside it. Split on single spaces so an empty field (one of
# several spaces in a row) survives; each word keeps the space after it.
rest=$old
new=""
inq=0
while [ -n "$rest" ]; do
  case "$rest" in
    *" "*)
      w=${rest%%" "*}
      rest=${rest#*" "}
      sep=" "
      ;;
    *)
      w=$rest
      rest=""
      sep=""
      ;;
  esac
  drop=""
  if [ "$inq" = 0 ]; then
    case "$w" in
      avocado.root_partuuid=* | avocado.root_partuuid_b=*) drop=yes ;;
    esac
  fi
  # An odd number of quotes in the word opens or closes a quoted value.
  q=$(printf '%s' "$w" | tr -cd '"')
  [ $((${#q} % 2)) = 0 ] || inq=$((1 - inq))
  [ -n "$drop" ] || new="$new$w$sep"
done
pins="avocado.root_partuuid=$pin_a avocado.root_partuuid_b=$pin_b"
case "$new" in
  "" | *" ") new="$new$pins" ;;
  *) new="$new $pins" ;;
esac
len=$(printf '%s' "$new" | wc -c)
[ "$len" -le 511 ] || {
  echo "carry-root-pins: the pinned command line is $len bytes; boot.img holds 511." >&2
  echo "carry-root-pins: Shorten kernel.cmdline / cmdline_extra." >&2
  exit 1
}
# Rewrite the first 0x240 bytes in place: the 64 header bytes before the
# command line as they are, then the new line, NUL-padded to 512. 1<> opens
# the partition read-write without truncating and every write advances the
# same offset, so nothing needs dd's seek= or conv=notrunc.
{
  dd if="$dev" bs=64 count=1 2>/dev/null
  printf '%s' "$new"
  dd if=/dev/zero bs=1 count=$((512 - len)) 2>/dev/null
} 1<>"$dev"
sync
got=$(dd if="$dev" bs=64 skip=1 count=8 2>/dev/null | tr -d '\000')
[ "$got" = "$new" ] || {
  echo "carry-root-pins: read-back of the $dev command line does not match" >&2
  exit 1
}
echo "carry-root-pins: $kpart ($dev) now pins APP=$pin_a APP_b=$pin_b"
