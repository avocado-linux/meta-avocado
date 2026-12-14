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

# meta-qcom has qtee_supplicant recommend mount-tee-partition, which formats the
# persist partition if it is not ext4 and mounts it on /var/lib/tee from a udev
# rule. In the initramfs that would put real storage under the /var key
# backend's scratch store, which it empties on every use. A product that wants
# QTEE's persistent store on persist installs mount-tee-partition on purpose.
RRECOMMENDS:${PN}-qteesupplicant:remove = "mount-tee-partition"
