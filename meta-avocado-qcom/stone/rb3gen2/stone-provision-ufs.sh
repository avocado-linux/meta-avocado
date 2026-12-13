#!/usr/bin/env bash

# Exit immediately if any command fails
set -e
# Exit on undefined variables
set -u
# Propagate errors in pipelines
set -o pipefail

# Environment variables provided by avocado:
# AVOCADO_STONE_MANIFEST  - path to manifest JSON file
# AVOCADO_STONE_BUILD_DIR - build output directory
# AVOCADO_STONE_DATA_DIR  - directory containing manifest-staged input images

# Read component image filenames from the manifest. The bootfiles tarball is
# yocto-static (bootloader, firmware, GPT, programmers, partition XMLs, dtb/efi
# partition vfats, initramfs). The rootfs/var images are built by avocado-cli
# at runtime — extensions applied, users configured — and injected here so the
# device flashes the runtime-correct images, not the yocto-pristine ones.
bootfiles_name=$(jq -r .storage_devices.rootdisk.images.bootfiles "$AVOCADO_STONE_MANIFEST")
rootfs_name=$(jq -r .storage_devices.rootdisk.images.rootfs "$AVOCADO_STONE_MANIFEST")
var_name=$(jq -r .storage_devices.rootdisk.images.var "$AVOCADO_STONE_MANIFEST")
# Declared in object form ({out,size,...}) so `stone validate` does not demand
# a file the build hook has not written yet, so the name is under .out.
efi_name=$(jq -r '(.storage_devices.rootdisk.images.efi // empty) | if type == "object" then (.out // empty) else . end' "$AVOCADO_STONE_MANIFEST")

bootfiles_file="${AVOCADO_STONE_DATA_DIR}/${bootfiles_name}"
rootfs_file="${AVOCADO_STONE_DATA_DIR}/${rootfs_name}"
var_file="${AVOCADO_STONE_DATA_DIR}/${var_name}"

# Stage build dir
build_dir="${AVOCADO_STONE_BUILD_DIR}/ufs"
mkdir -p "$build_dir"

# 1. Extract the static bootfiles bundle
echo "Unpacking bootfiles: $bootfiles_file"
echo "Target directory: $build_dir"
tar -xzf "$bootfiles_file" -C "$build_dir"

# 2. Inject the runtime-built rootfs as system.img (per partition_ufs.xml).
cd "$build_dir/avocado-image-rootfs"
echo "Injecting runtime rootfs as system.img"
cp "$rootfs_file" system.img

# 3. Inject the runtime-built /var. partition_ufs.xml hardcodes the avocado
#    btrfs filename, so we drop it in under that exact name.
echo "Injecting runtime /var as $var_name"
cp "$var_file" "$var_name"

# 3b. rootfs dm-verity hash tree, on layouts that carry per-slot hash
#     partitions (images.rootfs_hash in the manifest; the partition XML names
#     the file for the provisioned slot). avocado-cli writes the tree when
#     rootfs.image.verity is on; with it off the feed's zero placeholder of the
#     same name stands in, and the UKI boots root= directly.
rootfs_hash_name=$(jq -r '.storage_devices.rootdisk.images.rootfs_hash // empty' "$AVOCADO_STONE_MANIFEST")
if [ -n "$rootfs_hash_name" ]; then
  rootfs_hash_file="${AVOCADO_STONE_DATA_DIR}/${rootfs_hash_name}"
  [ -f "$rootfs_hash_file" ] || rootfs_hash_file="${AVOCADO_STONE_DATA_DIR}/images/${rootfs_hash_name}"
  [ -f "$rootfs_hash_file" ] || {
    echo "ERROR: manifest declares images.rootfs_hash as '$rootfs_hash_name' but no such file" >&2
    echo "       under ${AVOCADO_STONE_DATA_DIR}[/images]." >&2
    exit 1
  }
  echo "Injecting rootfs hash tree as $rootfs_hash_name"
  cp "$rootfs_hash_file" "$rootfs_hash_name"
fi

