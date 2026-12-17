SUMMARY = "extlinux.conf for the PolarFire SoC Discovery Kit boot partition"
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

COMPATIBLE_MACHINE = "avocado-mpfs-disco-kit"

SRC_URI = "file://extlinux.conf"

inherit deploy

do_compile[noexec] = "1"

do_deploy() {
    # The SDK build hook regenerates extlinux.conf from the machine-named copy
    # with the project's kernel cmdline, so it travels with the boot slot.
    install -D -m 0644 ${UNPACKDIR}/extlinux.conf ${DEPLOYDIR}/extlinux.conf-${MACHINE}
    ln -sf extlinux.conf-${MACHINE} ${DEPLOYDIR}/extlinux.conf
}
addtask deploy after do_compile before do_build
