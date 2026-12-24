#!/usr/bin/env bash
# Host test: build a fake /var/log/journal with boot directories of known age
# and size, run avocado-journal-cleanup against it, and check which directories
# are left. systemctl is a stub; a fake /proc holds journald's open files.
# ok/bad only print and count and cannot fail, so A && ok || bad is an if-else.
# shellcheck disable=SC2015
set -u
here=$(cd "$(dirname "$0")" && pwd)
script=$here/../files/avocado-journal-cleanup
conf=$here/../files/journal-cleanup.conf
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

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# id N: a machine-id made from the number N.
id() { printf '%032x' "$1"; }

# setup: a new root with an empty journal, KEEP_BOOTS=5 (the build default is
# 10), MAX_USE_MIB=256 and a systemctl stub that reports no journald.
setup() {
  r=$work/root
  rm -rf "$r"
  mkdir -p "$r/var/log/journal" "$r/etc" "$r/run" "$r/usr/lib/avocado" "$work/bin"
  sed -e 's/@KEEP_BOOTS@/5/' -e 's/@MAX_USE_MIB@/256/' "$conf" >"$r/usr/lib/avocado/journal-cleanup.conf"
  echo 0 >"$work/journald-pid"
  cat >"$work/bin/systemctl" <<S
#!/bin/sh
cat "$work/journald-pid"
S
  chmod +x "$work/bin/systemctl"
}

# boot N KIB: a boot directory for machine-id N with a KIB KiB journal file and
# a modification time N hours after a fixed date, so a larger N is newer.
boot() {
  d=$r/var/log/journal/$(id "$1")
  mkdir -p "$d"
  dd if=/dev/zero of="$d/system.journal" bs=1024 count="$2" 2>/dev/null
  touch -t "$(printf '202601%02d%02d00' $((1 + $1 / 24)) $(($1 % 24)))" "$d"
}

current() { id "$1" >"$r/etc/machine-id"; }

run() { PATH="$work/bin:$PATH" AVOCADO_JOURNAL_CLEANUP_ROOT="$r" sh "$script"; }

has() { [ -d "$r/var/log/journal/$(id "$1")" ]; }

left() { find "$r/var/log/journal" -mindepth 1 -maxdepth 1 -type d | wc -l | tr -d ' '; }

echo "KEEP_BOOTS"
setup
for n in 1 2 3 4 5 6 7 8; do boot "$n" 4; done
boot 9 4
current 9
out=$(run)
[ "$(left)" = 5 ] && ok "9 boots, KEEP_BOOTS=5: 5 directories are left" || bad "left $(left): $out"
has 9 && has 8 && has 7 && has 6 && has 5 && ok "the 5 newest are kept" || bad "wrong ones kept: $out"
has 4 || has 1 && bad "an old directory is left: $out" || ok "the 4 oldest are removed"
echo "$out" | grep -q "removed 4" && ok "the summary counts 4 removals" || bad "summary: $out"

echo "the current boot always counts and is kept"
setup
for n in 2 3 4 5 6 7; do boot "$n" 4; done
boot 1 4
current 1
run >/dev/null
has 1 && ok "the current boot is kept although it is the oldest directory" || bad "current removed"
[ "$(left)" = 5 ] && has 7 && has 4 && ! has 3 && ok "it is one of the 5: the 4 newest others are kept" || bad "left $(left)"

echo "MAX_USE_MIB"
setup
mkdir -p "$r/etc/avocado/journal-cleanup.conf.d"
echo "MAX_USE_MIB=1" >"$r/etc/avocado/journal-cleanup.conf.d/50-size.conf"
for n in 1 2 3 4; do boot "$n" 400; done
current 4
out=$(run)
has 4 && has 3 && ! has 2 && ! has 1 && ok "4 x 400 KiB, MAX_USE_MIB=1: the 2 oldest are removed" || bad "size rule: $out"
[ "$(du -sk "$r/var/log/journal" | cut -f1)" -le 1024 ] && ok "the journal is at or below 1 MiB" || bad "still $(du -sk "$r/var/log/journal")"

