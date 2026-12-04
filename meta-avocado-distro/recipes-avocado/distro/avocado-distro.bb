SUMMARY = "Meta-target to build Avocado OS core images and nativesdk toolchain"
LICENSE = "Apache-2.0"

PV = "${DISTRO_VERSION}"
# Compiles nothing: do_compile writes the repo map in python, the multi-kernel
# merge copies files, and every other task is noexec. Without the default cross
# toolchain and libc, a task that waits for one of its tasks gets no toolchain
# staged into its sysroot through it.
INHIBIT_DEFAULT_DEPS = "1"

inherit avocado-repo-map avocado-multikernel avocado-addon-feeds

# The default build's feed targets.
AVOCADO_DISTRO_FEED_TASKS = "avocado-core:do_build avocado-stone:do_build \
    avocado-pkg-extra:do_build avocado-pkg-sdk-all:do_build"

# Ensure compile task runs after dependencies
do_compile[depends] += "${AVOCADO_DISTRO_FEED_TASKS}"
# The multi-kernel merge reads which RPMs the default build installed, so the
# default packaging must be done before it starts: a file installed while it
# runs would look unclaimed and be adopted.
do_multikernel_merge[depends] += "${AVOCADO_DISTRO_FEED_TASKS}"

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
