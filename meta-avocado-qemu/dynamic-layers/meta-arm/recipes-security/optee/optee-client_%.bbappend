# meta-arm's optee-client installs only the uninstantiated template unit
# tee-supplicant@.service (with no DefaultInstance=, udev trigger, or Restart=),
# so on avocado-qemuarm64 (MACHINE_FEATURES += "optee-ftpm") nothing starts
# tee-supplicant and /dev/tpm0 never appears.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += " \
    file://tee-supplicant.rules \
    file://restart.conf \
"

do_install:append() {
    if [ -e ${D}${systemd_system_unitdir}/tee-supplicant@.service ]; then
        install -d ${D}${nonarch_base_libdir}/udev/rules.d
        install -m 0644 ${WORKDIR}/tee-supplicant.rules \
            ${D}${nonarch_base_libdir}/udev/rules.d/72-tee-supplicant.rules

        install -d ${D}${systemd_system_unitdir}/tee-supplicant@.service.d
        install -m 0644 ${WORKDIR}/restart.conf \
            ${D}${systemd_system_unitdir}/tee-supplicant@.service.d/restart.conf

        install -d ${D}${systemd_system_unitdir}/basic.target.wants
        ln -sf ../tee-supplicant@.service \
            ${D}${systemd_system_unitdir}/basic.target.wants/tee-supplicant@teepriv0.service
    fi
}

FILES:${PN} += " \
    ${nonarch_base_libdir}/udev/rules.d/72-tee-supplicant.rules \
    ${systemd_system_unitdir}/tee-supplicant@.service.d/restart.conf \
    ${systemd_system_unitdir}/basic.target.wants/tee-supplicant@teepriv0.service \
"