echo "the current boot alone above MAX_USE_MIB"
setup
echo "MAX_USE_MIB=1" >"$r/usr/lib/avocado/journal-cleanup.conf"
boot 1 100
boot 2 1500
current 2
out=$(run)
has 2 && ! has 1 && ok "the other boot is removed, the current boot is kept" || bad "big current: $out"
echo "$out" | grep -q "SystemMaxUse" && ok "a message explains the current boot is above the limit" || bad "no message: $out"

echo "no machine-id"
setup
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
out=$(run)
[ "$(left)" = 7 ] && ok "no machine-id and no journald: nothing is removed" || bad "removed without a current boot: $out"
echo "$out" | grep -q "cannot find" && ok "a message says why" || bad "no message: $out"
echo "garbage" >"$r/etc/machine-id"
run >/dev/null
[ "$(left)" = 7 ] && ok "an invalid machine-id is not used" || bad "used an invalid machine-id"

echo "machine-id from /run"
: >"$r/etc/machine-id"
id 2 >"$r/run/machine-id"
run >/dev/null
has 2 && [ "$(left)" = 5 ] && ok "an empty /etc/machine-id falls back to /run/machine-id" || bad "left $(left)"

echo "journald's open directory"
setup
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
current 7
mkdir -p "$r/proc/4242/fd"
ln -s "/var/volatile/log/journal/$(id 1)/system.journal" "$r/proc/4242/fd/30"
ln -s "/dev/null" "$r/proc/4242/fd/0"
echo 4242 >"$work/journald-pid"
run >/dev/null
has 1 && has 7 && ok "a directory with a file open in journald is kept" || bad "open directory removed"
[ "$(left)" = 5 ] && has 6 && has 4 && ! has 3 && ok "it counts as one of the 5" || bad "left $(left)"
: >"$r/etc/machine-id"
rm -rf "$r/var/log/journal/$(id 7)"
out=$(run)
has 1 && ok "journald's open directory is enough when there is no machine-id" || bad "open dir: $out"

echo "other entries"
setup
mkdir -p "$r/var/log/journal/remote" "$r/var/log/journal/$(id 1).ns"
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
touch -t 202001010000 "$r/var/log/journal/remote" "$r/var/log/journal/$(id 1).ns"
current 7
run >/dev/null
[ -d "$r/var/log/journal/remote" ] && [ -d "$r/var/log/journal/$(id 1).ns" ] && ok "names that are not a machine-id are not touched" || bad "other entry removed"

echo "settings"
setup
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
current 7
mkdir -p "$r/usr/lib/avocado/journal-cleanup.conf.d" "$r/etc/avocado/journal-cleanup.conf.d"
echo "KEEP_BOOTS=3" >"$r/usr/lib/avocado/journal-cleanup.conf.d/10.conf"
printf '# comment\n\nKEEP_BOOTS = 02\nMAX_USE_MIB=lots\nOTHER=1\n' >"$r/etc/avocado/journal-cleanup.conf.d/20.conf"
out=$(run)
[ "$(left)" = 2 ] && has 7 && has 6 && ok "/etc drop-in wins, spaces and a leading zero are accepted" || bad "left $(left): $out"
echo "$out" | grep -q "ignored 'MAX_USE_MIB=lots'" && ok "an invalid value is reported and ignored" || bad "invalid value: $out"
echo "$out" | grep -q "unknown key 'OTHER'" && ok "an unknown key is reported" || bad "unknown key: $out"

setup
for n in 1 2 3 4 5 6 7; do boot "$n" 400; done
current 7
printf 'KEEP_BOOTS=0\nMAX_USE_MIB=0\n' >"$r/usr/lib/avocado/journal-cleanup.conf"
run >/dev/null
[ "$(left)" = 7 ] && ok "0 disables both limits" || bad "left $(left)"

