SUMMARY = "Avocado OS limits for systemd-coredump"
DESCRIPTION = "A drop-in for systemd-coredump that keeps core files in \
               /var/lib/systemd/coredump, compressed, and limits their size and the \
               space they use on /var. It pulls in the sysctl.d file that gives \
               cores to systemd-coredump and the elfutils libraries for the stack \
               trace. The journal entry of each crash keeps the COREDUMP_* fields \
               and the stack trace."
HOMEPAGE = "https://github.com/avocado-linux/meta-avocado"
SECTION = "base"
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

SRC_URI = "file://coredump.conf"
S = "${UNPACKDIR}"

inherit allarch

# Where systemd-coredump keeps the core: external (a file in
# /var/lib/systemd/coredump) or none (no core is kept). The journal entry has
# the COREDUMP_* fields and the stack trace with both values. journal is not
# accepted: with it, the read limit is JournalSizeMax (767M by default), which
# these variables do not set.
AVOCADO_COREDUMP_STORAGE ?= "external"
# Compress the core file (zstd).
AVOCADO_COREDUMP_COMPRESS ?= "yes"
# systemd-coredump makes the stack trace only from a core of this size or
# less. It reads a core up to the larger of this value and
# AVOCADO_COREDUMP_EXTERNAL_SIZE_MAX and cuts a larger core at that size. It
# writes the uncompressed core to a temporary file on /var and keeps it next
# to the compressed file until it has made the stack trace. One crash can use
# up to that size plus the compressed size on /var for a short time.
AVOCADO_COREDUMP_PROCESS_SIZE_MAX ?= "256M"
# The largest core file to keep, after compression. A larger file is removed,
# and the journal entry stays.
AVOCADO_COREDUMP_EXTERNAL_SIZE_MAX ?= "256M"
# Before and after each crash, systemd-coredump removes old core files while
# they use more than this. It removes the oldest file of the user with the
# most files first. After a crash it does not count or remove the new file,
# so the total can be this plus AVOCADO_COREDUMP_EXTERNAL_SIZE_MAX (512M with
# the defaults) until the next crash removes old files again.
AVOCADO_COREDUMP_MAX_USE ?= "256M"
# It also removes old core files while /var has less than this free. The
# file of the newest crash is not removed at that crash.
AVOCADO_COREDUMP_KEEP_FREE ?= "512M"

# systemd-coredump-sysctl has sysctl.d/50-coredump.conf, which sets
# kernel.core_pattern to systemd-coredump. Only this package pulls it in, and
# only the root filesystem installs this package, so the initramfs keeps the
# |/bin/false pattern that PID 1 sets at boot. systemd-coredump loads libdw and
# libelf at run time to make the stack trace.
RDEPENDS:${PN} = "systemd systemd-coredump-sysctl"
RRECOMMENDS:${PN} = "libdw libelf"

do_install() {
    case "${AVOCADO_COREDUMP_STORAGE}" in
    none | external) ;;
    *) bbfatal "AVOCADO_COREDUMP_STORAGE must be none or external, got '${AVOCADO_COREDUMP_STORAGE}'" ;;
    esac
    case "${AVOCADO_COREDUMP_COMPRESS}" in
    yes | no) ;;
    *) bbfatal "AVOCADO_COREDUMP_COMPRESS must be yes or no, got '${AVOCADO_COREDUMP_COMPRESS}'" ;;
    esac
    for v in "${AVOCADO_COREDUMP_PROCESS_SIZE_MAX}" "${AVOCADO_COREDUMP_EXTERNAL_SIZE_MAX}" \
             "${AVOCADO_COREDUMP_MAX_USE}" "${AVOCADO_COREDUMP_KEEP_FREE}"; do
        if ! echo "$v" | grep -Eq '^[0-9]+[KMGT]?$'; then
            bbfatal "The AVOCADO_COREDUMP_* sizes must be a number of bytes with an optional K, M, G or T suffix, got '$v'"
        fi
    done

    install -D -m 0644 ${UNPACKDIR}/coredump.conf \
        ${D}${systemd_unitdir}/coredump.conf.d/00-avocado.conf
    sed -i -e "s|@STORAGE@|${AVOCADO_COREDUMP_STORAGE}|" \
        -e "s|@COMPRESS@|${AVOCADO_COREDUMP_COMPRESS}|" \
        -e "s|@PROCESS_SIZE_MAX@|${AVOCADO_COREDUMP_PROCESS_SIZE_MAX}|" \
        -e "s|@EXTERNAL_SIZE_MAX@|${AVOCADO_COREDUMP_EXTERNAL_SIZE_MAX}|" \
        -e "s|@MAX_USE@|${AVOCADO_COREDUMP_MAX_USE}|" \
        -e "s|@KEEP_FREE@|${AVOCADO_COREDUMP_KEEP_FREE}|" \
        ${D}${systemd_unitdir}/coredump.conf.d/00-avocado.conf
}

FILES:${PN} = "${systemd_unitdir}/coredump.conf.d/00-avocado.conf"
