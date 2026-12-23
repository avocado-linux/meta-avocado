DESCRIPTION = "Avocado initramfs image"
LICENSE = "Apache-2.0"

PV = "${DISTRO_VERSION}"

inherit image
IMGCLASSES += " image-os"
inherit_defer ${IMGCLASSES}

PACKAGE_ARCH = "${MACHINE_ARCH}"
IMAGE_LINK_NAME = ""
IMAGE_NAME_SUFFIX ?= ""
IMAGE_MACHINE_SUFFIX = "-${MACHINE_SHORT_NAME}"
export IMAGE_BASENAME = "${MLPREFIX}avocado-image-initramfs"
IMAGE_NAME = "${IMAGE_BASENAME}${IMAGE_MACHINE_SUFFIX}"
EXTRA_INITRAMFS_FEATURES ??= ""
IMAGE_FEATURES = "${EXTRA_INITRAMFS_FEATURES}"
IMAGE_LINGUAS = ""
IMAGE_ROOTFS_EXTRA_SPACE = "0"
INITRAMFS_MAXSIZE = ""

IMAGE_INSTALL = "packagegroup-avocado-initramfs ${INITRAMFS_IMAGE_EXTRA_INSTALL}"
IMAGE_INSTALL:remove = "kernel-image kernel-devicetree"

IMAGE_FSTYPES = "${INITRAMFS_FSTYPES}"
IMAGE_FSTYPES ??= "cpio.zst"
ZSTD_COMPRESSION_LEVEL ?= "3"

# Strip all binaries
INHIBIT_PACKAGE_STRIP = "0"
INHIBIT_PACKAGE_DEBUG_SPLIT = "1"
INSANE_SKIP = "ldflags"

# Only build the initramfs
python __anonymous() {
    d.setVar('INITRAMFS_IMAGE', d.getVar('PN'))
    d.setVar('INITRAMFS_IMAGE_BUNDLE', '0')
}

cleanup_root_files () {
    rm -rf ${IMAGE_ROOTFS}/media
    rm -rf ${IMAGE_ROOTFS}/mnt
    rm -rf ${IMAGE_ROOTFS}/srv
    rm -rf ${IMAGE_ROOTFS}/boot/*
}

create_dirs() {
    mkdir -p ${IMAGE_ROOTFS}/sysroot
    mkdir -p ${IMAGE_ROOTFS}/opt
}

IMAGE_PREPROCESS_COMMAND += "create_dirs;"
ROOTFS_POSTPROCESS_COMMAND += "cleanup_root_files;"

# The coredump distro feature gives the systemd package the sysctl.d file that
# points kernel.core_pattern at systemd-coredump. In the initrd that would keep
# cores in RAM, with no /var and no avocado-coredump-conf limits, and the
# elfutils libraries that systemd recommends for the stack trace would grow the
# initramfs. This image drops both, so the initrd keeps the core_pattern that PID 1
# sets at boot (|/bin/false). The root filesystem applies its own sysctl.d after
# switch-root. A package added to the initramfs that needs libdw or libelf
# fails do_rootfs; remove them from BAD_RECOMMENDATIONS for that build.
BAD_RECOMMENDATIONS:append = " libdw libelf"

remove_coredump_sysctl () {
    rm -f ${IMAGE_ROOTFS}${exec_prefix}/lib/sysctl.d/50-coredump.conf
}
ROOTFS_POSTPROCESS_COMMAND += "remove_coredump_sysctl;"