echo "boot order without a clock"
# Each boot starts at the same time and the flush stamps the directory 5 to 9
# seconds later, as on a board without an RTC. The clock does not show which
# boot is newer; only the boot-order file does.
setup
for n in 1 2 3 4 5 6 7 8; do
  d=$r/var/log/journal/$(id "$n")
  mkdir -p "$d"
  dd if=/dev/zero of="$d/system.journal" bs=1024 count=4 2>/dev/null
  touch -t "2026010100$(printf '%02d' $((5 + (n * 7) % 5)))" "$d"
  current "$n"
  run >/dev/null
done
has 8 && has 7 && has 6 && has 5 && has 4 && ok "after 8 boots the 5 newest boots are kept" || bad "kept $(ls "$r/var/log/journal")"
has 3 || has 2 || has 1 && bad "an older boot is left" || ok "the 3 oldest boots are removed"
[ "$(cat "$r/var/lib/avocado-journal-cleanup/boot-order" | wc -l | tr -d ' ')" = 5 ] && ok "the boot-order file drops removed boots" || bad "boot-order: $(cat "$r/var/lib/avocado-journal-cleanup/boot-order")"
# The newest boot gets the oldest modification time.
touch -t 202001010000 "$r/var/log/journal/$(id 8)"
boot 9 4
touch -t 202001010000 "$r/var/log/journal/$(id 9)"
current 9
run >/dev/null
has 8 && has 9 && ! has 4 && ok "a modification time in the past does not make a recent boot old" || bad "kept $(ls "$r/var/log/journal")"

echo "boots from before the boot-order file"
# The first run after an update has no boot-order file. It sorts the
# directories on disk by modification time and puts this boot last.
setup
for n in 1 2 3 4 5 6; do boot "$n" 4; done
boot 7 4
touch -t 202001010000 "$r/var/log/journal/$(id 7)"
current 7
run >/dev/null
has 7 && has 6 && has 5 && has 4 && has 3 && ! has 2 && ok "unlisted directories are sorted by modification time, this boot is newest" || bad "kept $(ls "$r/var/log/journal")"
[ "$(tr '\n' ' ' <"$r/var/lib/avocado-journal-cleanup/boot-order")" = "$(id 3) $(id 4) $(id 5) $(id 6) $(id 7) " ] && ok "the boot-order file lists every boot on disk, oldest first" || bad "boot-order: $(cat "$r/var/lib/avocado-journal-cleanup/boot-order")"

echo "a boot that does not run the service"
# journald creates the directory at the flush, but a boot gets into the
# boot-order file only when the service runs. A boot that is reset in between
# leaves a directory that is not in the file. It is newer than every listed
# boot, so the next run adds it to the file before this boot.
keep10() { printf 'KEEP_BOOTS=10\nMAX_USE_MIB=256\n' >"$r/usr/lib/avocado/journal-cleanup.conf"; }
setup
keep10
for n in 1 2 3 4 5 6 7 8 9 10 11 12; do
  boot "$n" 4
  [ "$n" = 11 ] && continue
  current "$n"
  run >/dev/null
done
has 11 && ok "boot 11 did not run the service: its directory is kept" || bad "kept $(ls "$r/var/log/journal")"
[ "$(left)" = 10 ] && ! has 1 && ! has 2 && has 3 && has 12 && ok "the 2 oldest boots are removed instead" || bad "kept $(ls "$r/var/log/journal")"
[ "$(tail -n 2 "$r/var/lib/avocado-journal-cleanup/boot-order" | tr '\n' ' ')" = "$(id 11) $(id 12) " ] && ok "boot 11 is in the boot-order file before boot 12" || bad "boot-order: $(cat "$r/var/lib/avocado-journal-cleanup/boot-order")"

setup
keep10
for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14; do
  boot "$n" 4
  case $n in 11 | 12 | 13) continue ;; esac
  current "$n"
  run >/dev/null
done
[ "$(left)" = 10 ] && has 11 && has 12 && has 13 && has 14 && has 5 && ! has 4 && ok "3 failed boots in a row are kept, the 4 oldest boots are removed" || bad "kept $(ls "$r/var/log/journal")"
[ "$(tail -n 4 "$r/var/lib/avocado-journal-cleanup/boot-order" | tr '\n' ' ')" = "$(id 11) $(id 12) $(id 13) $(id 14) " ] && ok "the failed boots are in the boot-order file by modification time" || bad "boot-order: $(cat "$r/var/lib/avocado-journal-cleanup/boot-order")"

