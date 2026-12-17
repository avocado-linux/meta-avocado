FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# linux-mchp is a kernel-yocto recipe (KCONFIG_MODE = "--alldefconfig" over
# mpfs_defconfig), so .cfg fragments in SRC_URI merge on their own.
SRC_URI:append:mpfs = " \
    file://avocado-core.cfg \
    file://avocado-extra.cfg \
"

inherit avocado-kernel-feed
inherit avocado-kernel-builtin-provides
require recipes-kernel/linux/avocado-kernel-modules-packagegroup.inc
