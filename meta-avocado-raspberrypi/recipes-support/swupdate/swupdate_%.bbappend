# The distro bbappend writes MACHINE_SHORT_NAME into /etc/hwrevision in the
# main swupdate package, and several Pi machines share a tune (Pi 4, FR202,
# reTerminal and reTerminal DM are all cortexa72). At the tune arch they would
# publish byte-different RPMs under the same file name, so build per machine.
PACKAGE_ARCH = "${MACHINE_ARCH}"
