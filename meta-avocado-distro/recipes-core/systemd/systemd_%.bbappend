FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}:"
SRC_URI:append = " file://zram-generator.conf"
SRC_URI:append = " file://wait-online-any.conf"
SRC_URI:append = " file://systemd-pstore-avocado.conf"
# A discrete TPM on firmware without measured boot (systemd-boot sets
# LoaderTpm2ActivePcrBanks=0 there, e.g. Qualcomm QCS6490 UEFI): without this,
# every TPM2 unseal fails "Firmware reports neither SHA1 nor SHA256 PCR banks",
# so a TPM2-sealed /var keyslot enrols and then never opens.
SRC_URI:append = " file://0001-tpm2-util-guess-PCR-banks-when-the-firmware-reports-none.patch"

# coredump: sysctl.d/50-coredump.conf sets kernel.core_pattern to
# systemd-coredump. It goes in its own package, and only avocado-coredump-conf
# pulls that package in. The root filesystem installs avocado-coredump-conf.
# The initramfs (avocado-pkg-initramfs and avocado-image-initramfs) does not,
# so the initrd keeps the |/bin/false pattern that PID 1 sets at boot. The
# elfutils PACKAGECONFIG makes systemd recommend libelf and libdw.
# avocado-coredump-conf recommends them instead, so the initramfs does not get
# them. ALLOW_EMPTY keeps the package in the feed when coredump is off.
PACKAGE_BEFORE_PN += "${PN}-coredump-sysctl"
FILES:${PN}-coredump-sysctl = "${exec_prefix}/lib/sysctl.d/50-coredump.conf"
ALLOW_EMPTY:${PN}-coredump-sysctl = "1"
RRECOMMENDS:${PN}:remove = "libelf libdw"

do_install:append () {
    install -m 0644 ${UNPACKDIR}/zram-generator.conf ${D}${sysconfdir}/systemd/

    # Stop network-online.target waiting 120s for an unconnected port.
    #
    # The drop-in's ExecStart carries a placeholder rather than a literal
    # /usr/lib/systemd or /lib/systemd path: which one is correct depends on
    # whether usrmerge is in DISTRO_FEATURES, and hardcoding the usrmerge
    # answer here would point ExecStart at nothing and fail the unit silently
    # the day usrmerge is dropped. systemd_unitdir (bitbake.conf) carries that
    # answer; rootlibexecdir does not, it is set only inside the systemd recipe's
    # meson call and expands to nothing here.
    install -d ${D}${sysconfdir}/systemd/system/systemd-networkd-wait-online.service.d
    install -m 0644 ${UNPACKDIR}/wait-online-any.conf \
        ${D}${sysconfdir}/systemd/system/systemd-networkd-wait-online.service.d/
    sed -i "s|@SYSTEMD_UNITDIR@|${systemd_unitdir}|" \
        ${D}${sysconfdir}/systemd/system/systemd-networkd-wait-online.service.d/wait-online-any.conf
    if [ -e ${D}${systemd_system_unitdir}/systemd-networkd-wait-online.service ] && \
       [ ! -x ${D}${systemd_unitdir}/systemd-networkd-wait-online ]; then
        bbfatal "wait-online-any.conf points ExecStart at ${systemd_unitdir}/systemd-networkd-wait-online, which this build does not install"
    fi

    # systemd-pstore: load ramoops first, real root only (systemd-pstore-avocado.conf).
    if ${@bb.utils.contains('PACKAGECONFIG', 'pstore', 'true', 'false', d)}; then
        install -d ${D}${systemd_system_unitdir}/systemd-pstore.service.d
        install -m 0644 ${UNPACKDIR}/systemd-pstore-avocado.conf \
            ${D}${systemd_system_unitdir}/systemd-pstore.service.d/10-avocado.conf
    fi

    # Boot does not wait for the network by default. Packages are enabled at
    # image build with `systemctl --root enable`, which ignores presets and
    # follows Also=, so networkd's "Also=systemd-networkd-wait-online.service"
    # enabled it on every image (the disable in 00-avocado.preset only covers
    # preset runs). Drop that line; a product that needs a link before its
    # services enables wait-online itself.
    if [ -e ${D}${systemd_system_unitdir}/systemd-networkd.service ]; then
        sed -i '/^Also=systemd-networkd-wait-online\.service$/d' \
            ${D}${systemd_system_unitdir}/systemd-networkd.service
        if grep -q '^Also=.*systemd-networkd-wait-online' ${D}${systemd_system_unitdir}/systemd-networkd.service; then
            bbfatal "systemd-networkd.service still names systemd-networkd-wait-online; update the Also= removal"
        fi
    fi

    # Mask upstream systemd-sysext/confext units.
    # Avocado replaces these with avocado-extension.service and
    # avocado-extension-initrd.service (via avocadoctl).
    # The sysext socket has a static symlink in
    # /lib/systemd/system/sockets.target.wants/ that bypasses presets,
    # so masking (-> /dev/null) is required.
    install -d ${D}${sysconfdir}/systemd/system
    ln -sf /dev/null ${D}${sysconfdir}/systemd/system/systemd-sysext.socket
    ln -sf /dev/null ${D}${sysconfdir}/systemd/system/systemd-sysext.service
    ln -sf /dev/null ${D}${sysconfdir}/systemd/system/systemd-sysext-initrd.service
    ln -sf /dev/null ${D}${sysconfdir}/systemd/system/systemd-confext.socket
    ln -sf /dev/null ${D}${sysconfdir}/systemd/system/systemd-confext.service

    # Mask systemd-machine-id-commit.service. The root filesystem is
    # read-only, so PID 1 bind-mounts a transient /etc/machine-id from /run.
    # Once avocadoctl merges the confexts, /etc is an overlay with an
    # ephemeral upper layer, so the unit's ConditionPathIsReadWrite=/etc
    # holds: it writes the ID into that upper layer and drops the bind mount.
    # The next extension refresh discards the upper layer and leaves
    # /etc/machine-id empty until reboot (journalctl finds no journal, and
    # networkd cannot build a DHCPv6 DUID). /etc cannot persist the ID here,
    # so there is nothing for the unit to commit.
    ln -sf /dev/null ${D}${sysconfdir}/systemd/system/systemd-machine-id-commit.service

    # ${PN}-coredump-sysctl gets 50-coredump.conf by its path. Stop the build
    # if a systemd update moves the file, so that the root filesystem does not
    # lose the core_pattern without notice.
    if ${@bb.utils.contains('PACKAGECONFIG', 'coredump', 'true', 'false', d)} && \
       [ ! -f ${D}${exec_prefix}/lib/sysctl.d/50-coredump.conf ]; then
        bbfatal "coredump is on, but ${exec_prefix}/lib/sysctl.d/50-coredump.conf is not installed. Update FILES:${PN}-coredump-sysctl."
    fi
}
