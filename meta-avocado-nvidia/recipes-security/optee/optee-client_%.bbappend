# Keep meta-tegra's tee-supplicant running (out of the initramfs) and re-probe
# ftpm-tee once tee-supplicant holds /dev/teepriv0 so OPTEE_ENABLE_FTPM=1 lands
# in persistent REE-FS storage mode instead of volatile RAM-only mode.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += " \
    file://restart.conf \
    file://ftpm-storage-probe.conf \
    file://avocado-ftpm-storage-probe.sh \
"

do_install:append() {
    if [ -e ${D}${systemd_system_unitdir}/tee-supplicant.service ]; then
        install -d ${D}${systemd_system_unitdir}/tee-supplicant.service.d
        install -m 0644 ${WORKDIR}/restart.conf \
            ${D}${systemd_system_unitdir}/tee-supplicant.service.d/restart.conf
    fi
    if [ -e ${D}${systemd_system_unitdir}/tee-ftpm-modprobe.service ]; then
        install -d ${D}${sbindir}
        install -m 0755 ${WORKDIR}/avocado-ftpm-storage-probe.sh \
            ${D}${sbindir}/avocado-ftpm-storage-probe
        install -d ${D}${systemd_system_unitdir}/tee-ftpm-modprobe.service.d
        install -m 0644 ${WORKDIR}/ftpm-storage-probe.conf \
            ${D}${systemd_system_unitdir}/tee-ftpm-modprobe.service.d/storage-probe.conf
    fi
}

FILES:${PN} += " \
    ${systemd_system_unitdir}/tee-supplicant.service.d/restart.conf \
    ${systemd_system_unitdir}/tee-ftpm-modprobe.service.d/storage-probe.conf \
    ${sbindir}/avocado-ftpm-storage-probe \
"
