FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}:"

SRC_URI += " \
    file://swupdate.cfg \
    file://10-usb-hardening.conf \
"

do_install:append() {
    install -m 0644 ${WORKDIR}/swupdate.cfg ${D}${sysconfdir}/swupdate.cfg
    echo "${MACHINE_SHORT_NAME} ${DISTRO_VERSION}" >> ${D}${sysconfdir}/hwrevision

    install -d ${D}${systemd_system_unitdir}/swupdate-usb@.service.d
    install -m 0644 ${WORKDIR}/10-usb-hardening.conf \
        ${D}${systemd_system_unitdir}/swupdate-usb@.service.d/10-usb-hardening.conf
}

FILES:${PN}-usb += "${systemd_system_unitdir}/swupdate-usb@.service.d/10-usb-hardening.conf"
