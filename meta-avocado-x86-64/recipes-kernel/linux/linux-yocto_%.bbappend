FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

COMPATIBLE_MACHINE:avocado-x86-64 = "avocado-intel-x86-64-v2|avocado-intel-x86-64-v3|avocado-intel-x86-64-v4"
COMPATIBLE_MACHINE:avocado-amd-x86-64 = "avocado-amd-x86-64-v4"

# Use upstream x86_64 defconfig as base, then layer our .cfg fragments on top
KBUILD_DEFCONFIG:avocado-x86-64 = "x86_64_defconfig"
# The in-tree defconfig is in savedefconfig form: it omits every option left at
# its Kconfig default. kernel-yocto merges a defconfig with allnoconfig unless
# told otherwise, which turns all of those off - UNIX among them, so systemd in
# the initrd cannot open its notification socket and freezes before the root
# is mounted. The AMD note below is the same failure.
KCONFIG_MODE:avocado-x86-64 = "alldefconfig"

SRC_URI:append:avocado-x86-64 = " \
    file://avocado-core.cfg \
    file://avocado-extra.cfg \
    file://tpm.cfg \
    file://nvidia-gpu.cfg \
    file://x86-efi.cfg \
    file://intel-platform.cfg \
    file://intel-xe.cfg \
    file://x86-containers.cfg \
    file://pstore.cfg \
"

# avocado-core.cfg, avocado-extra.cfg and tpm.cfg are this layer's own, found
# through the unscoped prepend above. x86-64-platform.cfg lives in
# meta-avocado-amd-x86-64 - expose that dir the same way
# meta-avocado-nxp's AVOCADO_NXP_KERNEL_FILESDIR does for its relocated
# bbappends, since ${LAYERDIR} is not available at this recipe's parse time.
FILESEXTRAPATHS:prepend:avocado-amd-x86-64 := "${AVOCADO_AMD_X86_64_KERNEL_FILESDIR}:"
SRC_URI:append:avocado-amd-x86-64 = " \
    file://avocado-core.cfg \
    file://avocado-extra.cfg \
    file://tpm.cfg \
    file://x86-64-platform.cfg \
    file://pstore.cfg \
"
# AMD uses yocto-kernel-cache's own amd-x86-64 BSP instead of a bare
# x86_64_defconfig. With KBUILD_DEFCONFIG set, kernel-yocto merges every
# fragment over allnoconfig (merge_config.sh -n), so each "default y" the
# defconfig leaves unnamed silently drops - 64BIT, ACPI/EFI, UNIX all did. The
# BSP brings the standard ktype baseline plus a curated AMD fragment, and with
# no defconfig seed the merge runs over alldefconfig.
KMACHINE:avocado-amd-x86-64 = "amd-x86-64"

inherit avocado-kernel-feed
inherit avocado-kernel-builtin-provides
require recipes-kernel/linux/avocado-kernel-modules-packagegroup.inc