echo "a boot-order file that lost its last lines"
setup
keep10
for n in 1 2 3 4 5 6 7 8 9 10; do
  boot "$n" 4
  current "$n"
  run >/dev/null
done
head -n 7 "$r/var/lib/avocado-journal-cleanup/boot-order" >"$work/boot-order.short"
mv "$work/boot-order.short" "$r/var/lib/avocado-journal-cleanup/boot-order"
boot 11 4
current 11
run >/dev/null
[ "$(left)" = 10 ] && has 8 && has 9 && has 10 && has 11 && ! has 1 && ok "the boots after the last line are kept, the oldest boot is removed" || bad "kept $(ls "$r/var/log/journal")"

echo "boot-order file cannot be written"
# The old file is read without error, so the script removes boots in the order
# it has in memory and writes the file after. The modification times are in
# the opposite order, so a fallback to them would remove the wrong boot.
setup
for n in 2 3 4 5 6; do
  boot "$n" 4
  current "$n"
  run >/dev/null
done
for n in 2 3 4 5 6; do touch -t "2026010100$((20 - n))" "$r/var/log/journal/$(id "$n")"; done
boot 7 4
touch -t 202601010001 "$r/var/log/journal/$(id 7)"
current 7
cp "$r/var/lib/avocado-journal-cleanup/boot-order" "$work/boot-order.before"
# /dev/full fails every write with ENOSPC, as a full /var does. A directory in
# the place of the new file is the fallback where /dev/full does not exist.
if [ -c /dev/full ]; then
  ln -s /dev/full "$r/var/lib/avocado-journal-cleanup/boot-order.new"
else
  mkdir "$r/var/lib/avocado-journal-cleanup/boot-order.new"
fi
out=$(run 2>&1)
[ "$(left)" = 5 ] && ! has 2 && has 3 && has 7 && ok "the oldest boot in the file is removed although the file cannot be written" || bad "kept $(ls "$r/var/log/journal"): $out"
echo "$out" | grep -q "cannot write" && ok "a message says the file was not written" || bad "no message: $out"
cmp -s "$work/boot-order.before" "$r/var/lib/avocado-journal-cleanup/boot-order" && ok "the old boot-order file is not changed" || bad "boot-order: $(cat "$r/var/lib/avocado-journal-cleanup/boot-order")"
rm -rf "$r/var/lib/avocado-journal-cleanup/boot-order.new"
run >/dev/null
[ "$(tr '\n' ' ' <"$r/var/lib/avocado-journal-cleanup/boot-order")" = "$(id 3) $(id 4) $(id 5) $(id 6) $(id 7) " ] && ok "the next run writes the file again" || bad "boot-order: $(cat "$r/var/lib/avocado-journal-cleanup/boot-order")"

echo "boot-order state directory cannot be created"
setup
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
current 7
mkdir -p "$r/var"
: >"$r/var/lib"
out=$(run 2>&1)
[ "$(left)" = 5 ] && has 7 && has 3 && ! has 2 && echo "$out" | grep -q "cannot write" && ok "boots are removed by modification time and a message says why" || bad "left $(left): $out"

echo "something other than a file in the place of the boot-order file"
setup
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
current 7
mkdir -p "$r/var/lib/avocado-journal-cleanup/boot-order"
out=$(run 2>&1)
[ "$(left)" = 7 ] && echo "$out" | grep -q "cannot read" && ok "nothing is removed and a message says why" || bad "left $(left): $out"

echo "boot-order file cannot be read"
# A grep stub that prints the first boot of the file and then fails, as a read
# error part way through the file would.
setup
for n in 2 3 4 5 6; do
  boot "$n" 4
  current "$n"
  run >/dev/null
done
boot 7 4
current 7
cp "$r/var/lib/avocado-journal-cleanup/boot-order" "$work/boot-order.before"
cat >"$work/bin/grep" <<S
#!/bin/sh
case "\$*" in
  *boot-order*) $(command -v grep) "\$@" | head -n 1; exit 2 ;;
