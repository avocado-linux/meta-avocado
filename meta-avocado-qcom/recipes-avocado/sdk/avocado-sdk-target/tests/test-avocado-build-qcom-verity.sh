#!/usr/bin/env bash
# Prove avocado-build-qcom points each slot's UKI at its own rootfs dm-verity
# pair when avocado-cli exports AVOCADO_ROOTFS_ROOTHASH, taking the data and
# hash partitions from the manifest by slot index, and refuses a manifest with
# no hash partitions rather than building an entry that boots unverified.
#
# The function body is extracted from the hook and run unmodified.
set -euo pipefail

HOOK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/avocado-build-qcom"
command -v jq >/dev/null || { echo "SKIP: jq not installed"; exit 0; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

failures=0
pass() { printf '  PASS  %s\n' "$1"; }
fail() {
  printf '  FAIL  %s\n' "$1"
  failures=$((failures + 1))
}

fn=$(sed -n '/^    verity_slot_args() {/,/^    }/p' "$HOOK")
[ -n "$fn" ] || { echo "FAIL: verity_slot_args not found in $HOOK"; exit 1; }
eval "$fn"

# Read by the eval'd verity_slot_args.
export AVOCADO_BLS_SLOTS="a b"
AVOCADO_ROOTFS_ROOTHASH=$(printf '%064d' 7)

manifest="$WORK/with-hash.json"
cat >"$manifest" <<'JSON'
{"update": {"os_artifacts": {
  "rootfs": {"image_key": "rootfs", "slot_partitions": ["system_a", "system_b"]},
  "rootfs_hash": {"image_key": "rootfs_hash", "slot_partitions": ["system_hash_a", "system_hash_b"]}
}}}
JSON
a=$(verity_slot_args a)
b=$(verity_slot_args b)
want_a="root=/dev/mapper/root roothash=$AVOCADO_ROOTFS_ROOTHASH systemd.verity_root_data=/dev/disk/by-partlabel/system_a systemd.verity_root_hash=/dev/disk/by-partlabel/system_hash_a"
want_b="root=/dev/mapper/root roothash=$AVOCADO_ROOTFS_ROOTHASH systemd.verity_root_data=/dev/disk/by-partlabel/system_b systemd.verity_root_hash=/dev/disk/by-partlabel/system_hash_b"
if [ "$a" = "$want_a" ]; then pass "slot a gets system_a + system_hash_a"; else fail "slot a: $a"; fi
if [ "$b" = "$want_b" ]; then pass "slot b gets system_b + system_hash_b"; else fail "slot b: $b"; fi

manifest="$WORK/no-hash.json"
echo '{"update": {"os_artifacts": {"rootfs": {"image_key": "rootfs", "slot_partitions": ["system_a", "system_b"]}}}}' >"$manifest"
if out=$(verity_slot_args a 2>&1); then
  fail "a layout without hash partitions was accepted: $out"
else
  pass "a layout without hash partitions is refused"
fi
case "$out" in
  *"no os_artifacts.rootfs_hash"*) pass "the refusal says why" ;;
  *) fail "refusal message: $out" ;;
esac

[ "$failures" -eq 0 ] || { echo "$failures check(s) failed"; exit 1; }
echo "all checks passed"
