#!/bin/sh
# /var hardware key backend for Qualcomm QCS6490/QCM6490: the QTEE PKCS#11 TA.
#
# QTEE (Qualcomm's TEE) runs OP-TEE's PKCS#11 TA, signed by Qualcomm. `new`
# initialises its token and has the TA generate a 256-bit HMAC key it will
# never export (qtee-var-key). The TA keeps the token in GP trusted storage,
# which QTEE encrypts and integrity-protects under a key only this SoC holds,
# then hands to qtee_supplicant to write as files under /var/lib. Those files
# are the blob: packed into one line, kept in the LUKS2 header as the
# avocado-hwkey token. `derive` puts them back, lets the TA load the token and
# prints HMAC-SHA256(key, fixed block). On another SoC, or after any change to
# the files, QTEE refuses the storage and no passphrase comes out.
#
# The supplicant's storage paths are compiled in (/var/lib/tee/qtee_supplicant
# and /var/lib/qtee_supplicant/vendor/tzstorage). In the initramfs /var is the
# ramfs root, not the real /var, so they are scratch here and are scrubbed after
# every use. The RPMB listener is deliberately not installed (minkipc bbappend):
# QTEE then has no path to RPMB, so nothing here can provision or depend on it.
#
# Contract (see cryptsetup-var.sh): probe | name | new <blob-file> | derive <blob-file>
set -eu

VAR_LIB=${AVOCADO_QTEE_VAR_LIB:-/var/lib}
TEE_DEV=${AVOCADO_QTEE_DEV:-/dev/tee0}
TA_UUID=FD02C9DA-306C-48C7-A49C-BBD827AE86EE
TA_DIR=${AVOCADO_QTEE_TA_DIR:-/usr/lib/qtee-tas}
SUPPLICANT_LOG=${AVOCADO_QTEE_LOG:-/run/avocado-qtee-supplicant.log}
TA_FAILED=${AVOCADO_QTEE_RUN:-/run}/avocado-qtee-unavailable
MOUNTS=${AVOCADO_QTEE_MOUNTS:-/proc/self/mounts}
# Relative to VAR_LIB, the only places a blob may write.
STORES="tee/qtee_supplicant qtee_supplicant/vendor/tzstorage"
FORMAT=qtee1

supplicant_pid=

scrub() {
  if [ -n "$supplicant_pid" ]; then
    kill "$supplicant_pid" 2>/dev/null || true
    wait "$supplicant_pid" 2>/dev/null || true
    supplicant_pid=
  fi
  for d in $STORES; do
    rm -rf "${VAR_LIB:?}/$d"
  done
}

# The default paths are only scratch inside the initramfs. Anywhere else they
# may be a real store (Qualcomm mounts its persist partition on /var/lib/tee),
# and new/derive empty them - so refuse before anything, the EXIT trap's scrub
# included, can touch them. Being in the initramfs is not enough on its own:
# anything mounted on /var, /var/lib or a store (persist on /var/lib/tee, from
# meta-qcom's mount-tee-partition) is real storage there too.
require_scratch() {
  if [ "$VAR_LIB" = /var/lib ] && [ ! -e /etc/initrd-release ]; then
    echo "var-hwkey: refusing to use /var/lib outside the initramfs" >&2
    exit 1
  fi
  while read -r _src _mnt _rest; do
    case "$_mnt" in
      "${VAR_LIB%/*}" | "$VAR_LIB" | "$VAR_LIB"/tee | "$VAR_LIB"/tee/* | \
        "$VAR_LIB"/qtee_supplicant | "$VAR_LIB"/qtee_supplicant/*)
        echo "var-hwkey: refusing to use $VAR_LIB: $_mnt is a mount ($_src), not scratch" >&2
        exit 1
        ;;
    esac
  done <"$MOUNTS"
}

fresh_stores() {
  scrub
  for d in $STORES; do
    mkdir -p "$VAR_LIB/$d"
  done
}

start_supplicant() {
  qtee_supplicant >"$SUPPLICANT_LOG" 2>&1 &
  supplicant_pid=$!
  # The TA loads through the supplicant's autoload listener; poll until the
  # token answers rather than guessing how long registration takes. Both
  # streams go: libckteec reports a failed session on stdout, and on a fresh
  # boot the first polls fail while the TA loads - left on stdout, that text
  # would land in front of the passphrase `derive` prints.
  i=0
  until qtee-var-key probe >/dev/null 2>&1; do
    i=$((i + 1))
    if [ "$i" -ge 20 ] || ! kill -0 "$supplicant_pid" 2>/dev/null; then
      # Cache only exhausted readiness attempts. Never infer from a timeout
      # that the LUKS token is stale or that it is safe to replace the key.
      : >"$TA_FAILED"
      echo "var-hwkey: the QTEE PKCS#11 TA did not answer, check TA signing and secure boot" >&2
      return 1
    fi
    sleep 0.5
  done
}

# One text line: "qtee1" then ";<path>:<base64 of gzip of the file>" per
# storage file. The .bak copies QTEE keeps for crash safety are left out: the
# TA opens the primaries, and the header has room for them only.
pack() { # pack <out>
  {
    printf '%s' "$FORMAT"
    # No find in the initramfs: the TA's files sit one directory (named after
    # the TA) below a store, or directly in it. Globs expand sorted.
    for d in $STORES; do
      for f in "$VAR_LIB/$d"/* "$VAR_LIB/$d"/*/* "$VAR_LIB/$d"/*/*/*; do
        [ -f "$f" ] || continue
        case "$f" in *.bak) continue ;; esac
        printf ';%s:%s' "${f#"$VAR_LIB"/}" "$(gzip -9 -n -c "$f" | openssl base64 -A)"
      done
    done
    echo
  } >"$1"
}

