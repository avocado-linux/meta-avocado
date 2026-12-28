#!/usr/bin/env bash
# Host test for the QCS6490 QTEE /var key backend (files/var-hwkey.sh). No QTEE
# here: qtee_supplicant and qtee-var-key are stubs. The stub "TA" keeps its token
# as files in the supplicant's store and derives from their exact bytes, with a
# per-run "device secret" outside the store, so what is asserted is the
# contract the backend keeps with cryptsetup-var.sh: the TA's storage
# round-trips through the token as one text line, derive reproduces the
# passphrase from the blob alone, the scratch stores are emptied after every
# call, and every bad blob is a refusal rather than a wrong passphrase or a
# write outside the stores.
# ok/bad only print and count and cannot fail, so A && ok || bad is an if-else.
# shellcheck disable=SC2015
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
backend="$here/../files/var-hwkey.sh"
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
for t in openssl gzip sha256sum; do
  command -v "$t" >/dev/null 2>&1 || {
    echo "SKIP: host missing $t"
    exit 0
  }
done

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/bin" "$work/varlib" "$work/run" "$work/tas/qcm6490"
touch "$work/tas/qcm6490/FD02C9DA-306C-48C7-A49C-BBD827AE86EE.mbn"
export PATH="$work/bin:$PATH" LOG="$work/log" TMPDIR="$work/run" AVOCADO_QTEE_RUN="$work/run" \
  AVOCADO_QTEE_VAR_LIB="$work/varlib" AVOCADO_QTEE_TA_DIR="$work/tas" \
  AVOCADO_QTEE_LOG="$work/supplicant.log" SECRET="$work/device-secret" PROBE_FAILS="$work/probe-fails"
store="$work/varlib/tee/qtee_supplicant"
head -c 32 /dev/urandom >"$SECRET"

# qtee_supplicant: runs until killed, records that it started and stopped.
cat >"$work/bin/qtee_supplicant" <<'S'
#!/bin/sh
echo "supplicant start" >> "$LOG"
trap 'echo "supplicant stop" >> "$LOG"; exit 0' TERM
while :; do sleep 0.1; done
S
# qtee-var-key: the TA. new writes a token (two objects, a directory file and
# the .bak copies QTEE keeps); derive refuses unless every primary file is the
# one it wrote (QTEE's integrity check and device binding), then prints
# sha256(secret || files).
cat >"$work/bin/qtee-var-key" <<'S'
#!/bin/sh
echo "qtee-var-key $*" >> "$LOG"
d="$AVOCADO_QTEE_VAR_LIB/tee/qtee_supplicant/TAUUID"
case "$1" in
  # The first polls after the supplicant starts fail while the TA loads, and
  # libckteec says so on stdout (seen on QCS6490): $STATE/probe_fails_left.
  probe)
    n=$(cat "$PROBE_FAILS" 2>/dev/null || echo 0)
    if [ "$n" -gt 0 ]; then
      echo $((n - 1)) > "$PROBE_FAILS"
      echo "ERR [1234] LT:ckteec_invoke_init:304: TEEC open session failed ffff0008 from 3"
      exit 1
    fi
    exit 0 ;;
  new)
    mkdir -p "$d"
    head -c 4096 /dev/urandom > "$d/objA"; head -c 4096 /dev/urandom > "$d/objB"
    head -c 300 /dev/urandom > "$d/TAUUID"; head -c 90 /dev/urandom > "$d/vTable"
    for f in objA objB TAUUID vTable; do cp "$d/$f" "$d/$f.bak"; done
    cat "$d/objA" "$d/objB" "$d/TAUUID" "$d/vTable" | sha256sum > "$AVOCADO_QTEE_VAR_LIB/../written" ;;
  derive)
    [ -e "$d/objA" ] || { echo "C_Login(user) failed: 0x102" >&2; exit 1; }
    cat "$d/objA" "$d/objB" "$d/TAUUID" "$d/vTable" 2>/dev/null | sha256sum \
      | cmp -s - "$AVOCADO_QTEE_VAR_LIB/../written" || { echo "C_Initialize failed: 0x30" >&2; exit 1; }
    cat "$SECRET" "$d/objA" "$d/objB" "$d/TAUUID" "$d/vTable" | openssl dgst -sha256 -binary ;;
esac
S
chmod +x "$work/bin/"*

