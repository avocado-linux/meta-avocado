OS_RELEASE_FIELDS:append = " VENDOR_NAME VENDOR_URL DOCUMENTATION_URL BUILD_ID VERSION_CODENAME"

VENDOR_NAME = "${DISTRO_VENDOR}"
VENDOR_URL = "${DISTRO_VENDOR_URL}"
DOCUMENTATION_URL = "${DISTRO_DOCUMENTATION_URL}"
VERSION_CODENAME = "${DISTRO_CODENAME}"

# AVOCADO_TARGET: the avocado-cli target this image is for, as in
# avocado.yaml (`target`) and the feed path target/<target>. The avocado distro
# sets it; it stays empty in the SDK container distro, and the recipe writes
# no field for an empty value. The os-release(5) rule for fields an OS adds is
# the OS as a prefix, as AVOCADO_OS_BUILD_ID already has.
AVOCADO_TARGET ??= ""
OS_RELEASE_FIELDS:append = " AVOCADO_TARGET"
OS_RELEASE_UNQUOTED_FIELDS:append = " AVOCADO_TARGET"

# With the target in it, the file differs per machine, so the package must
# too. Each target has its own feed repo, which then serves its own copy.
# An assignment does not stick: os-release inherits allarch, whose
# RecipePreFinalise handler sets PACKAGE_ARCH back to "all" after the
# bbappends are parsed. A handler for the same event, registered here, runs
# after it (as in linux-firmware-rpidistro_%.bbappend). Without a target (the
# SDK container distro) the package stays "all".
python avocado_os_release_machine_arch () {
    if d.getVar("AVOCADO_TARGET"):
        d.setVar("PACKAGE_ARCH", d.getVar("MACHINE_ARCH"))
}
addhandler avocado_os_release_machine_arch
avocado_os_release_machine_arch[eventmask] = "bb.event.RecipePreFinalise"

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
