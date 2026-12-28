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

avocado_initramfs_has_init() {
    if [ ! -L ${IMAGE_ROOTFS}/sbin/init ] && [ ! -e ${IMAGE_ROOTFS}/sbin/init ] && \
       [ ! -L ${IMAGE_ROOTFS}/init ] && [ ! -e ${IMAGE_ROOTFS}/init ]; then
        bbfatal "${PN}: rootfs has no /sbin/init and no /init, so this initramfs cannot boot. \
Top level: $(ls -A ${IMAGE_ROOTFS} | tr '\n' ' '). If do_rootfs did not run in this build, \
rm_work or an external cleanup emptied the tree after it ran."
    fi
}

IMAGE_PREPROCESS_COMMAND += "create_dirs;"
IMAGE_PREPROCESS_COMMAND += "avocado_initramfs_has_init;"
ROOTFS_POSTPROCESS_COMMAND += "cleanup_root_files;"
ROOTFS_POSTPROCESS_COMMAND += "avocado_initramfs_has_init;"

# rm_work deletes WORKDIR (including IMAGE_ROOTFS) while keeping do_rootfs
# stamps, so a later rebuild that re-runs do_image without do_rootfs packs an
# empty cpio with a non-executable placeholder init. Keep this small workdir.
RM_WORK_EXCLUDE += "${PN}"
