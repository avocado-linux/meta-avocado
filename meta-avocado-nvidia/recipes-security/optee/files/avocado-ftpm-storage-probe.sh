#!/bin/sh
# Put NVIDIA's OP-TEE fTPM into persistent REE-FS storage mode after boot.
#
# When OPTEE_ENABLE_FTPM=1, the ms-tpm-20-ref TA starts as an early TA before
# Linux so UEFI can measure into it. It switches to REE-FS storage only in
# TA_OpenSessionEntryPoint when the ftpm-helper PTA sees the normal world ready
# (after the kernel OP-TEE driver runs PTA_CMD_GET_DEVICES_SUPP when
# tee-supplicant opens /dev/teepriv0). Because tpm_ftpm_tee opens a single
# session at probe time, probing right after tee-supplicant exec() frequently
# loses the race and latches the fTPM into RAM-only volatile mode for the whole
# boot (losing sealed keys and persistent handles on reboot).
#
# Rebinding the ftpm-tee platform device after tee-supplicant actually holds
# /dev/teepriv0 closes the early session and opens a fresh one in persistent
# storage mode; the TA saves and restores the UEFI PCR bank across the rebind.
set -eu

DRV=/sys/bus/platform/drivers/ftpm-tee
TPM=/dev/tpm0

log() { echo "[avocado-ftpm-storage-probe] $*"; }

# 1. Wait for tee-supplicant to actually hold /dev/teepriv0 (not merely exec).
i=0
while [ "$i" -lt 200 ]; do
  pid=$(pidof tee-supplicant 2>/dev/null) || pid=""
  if [ -n "$pid" ]; then
    for p in $pid; do
      for fd in "/proc/$p/fd"/*; do
        if [ "$(readlink "$fd" 2>/dev/null)" = /dev/teepriv0 ]; then
          break 3
        fi
      done
    done
  fi
  i=$((i + 1))
  sleep 0.05
done
if [ "$i" -ge 200 ]; then
  log "ERROR: tee-supplicant never opened /dev/teepriv0 (10s)"
  exit 1
fi

# 2. Allow the asynchronous OP-TEE supplicant bus scan to land before rebinding.
sleep 0.5

# 3. Re-probe the bound ftpm-tee platform device.
dev=""
for entry in "$DRV"/*; do
  case "${entry##*/}" in
    bind | unbind | uevent | module) continue ;;
  esac
  [ -L "$entry" ] || continue
  dev="${entry##*/}"
done
if [ -z "$dev" ]; then
  log "ERROR: no device bound to ftpm-tee -- is tpm_ftpm_tee loaded?"
  exit 1
fi

echo "$dev" >"$DRV/unbind"
echo "$dev" >"$DRV/bind"

# 4. Wait for /dev/tpm0 to reappear and report storage status.
i=0
while [ "$i" -lt 100 ] && [ ! -e "$TPM" ]; do
  i=$((i + 1))
  sleep 0.1
done
if [ ! -e "$TPM" ]; then
  log "ERROR: $TPM did not reappear after rebinding $dev"
  exit 1
fi

if [ -d /var/lib/tee ]; then
  log "fTPM in persistent (REE-FS) mode: $(find /var/lib/tee -type f | wc -l) NV objects"
else
  log "WARNING: $TPM is back but /var/lib/tee is absent -- fTPM still volatile"
fi
