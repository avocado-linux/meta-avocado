SUMMARY = "Meta-target to build Avocado OS core images and nativesdk toolchain"
LICENSE = "Apache-2.0"

PV = "${DISTRO_VERSION}"
# Compiles nothing: do_compile writes the repo map in python, the multi-kernel
# merge copies files, and every other task is noexec.
INHIBIT_DEFAULT_DEPS = "1"

inherit avocado-repo-map avocado-multikernel
# Ships no package, and its build SPDX task would follow the whole feed.
inherit avocado-nospdx

# Both shipped images reach this build only through avocado-stone, which asks
# for do_image_complete (avocado-stone.bb:40-41). That is enough to produce each
# image and not enough to produce its SBOM: create-spdx-image-3.0 attaches
# do_create_image_spdx and do_create_image_sbom_spdx before do_build, so on a
# distro build both sit one task past everything anything requests. The
# flattened per-image document - the one with an Sbom root listing what shipped,
# rather than a tree of per-recipe documents to reassemble - therefore never
# exists for either.
#
# avocado-image-var is deliberately absent: it inherits deploy rather than
# image, so it carries no SPDX image tasks and has no equivalent gap.
#
# Asking for do_build rather than for the SPDX tasks by name keeps this correct
# when SPDX is off: do_build is an aggregator, so a build without the class
# inherited gains nothing, and one with it gains exactly the two tasks.
AVOCADO_DISTRO_FEED_TASKS = "avocado-core:do_build avocado-stone:do_build \
    avocado-pkg-extra:do_build avocado-pkg-sdk-all:do_build \
    avocado-image-rootfs:do_build avocado-image-initramfs:do_build"
do_compile[depends] += "${AVOCADO_DISTRO_FEED_TASKS}"
# Default RPM ownership must be settled before the merge can adopt old copies.
do_multikernel_merge[depends] += "${AVOCADO_DISTRO_FEED_TASKS}"

AVOCADO_FEED_SBOM_TARGETS ?= "avocado-distro"

python () {
    targets = (d.getVar("AVOCADO_FEED_SBOM_TARGETS") or "").split()
    if not targets:
        return

    # Read the default feed targets without recursing through our merge.
    deps = []
    for target in targets:
        if target == d.getVar("PN"):
            deps.extend(d.getVar("AVOCADO_DISTRO_FEED_TASKS").split())
        else:
            deps.append("%s:do_build" % target)
    bb.build.addtask("do_feed_targets", None, None, d)
    d.setVarFlag("do_feed_targets", "noexec", "1")
    d.setVarFlag("do_feed_targets", "depends", " ".join(deps))
    d.setVarFlag("do_feed_targets", "recrdeptask", "do_package_write_rpm")
    # Direct dependencies restore SPDX documents even when their referrers
    # come from sstate. Scarthgap's SPDX tasks can run target packaging.
    d.setVarFlag("do_compile", "recideptask", "do_feed_targets")
    d.appendVarFlag("do_compile", "recrdeptask", " do_create_spdx do_create_package_spdx")
}

# Skip other tasks
do_configure[noexec] = "1"
do_fetch[noexec] = "1"
do_unpack[noexec] = "1"
do_patch[noexec] = "1"
do_install[noexec] = "1"
do_packagedata[noexec] = "1"
do_package[noexec] = "1"
do_package_qa[noexec] = "1"
do_package_write_rpm[noexec] = "1"
do_populate_sysroot[noexec] = "1"

do_compile[nostamp] = "1"
do_build[nostamp] = "1"

# Generate repo map after all packages are built
python do_compile() {
    bb.build.exec_func('do_create_repo_map', d)
}

# Force the compile task to be part of the build pipeline
addtask compile after do_configure before do_build

# Ensure these recipes are excluded from world builds
EXCLUDE_FROM_WORLD = "1"
