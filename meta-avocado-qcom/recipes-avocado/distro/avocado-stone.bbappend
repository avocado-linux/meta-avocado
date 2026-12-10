do_compile[depends] += "avocado-img-ufs:do_build"

DEPENDS += "jq-native"
AVOCADO_PROVISION_PROFILE = "noop"

SRC_URI:append:stone-ufs = " \
    file://stone-provision-ufs.sh \
"

SRC_URI:append:stone-noop = " \
    file://stone-provision-noop.sh \
"

do_deploy:append:stone-ufs() {
    install -d ${DEPLOYDIR}
    install -m 0755 ${UNPACKDIR}/stone-provision-ufs.sh ${DEPLOYDIR}/stone-provision-ufs.sh
}

do_deploy:append:stone-noop() {
    install -d ${DEPLOYDIR}
    install -m 0755 ${UNPACKDIR}/stone-provision-noop.sh ${DEPLOYDIR}/stone-provision-noop.sh
}

# Manifests with per-slot rootfs hash partitions name a rootfs dm-verity hash
# image (images.rootfs_hash). A project build writes the real tree when
# rootfs.image.verity is on; the distro's own bundle never does, but stone
# validate/bundle still require the file. Same 4096-byte zero placeholder the
# i.MX layer deploys and avocado-img-ufs ships.
do_deploy:append() {
    install -d ${DEPLOYDIR}
    truncate -s 4096 ${DEPLOYDIR}/avocado-image-rootfs-${MACHINE_SHORT_NAME}.verity
}
