FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}:"

SRC_URI += " \
    file://swupdate.cfg \
    file://systemd.cfg \
"

do_install:append() {
    install -m 0644 ${WORKDIR}/swupdate.cfg ${D}${sysconfdir}/swupdate.cfg
    echo "${MACHINE_SHORT_NAME} ${DISTRO_VERSION}" >> ${D}${sysconfdir}/hwrevision
}
