OS_RELEASE_FIELDS:append = " VENDOR_NAME VENDOR_URL DOCUMENTATION_URL BUILD_ID VERSION_CODENAME"

VENDOR_NAME = "${DISTRO_VENDOR}"
VENDOR_URL = "${DISTRO_VENDOR_URL}"
DOCUMENTATION_URL = "${DISTRO_DOCUMENTATION_URL}"
VERSION_CODENAME = "${DISTRO_CODENAME}"

# AVOCADO_TARGET: the avocado-cli target this image is for, as in
# avocado.yaml (`target`) and the feed path target/<name>. The avocado distro
# sets it; it stays empty in the SDK container distro, and the recipe writes
# no field for an empty value. The os-release(5) rule for fields an OS adds is
# a prefix with the OS name, as AVOCADO_OS_BUILD_ID already has.
AVOCADO_TARGET ??= ""
OS_RELEASE_FIELDS:append = " AVOCADO_TARGET"
OS_RELEASE_UNQUOTED_FIELDS:append = " AVOCADO_TARGET"

# With the target in it, the file differs per machine, so the package must
# too. Each target has its own feed repo, which then serves its own copy.
PACKAGE_ARCH = "${@'${MACHINE_ARCH}' if d.getVar('AVOCADO_TARGET') else 'all'}"

inherit deploy

do_deploy() {
    install -d ${DEPLOYDIR}
    # Upstream do_compile writes to ${B}/os-release. Wrynose stopped
    # auto-creating ${WORKDIR}/${PN}-${PV} for recipes with no SRC_URI
    # (do_fetch/do_unpack are noexec for os-release), so the old
    # ${WORKDIR}/${PN}-${PV}/os-release path is gone.
    install -m 0644 ${B}/os-release ${DEPLOYDIR}/os-release
}

addtask deploy after do_compile before do_package
