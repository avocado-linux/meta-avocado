SUMMARY = "Remove the persistent journal directories of old boots"
DESCRIPTION = "Avocado OS gives the device a new machine-id on every boot, so \
               journald starts a new directory in /var/log/journal on every boot and applies \
               its size limits to that directory only. A oneshot service removes the \
               directories of old boots at boot: it keeps the newest boots and a total size \
               limit, and never removes the directory of the current boot."
HOMEPAGE = "https://github.com/avocado-linux/meta-avocado"
SECTION = "base"
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

SRC_URI = "\
    file://avocado-journal-cleanup \
    file://avocado-journal-cleanup.service \
    file://journal-cleanup.conf \
"
S = "${UNPACKDIR}"

inherit allarch systemd

# The number of boot directories to keep in /var/log/journal, the current boot
# included. 0 disables this limit. At about 6 MiB per boot, 20 boots stay below
# MAX_USE_MIB, so on a busy device the size limit removes boots first.
AVOCADO_JOURNAL_KEEP_BOOTS ?= "20"
# Remove the oldest boot directories until the boot directories in
# /var/log/journal use this many MiB or less. The current boot is never
# removed. 0 disables this limit.
AVOCADO_JOURNAL_MAX_USE_MIB ?= "256"

SYSTEMD_SERVICE:${PN} = "avocado-journal-cleanup.service"

do_install() {
    for v in "${AVOCADO_JOURNAL_KEEP_BOOTS}" "${AVOCADO_JOURNAL_MAX_USE_MIB}"; do
        case "$v" in
        '' | *[!0-9]* | ????????*)
            bbfatal "AVOCADO_JOURNAL_KEEP_BOOTS and AVOCADO_JOURNAL_MAX_USE_MIB must be whole numbers from 0 to 9999999, got '$v'"
            ;;
        esac
    done

    install -D -m 0755 ${S}/avocado-journal-cleanup ${D}${sbindir}/avocado-journal-cleanup

    install -D -m 0644 ${S}/avocado-journal-cleanup.service \
        ${D}${systemd_system_unitdir}/avocado-journal-cleanup.service
    sed -i -e "s|@SBINDIR@|${sbindir}|" \
        ${D}${systemd_system_unitdir}/avocado-journal-cleanup.service

    install -D -m 0644 ${S}/journal-cleanup.conf \
        ${D}${nonarch_libdir}/avocado/journal-cleanup.conf
    sed -i -e "s|@KEEP_BOOTS@|${AVOCADO_JOURNAL_KEEP_BOOTS}|" \
        -e "s|@MAX_USE_MIB@|${AVOCADO_JOURNAL_MAX_USE_MIB}|" \
        ${D}${nonarch_libdir}/avocado/journal-cleanup.conf
}

FILES:${PN} += "${nonarch_libdir}/avocado/journal-cleanup.conf"