esac
exec $(command -v grep) "\$@"
S
chmod +x "$work/bin/grep"
out=$(run)
[ "$(left)" = 6 ] && echo "$out" | grep -q "cannot read" && ok "nothing is removed and a message says why" || bad "left $(left): $out"
cmp -s "$work/boot-order.before" "$r/var/lib/avocado-journal-cleanup/boot-order" && ok "the boot-order file is not changed" || bad "boot-order: $(cat "$r/var/lib/avocado-journal-cleanup/boot-order")"
rm -f "$work/bin/grep"

echo "values out of range"
setup
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
current 7
mkdir -p "$r/etc/avocado/journal-cleanup.conf.d"
printf 'KEEP_BOOTS=99999999999999999999\nMAX_USE_MIB=9007199254740992\n' >"$r/etc/avocado/journal-cleanup.conf.d/50.conf"
out=$(run)
[ "$(left)" = 5 ] && ok "a value with more than 7 digits is ignored, the earlier value stays" || bad "left $(left): $out"
echo "$out" | grep -q "from 0 to 9999999" && ok "a message says why" || bad "no message: $out"
printf 'KEEP_BOOTS=0009999999\nMAX_USE_MIB=9999999\n' >"$r/etc/avocado/journal-cleanup.conf.d/50.conf"
boot 8 4
current 8
out=$(run)
[ "$(left)" = 6 ] && ok "the largest values keep every boot" || bad "left $(left): $out"

echo "other entries do not count toward MAX_USE_MIB"
setup
mkdir -p "$r/var/log/journal/remote"
dd if=/dev/zero of="$r/var/log/journal/remote/remote.journal" bs=1024 count=1500 2>/dev/null
echo "MAX_USE_MIB=1" >"$r/usr/lib/avocado/journal-cleanup.conf"
for n in 1 2 3; do boot "$n" 100; done
current 3
out=$(run)
[ "$(left)" = 4 ] && ok "a 1500 KiB remote directory does not remove boots" || bad "left $(left): $out"
echo "$out" | grep -q "SystemMaxUse" && bad "wrong message: $out" || ok "no message about the current boot"

echo "a removal that fails"
# An rm stub that fails for one directory, as a read-only or damaged file
# would. The directory stays on disk, so it must be counted and the size rule
# must try it again.
setup
cat >"$work/bin/rm" <<S
#!/bin/sh
case "\$*" in
  *"\$RM_FAIL"*) exit 1 ;;
esac
exec /bin/rm "\$@"
S
chmod +x "$work/bin/rm"
for n in 1 2 3 4 5 6 7; do boot "$n" 4; done
current 7
out=$(RM_FAIL=$(id 1) run)
has 1 && ! has 2 && has 3 && ok "the failed directory stays, the next oldest is removed" || bad "left $(ls "$r/var/log/journal"): $out"
echo "$out" | grep -q "kept 6 boot directories, removed 1" && ok "the summary counts the failed directory as kept" || bad "summary: $out"
echo "MAX_USE_MIB=1" >"$r/usr/lib/avocado/journal-cleanup.conf"
for n in 1 3 4 5 6 7; do dd if=/dev/zero of="$r/var/log/journal/$(id "$n")/system.journal" bs=1024 count=300 2>/dev/null; done
out=$(RM_FAIL=$(id 1) run)
[ "$(echo "$out" | grep -c "could not remove .*$(id 1)")" = 1 ] && ok "the size rule tries the failed directory again" || bad "no retry: $out"
has 1 && has 7 && has 6 && ! has 5 && ok "then it removes the next oldest until the limit holds" || bad "left $(ls "$r/var/log/journal"): $out"
rm -f "$work/bin/rm"

echo "no journal directory"
setup
rm -rf "$r/var/log/journal"
current 1
out=$(run)
rc=$?
[ "$rc" = 0 ] && echo "$out" | grep -q "does not exist" && ok "no /var/log/journal: exit 0" || bad "rc $rc: $out"

echo
echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