unpack() { # unpack <in>
  _line=$(cat "$1")
  case "$_line" in
    "$FORMAT;"*) ;;
    *)
      echo "var-hwkey: not a $FORMAT blob" >&2
      return 1
      ;;
  esac
  # The loop runs in a pipeline subshell: a refusal exits it, and the
  # pipeline's status (the loop's) is unpack's.
  printf '%s\n' "${_line#"$FORMAT";}" | tr ';' '\n' | while IFS= read -r rec; do
    rel=${rec%%:*}
    data=${rec#*:}
    # A blob is public input: only plain file names under the two stores.
    case "$rel" in
      *..* | *[!A-Za-z0-9_+=./-]*)
        echo "var-hwkey: bad path in blob" >&2
        exit 1
        ;;
    esac
    _ok=
    for d in $STORES; do
      case "$rel" in "$d"/?*) _ok=1 ;; esac
    done
    [ -n "$_ok" ] || {
      echo "var-hwkey: path outside the QTEE stores in blob" >&2
      exit 1
    }
    mkdir -p "$VAR_LIB/$(dirname "$rel")"
    printf '%s' "$data" | openssl base64 -d -A | gzip -dc >"$VAR_LIB/$rel" || {
      echo "var-hwkey: blob is not valid" >&2
      exit 1
    }
  done
}

case "${1:-}" in
  probe | new | derive) [ ! -e "$TA_FAILED" ] || exit 1 ;;
esac

case "${1:-}" in
  probe)
    [ -c "$TEE_DEV" ] || exit 1
    for t in qtee_supplicant qtee-var-key gzip openssl; do
      command -v "$t" >/dev/null 2>&1 || exit 1
    done
    [ -f "$TA_DIR/qcm6490/$TA_UUID.mbn" ] || exit 1
    ;;
  name)
    echo qtee
    ;;
  new)
    out=$2
    require_scratch
    trap scrub EXIT
    fresh_stores
    start_supplicant
    qtee-var-key new >/dev/null || {
      echo "var-hwkey: the TA refused to create the key" >&2
      exit 1
    }
    pack "$out"
    ;;
  derive)
    in=$2
    require_scratch
    work=$(mktemp -d -p "${TMPDIR:-/run}")
    trap 'rm -rf "$work"; scrub' EXIT
    fresh_stores
    unpack "$in" || exit 1
    start_supplicant
    qtee-var-key derive >"$work/pass" || {
      echo "var-hwkey: QTEE refused the blob" >&2
      exit 1
    }
    [ "$(wc -c <"$work/pass")" -eq 32 ] || {
      echo "var-hwkey: unexpected passphrase length" >&2
      exit 1
    }
    cat "$work/pass"
    ;;
  *)
    echo "usage: var-hwkey.sh probe|name|new <blob-file>|derive <blob-file>" >&2
    exit 2
    ;;
esac
