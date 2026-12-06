# QCS6490/QCM6490 hardware key backend: the QTEE PKCS#11 TA supplies the
# passphrase of a second /var keyslot (files/var-hwkey.sh; contract in
# cryptsetup-var.sh). Every board of the SoC family runs the same QTEE and the
# same Qualcomm-signed TA, so it is scoped to the family, not to a board.
FILESEXTRAPATHS:prepend:qcm6490 := "${THISDIR}/files:"
SRC_URI:append:qcm6490 = " file://var-hwkey.sh"

# In the initramfs, next to cryptsetup-var:
#   qtee-var-key            the PKCS#11 client (libckqteec from minkipc)
#   minkipc-qteesupplicant  qtee_supplicant: loads the TA from minkipc-ta and
#                           writes the TA's storage files
#   minkipc-ta              the signed PKCS#11 TA for this chipset
#   gzip                    packs those files into the LUKS2 token
# minkipc's RPMB listener is split out by the minkipc bbappend and not pulled
# in: without it QTEE has no path to RPMB.
RDEPENDS:${PN}:append:qcm6490 = " qtee-var-key minkipc-qteesupplicant minkipc-ta gzip"

# The backend makes the package's content depend on the SoC family while its
# arch stays the shared armv8-2a tuning, so key it per machine like the other
# machine-shaped avocado packages (the i.MX 8M CAAM backend does the same).
PACKAGE_ARCH:qcm6490 = "${MACHINE_ARCH}"
