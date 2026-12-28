# Only enable the backend in builds authorised to distribute the QTEE TA.
FILESEXTRAPATHS:prepend:qcm6490 := "${THISDIR}/files:"
SRC_URI:append:qcm6490 = "${@bb.utils.contains('AVOCADO_QTEE_VAR_KEY', '1', ' file://var-hwkey.sh', '', d)}"

# The standalone executable has no udev activation or persistent store.
RDEPENDS:${PN}:append:qcm6490 = "${@bb.utils.contains('AVOCADO_QTEE_VAR_KEY', '1', ' qtee-var-key minkipc-qteesupplicant-bin minkipc-ta gzip', '', d)}"

# The backend makes the package's content depend on the SoC family while its
# arch stays the shared armv8-2a tuning, so key it per machine like the other
# machine-shaped avocado packages (the i.MX 8M CAAM backend does the same).
PACKAGE_ARCH:qcm6490 = "${MACHINE_ARCH}"