# --- probe / name ---
AVOCADO_QTEE_DEV="$work/no-tee" sh "$backend" probe && bad "probe passed without /dev/tee0" || ok "probe refuses without the TEE device"
AVOCADO_QTEE_DEV="$work/tas" sh "$backend" probe && bad "probe accepted a directory as the TEE device" || ok "probe wants a character device"
export AVOCADO_QTEE_DEV=/dev/zero
sh "$backend" probe && ok "probe passes with the TEE device, tools and the TA present" || bad "probe failed with everything present"
mv "$work/tas/qcm6490" "$work/tas/other-soc-missing"
sh "$backend" probe && bad "probe passed without the PKCS#11 TA" || ok "probe refuses a TA for a different chipset"
rm -rf "$work/tas/other-soc-missing"
mkdir -p "$work/tas/qcm6490" && touch "$work/tas/qcm6490/FD02C9DA-306C-48C7-A49C-BBD827AE86EE.mbn"
[ "$(sh "$backend" name)" = qtee ] && ok "backend name is qtee" || bad "name: $(sh "$backend" name)"

# --- new ---
: >"$LOG"
sh "$backend" new "$work/blob" || bad "new failed"
[ "$(wc -l <"$work/blob")" -eq 1 ] && ok "blob is one text line" || bad "blob lines: $(wc -l <"$work/blob")"
head -c 6 "$work/blob" | grep -q '^qtee1;' && ok "blob carries its format tag" || bad "blob head: $(head -c 20 "$work/blob")"
grep -q '\.bak:' "$work/blob" && bad "the .bak copies went into the blob" || ok "the .bak copies are left out"
[ "$(tr ';' '\n' <"$work/blob" | grep -c ':')" -eq 4 ] && ok "every primary storage file is in the blob" || bad "records: $(tr ';' '\n' <"$work/blob" | grep -c ':')"
[ ! -e "$store" ] && ok "the store is scrubbed after new" || bad "TA storage left in the store after new"
grep -q "supplicant stop" "$LOG" && ok "the supplicant is stopped after new" || bad "supplicant left running after new"

# --- derive ---
sh "$backend" derive "$work/blob" >"$work/pass" || bad "derive failed"
[ "$(wc -c <"$work/pass")" -eq 32 ] && ok "passphrase is the 32-byte HMAC" || bad "passphrase bytes: $(wc -c <"$work/pass")"
sh "$backend" derive "$work/blob" | cmp -s - "$work/pass" && ok "derive is deterministic" || bad "derive not deterministic"
[ ! -e "$store" ] && ok "the store is scrubbed after derive" || bad "TA storage left in the store after derive"
# A fresh boot: the TA is not loaded yet, so the first polls fail and libckteec
# prints on stdout. The passphrase must still be exactly the 32 MAC bytes.
echo 3 >"$PROBE_FAILS"
sh "$backend" derive "$work/blob" | cmp -s - "$work/pass" && ok "failed polls while the TA loads leave the passphrase clean" || bad "poll output leaked into the passphrase"
[ "$(cat "$PROBE_FAILS")" = 0 ] && ok "derive waited through the failed polls" || bad "polls left: $(cat "$PROBE_FAILS")"
[ "$(grep -c "supplicant start" "$LOG")" -eq "$(grep -c "supplicant stop" "$LOG")" ] && ok "every supplicant started was stopped" || bad "supplicant start/stop: $(grep -c start "$LOG")/$(grep -c stop "$LOG")"

# A TA that never loads (e.g. signing mismatch) gets one polling budget per
# boot. Accelerate the client's sleep only, leaving the supplicant stub alone.
# shellcheck disable=SC2016
printf '#!/bin/sh\n[ "$1" = 0.5 ] || exec /bin/sleep "$@"\n' >"$work/bin/sleep"
chmod +x "$work/bin/sleep"
echo 20 >"$PROBE_FAILS"
sh "$backend" derive "$work/blob" >"$work/out" 2>"$work/error" && bad "unavailable TA derived a key" || ok "TA readiness times out"
[ ! -s "$work/out" ] && [ ! -e "$store" ] && grep -q 'TA did not answer' "$work/error" && ok "timeout scrubs storage and reports failure" || bad "timeout cleanup or diagnostic"
: >"$LOG"
sh "$backend" probe && bad "probe ignored timeout" || ok "probe remembers timeout"
sh "$backend" new "$work/retry" 2>/dev/null && bad "retried unavailable TA" || ok "new refuses after timeout"
[ ! -s "$LOG" ] && ok "no second supplicant or poll" || bad "repeated TA attempt"
mkdir "$work/next-boot"
AVOCADO_QTEE_RUN="$work/next-boot" sh "$backend" derive "$work/blob" | cmp -s - "$work/pass" && ok "next boot retries the original token" || bad "timeout persisted across boots"
rm "$work/bin/sleep" "$work/run/avocado-qtee-unavailable"