# 4. Inject the ESP that the avocado-build hook rebuilt around the pinned
#    kernel. The UKI is not rebuilt here any more -- it has to happen at build
#    time, because an artifact only becomes OTA-updatable and uploadable if it
#    exists before `stone bundle` and is named in the manifest. Rebuilding at
#    provision time meant the boot path was the one part of the OS that could
#    only change by physically reflashing the board.
#
#    But the bootfiles tarball unpacked in step 1 carries its OWN efi.bin --
#    the one linux-avocado-qcom-uki built from the DEFAULT multiconfig's
#    kernel -- and partition_ufs.xml flashes whatever sits at that path. So
#    "the build already did it" is not enough: without this copy the board
#    silently boots the stock kernel while the rootfs carries the pinned
#    kernel's modules, /lib/modules matches nothing, and every modular driver
#    dies. Verified the hard way -- twice, on the RUBIK Pi, where the
#    casualties were the USB NIC behind the Renesas bridge, wifi and thermal.
#    This file is byte-identical to rubikpi3/stone-provision-ufs.sh: nothing in
#    it is board-specific, every name comes from the stone manifest. The same
#    failure lands here on the QPS615 NIC instead.
#
#    Fail closed. Flashing the tarball's ESP instead is not a degraded mode,
#    it is a board that boots a kernel nobody asked for.
if [ -n "$efi_name" ]; then
  # Three places, in order of how directly they belong to this provision.
  #
  # The third is the runtime input directory, which is where the build hook
  # writes it. That used to be unnecessary: with no `update` block in the
  # manifest, `stone bundle` staged every declared image into the data dir.
  # Once os_artifacts exists, the data dir's images/ holds the UPDATE
  # artifacts only -- the boot entry -- and the ESP image, which no update
  # ships, stops being copied there at all. Deriving the input dir keeps the
  # provisioned ESP the one the build produced rather than silently falling
  # back to the pristine one in the bootfiles tarball, which carries the
  # default multiconfig's kernel.
  input_dir_guess=$(printf '%s' "$AVOCADO_STONE_DATA_DIR" \
    | sed -e 's#/output/runtimes/#/runtimes/#' -e 's#/stone$##')
  efi_file=""
  for candidate in \
    "${AVOCADO_STONE_DATA_DIR}/${efi_name}" \
    "${AVOCADO_STONE_DATA_DIR}/images/${efi_name}" \
    "${input_dir_guess}/${efi_name}"; do
    [ -f "$candidate" ] && {
      efi_file="$candidate"
      break
    }
  done
  if [ -z "$efi_file" ]; then
    echo "ERROR: manifest declares images.efi as '$efi_name' but no such file" >&2
    echo "       under ${AVOCADO_STONE_DATA_DIR}[/images] or ${input_dir_guess}." >&2
    echo "       Did the avocado-build hook run?" >&2
    exit 1
  fi
  echo "Injecting build-time ESP as efi.bin ($(stat -c%s "$efi_file") bytes)"
  cp "$efi_file" efi.bin
fi

# 4b. The XBL hypervisor config flashed as xbl_config.elf. The bootfiles carry
#     xbl_config_gunyah.elf and xbl_config_kvm.elf, and xbl_config.elf is the
#     one the build chose (QCOM_XBL_CONFIG_VARIANT; kvm on qcs6490, where the
#     kernel's device tree carries the kodiak-el2 overlay for Linux at EL2).
#     The rawprogram XMLs flash whatever sits at xbl_config.elf, so by default
#     this flashes the build's choice: a config that disagrees with the image's
#     device tree leaves the board silent after "UEFI End".
#       gunyah: Gunyah owns EL2, no /dev/kvm or guest VMs.
#       kvm:    Linux owns EL2; /dev/kvm and guest VMs work.
#     AVOCADO_HYPERVISOR overrides it per provision, e.g.
#       avocado provision --env AVOCADO_HYPERVISOR=gunyah
#     This is a boot-partition choice written at flash time; it is orthogonal to
#     A/B OS updates (both slots share xbl_config).
hypervisor="${AVOCADO_HYPERVISOR:-}"
case "$hypervisor" in
  "") xbl_variant="" ;;
  gunyah | none) xbl_variant=gunyah ;;
  kvm) xbl_variant=kvm ;;
  *)
    echo "ERROR: AVOCADO_HYPERVISOR must be gunyah, kvm, or none (got '$hypervisor')" >&2
    exit 1
    ;;
esac
if [ -z "$xbl_variant" ]; then
  echo "XBL config: the build's xbl_config.elf (AVOCADO_HYPERVISOR unset)"
elif [ -f "xbl_config_${xbl_variant}.elf" ]; then
  echo "Selecting XBL config: ${xbl_variant} (AVOCADO_HYPERVISOR=${hypervisor})"
  cp "xbl_config_${xbl_variant}.elf" xbl_config.elf
else
  echo "ERROR: AVOCADO_HYPERVISOR=${hypervisor}, but xbl_config_${xbl_variant}.elf is not in the bootfiles" >&2
  exit 1
fi

# 5. Wait for QDL device on USB
echo "Waiting for QDL device..."
for i in {1..30}; do
  if grep -q "05c6:9008" < <(lsusb); then
    echo "QDL device found"
    sleep 1 # let it settle
    break
  fi
  if [ "$i" -eq 30 ]; then
    echo "ERROR: no QDL device (05c6:9008) after 30 seconds, aborting" >&2
    # 05c6:900e is the SoC's dload/ramdump mode, which is where the board
    # lands after a failed boot and where `reboot edl` from Linux puts it.
    # It looks like EDL and is not: qdl always starts with a Sahara
    # handshake and has no flag to skip it (see `qdl` usage), so a 900e
    # board cannot be flashed. Only a physical power cycle into EDL gets
    # back to 9008. Worth saying out loud -- otherwise this reads as a
    # missing cable or a udev problem.
    if grep -q "05c6:900e" < <(lsusb); then
      echo "       Board is in dload/ramdump mode (05c6:900e), not EDL." >&2
      echo "       qdl cannot flash that -- power cycle the board into EDL." >&2
    fi
    exit 1
  fi
  sleep 1
done

# 6. Flash via firehose programmer + rawprogram XMLs
qdl --storage ufs prog_firehose_ddr.elf rawprogram*.xml patch*.xml
