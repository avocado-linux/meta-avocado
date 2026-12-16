# minkipc ships every listener and test tool in one package. Split two groups
# out so the /var key backend (cryptsetup-var's qtee var-hwkey.sh, in the
# initramfs) installs only what it needs:
#
#   ${PN}-rpmb   the RPMB listener and rpmb_client. qtee_supplicant dlopens each
#                listener by name and carries on without the ones that are
#                missing; without this one QTEE cannot reach RPMB at all. RPMB
#                key provisioning is a one-way door (and Qualcomm says secure
#                boot must only be enabled on an unprovisioned device), so it is
#                something a product installs on purpose, never a side effect.
#   ${PN}-tests  xtest_qtee, gp_test_client and smcinvoke_client.
#
# Both stay installable; nothing pulls them in.
PACKAGE_BEFORE_PN += "${PN}-rpmb ${PN}-tests"
FILES:${PN}-rpmb = "${libdir}/librpmbservice${SOLIBS} ${bindir}/rpmb_client"
FILES:${PN}-tests = "${bindir}/xtest_qtee ${bindir}/gp_test_client ${bindir}/smcinvoke_client"

# Keep the vendor service, sfs_config, 99-qcomtee-udev.rules and the persist
# mount recommendation together. Only the executable belongs in the initrd,
# where var-hwkey.sh must own the sole supplicant and its scratch storage.
PACKAGES =+ "${PN}-qteesupplicant-bin"
FILES:${PN}-qteesupplicant-bin = "${bindir}/qtee_supplicant"
RDEPENDS:${PN}-qteesupplicant-bin = "${PN}"
RDEPENDS:${PN}-qteesupplicant += "${PN}-qteesupplicant-bin"

# The vendor recipe depends on -ta from the library package and copies every
# chipset's binaries, even when only the libraries were requested. Keep them
# out of default QCM6490 feeds. Opted-in builds ship only the tested TA.
PACKAGE_ARCH:qcm6490 = "${MACHINE_ARCH}"
RDEPENDS:${PN}:remove:qcm6490 = "${PN}-ta"
# Include the custom license in do_populate_lic without relicensing the client.
MINKIPC_CLIENT_LICENSE := "${LICENSE}"
LICENSE:append:qcm6490 = "${@bb.utils.contains('AVOCADO_QTEE_VAR_KEY', '1', ' & Qualcomm-No-Login-Binary', '', d)}"
LICENSE:${PN} = "${MINKIPC_CLIENT_LICENSE}"
LICENSE:${PN}-qteesupplicant-bin = "${MINKIPC_CLIENT_LICENSE}"
LICENSE:${PN}-qteesupplicant = "${MINKIPC_CLIENT_LICENSE}"
LICENSE:${PN}-rpmb = "${MINKIPC_CLIENT_LICENSE}"
LICENSE:${PN}-tests = "${MINKIPC_CLIENT_LICENSE}"
LICENSE:${PN}-ta = "Qualcomm-No-Login-Binary"
NO_GENERIC_LICENSE[Qualcomm-No-Login-Binary] = "ta/NO.LOGIN.BINARY.LICENSE.QTI.pdf"
LIC_FILES_CHKSUM += "file://ta/NO.LOGIN.BINARY.LICENSE.QTI.pdf;md5=a6e10719e84e1b5f21791e538bce263c"

do_install:append:qcm6490() {
    dest="${D}${nonarch_base_libdir}/qtee-tas"
    rm -rf "$dest"
    if [ "${AVOCADO_QTEE_VAR_KEY}" = "1" ]; then
        ta="qcm6490/FD02C9DA-306C-48C7-A49C-BBD827AE86EE.mbn"
        # A new TA needs an OTA unlock test with storage from the previous TA.
        echo "35499dd4554f5ae19bf01f7d11d26e674b4bc2f39f9d28d3c5345b09ed6d372b  ${S}/ta/$ta" | sha256sum -c - || bbfatal "QTEE TA changed, verify OTA unlock before updating the digest"
        install -Dm0644 "${S}/ta/$ta" "$dest/$ta"
        install -m0644 "${S}/ta/NO.LOGIN.BINARY.LICENSE.QTI.pdf" "$dest/"
    fi
}