# --- refusals ---
# One base64 character changed inside a record: QTEE's integrity check refuses.
awk -F';' 'BEGIN{OFS=";"} {r=$3; i=index(r,":")+40; c=substr(r,i,1); n=(c=="A")?"B":"A"; $3=substr(r,1,i-1) n substr(r,i+1); print}' "$work/blob" >"$work/tampered"
sh "$backend" derive "$work/tampered" >"$work/out" 2>/dev/null && bad "a tampered blob yielded a passphrase" || ok "a tampered blob yields nothing"
[ -s "$work/out" ] && bad "bytes written despite the refusal" || ok "no partial passphrase on refusal"

echo "not-a-blob" >"$work/foreign"
sh "$backend" derive "$work/foreign" >/dev/null 2>&1 && bad "a blob without the format tag was used" || ok "a blob without the format tag is refused"

data=$(printf 'x' | gzip -c | openssl base64 -A)
printf 'qtee1;tee/qtee_supplicant/../../../escape:%s\n' "$data" >"$work/traverse"
sh "$backend" derive "$work/traverse" >/dev/null 2>&1 && bad "a .. path was accepted" || ok "a blob path with .. is refused"
[ ! -e "$work/escape" ] && [ ! -e "$work/varlib/escape" ] && ok "nothing written outside the stores" || bad "a blob wrote outside the stores"

printf 'qtee1;elsewhere/file:%s\n' "$data" >"$work/outside"
sh "$backend" derive "$work/outside" >/dev/null 2>&1 && bad "a path outside the stores was accepted" || ok "a blob path outside the two stores is refused"
[ ! -e "$work/varlib/elsewhere" ] && ok "nothing written for a path outside the stores" || bad "wrote $work/varlib/elsewhere"

printf 'qtee1;tee/qtee_supplicant/f:%%%%%%\n' >"$work/garbage"
sh "$backend" derive "$work/garbage" >/dev/null 2>&1 && bad "an undecodable record was accepted" || ok "an undecodable record is refused"

# --- a mount on a store is real storage, even in the initramfs ---
for m in "$work/varlib/tee" "$work/varlib/qtee_supplicant/vendor/tzstorage" "$work/varlib" "$work"; do
  mkdir -p "$store" && echo keep >"$store/real"
  name=${m#"$work"}; name=${name#/}; name=${name:-the parent of var/lib}
  printf '/dev/sda1 %s ext4 rw 0 0\n' "$m" >"$work/mounts"
  AVOCADO_QTEE_MOUNTS="$work/mounts" sh "$backend" new "$work/blob3" 2>"$work/refusal" && bad "new ran with a mount on $name" || ok "new refuses with a mount on $name"
  AVOCADO_QTEE_MOUNTS="$work/mounts" sh "$backend" derive "$work/blob" >"$work/out" 2>>"$work/refusal" && bad "derive ran with a mount on $name" || ok "derive refuses with a mount on $name"
  [ "$(cat "$store/real" 2>/dev/null)" = keep ] && ok "the mounted store is left intact" || bad "the mounted store was emptied ($name)"
  [ -s "$work/out" ] && bad "derive printed a passphrase despite the mount" || true
  grep -q "is a mount" "$work/refusal" && ok "the refusal names the mount" || bad "refusal: $(cat "$work/refusal")"
done
rm -rf "$store"
printf '/dev/sda1 %s ext4 rw 0 0\n' "$work/varlib-other" "$work/varlib/teeth" >"$work/mounts"
AVOCADO_QTEE_MOUNTS="$work/mounts" sh "$backend" derive "$work/blob" | cmp -s - "$work/pass" && ok "unrelated mounts do not block derive" || bad "an unrelated mount blocked derive"

# --- the default store outside the initramfs is never touched ---
if unshare -rm true 2>/dev/null && [ ! -e /etc/initrd-release ]; then
  if unshare -rm bash -c "
      mount -t tmpfs none /var/lib && mkdir -p /var/lib/tee/qtee_supplicant && echo keep > /var/lib/tee/qtee_supplicant/real
      unset AVOCADO_QTEE_VAR_LIB
      sh '$backend' new '$work/blob2' 2>'$work/refusal' && exit 10
      sh '$backend' derive '$work/blob' >/dev/null 2>>'$work/refusal' && exit 11
      [ \"\$(cat /var/lib/tee/qtee_supplicant/real)\" = keep ] || exit 12"; then
    ok "outside the initramfs the real /var/lib store is refused and left intact"
  else
    bad "the real /var/lib store was used or emptied outside the initramfs (rc $?)"
  fi
  grep -q "refusing to use /var/lib outside the initramfs" "$work/refusal" && ok "the refusal says why" || bad "refusal: $(cat "$work/refusal")"
else
  echo "  skip - no user namespaces (or running in an initramfs)"
fi

echo
echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
