DISTRO = "avocado"
DISTRO_NAME = "Avocado OS"
DISTRO_VENDOR = "Avocado Linux"
DISTRO_VENDOR_URL = "https://avocadolinux.org"
DISTRO_DOCUMENTATION_URL = "https://docs.avocadolinux.org"

# release/channel, and the release names the generation rather than the word
# "dev". DISTRO_CODENAME is what dnf expands $releasever to, so it decides both
# the feed directory a build renders into and the one a client resolves
# against; two generations sharing a value share a package set.
#
# That is not hypothetical. Every local build used to be "dev/local", so a
# scarthgap tree and a wrynose tree rendered into one channel and the snapshot
# was their union - two libdevmapper, two lvm2 and two busybox versions in one
# repo, which dnf refuses to resolve. Naming the year and the Yocto series
# makes the collision impossible rather than unlikely: a tree can only collide
# with another tree of the same generation, which is the case where sharing is
# correct.
#
# Composed only when the caller left it empty, which is the shape kas passes
# through: a released build sets the whole codename in the environment and that
# value wins untouched. `?=` would not be enough, because kas exports the key
# with an empty default rather than leaving it unset, and an empty string is
# still a value that `?=` declines to replace.
#
# The fallbacks are deliberately wrong-looking. A tree that reaches here with
# no parts has lost kas/base.yml, and "0000-unknown" says so in the feed path
# rather than quietly resolving to something plausible.
AVOCADO_RELEASE_YEAR ??= "0000"
AVOCADO_YOCTO_SERIES ??= "unknown"
DISTRO_CHANNEL ??= "local"
DISTRO_CODENAME := "${@d.getVar('DISTRO_CODENAME') or '${AVOCADO_RELEASE_YEAR}-${AVOCADO_YOCTO_SERIES}/${DISTRO_CHANNEL}'}"

# A release build is handed DISTRO_VERSION and BUILD_ID by the pipeline and those
# win untouched. A local build composes them from the layer's history: the
# commit count first, so two builds order the way the commits do, then the
# revision, so they still differ when the counts tie. The revision alone orders
# arbitrarily - rpm ranks "gf0000000" above "g10000000". "<year>.0+" keeps a
# local build below any published "<year>.<build-id>". The identity goes in the
# version rather than the codename because a per-build value in the codename
# would give every build its own feed directory.
#
# Read once at config parse, so every commit changes it, and with it the PV of
# the avocado-* recipes, os-release and the parse cache. Same ":=" over getVar
# as the codename above, for the same reason.
AVOCADO_LAYER_REV := "${@avocado_distro.revision_tag(d.getVar('AVOCADO_LAYER_DIR'))}"
DISTRO_VERSION := "${@d.getVar('DISTRO_VERSION') or '${AVOCADO_RELEASE_YEAR}.0+${AVOCADO_LAYER_REV}'}"
BUILD_ID := "${@d.getVar('BUILD_ID') or '${AVOCADO_LAYER_REV}'}"

# Vendored layers are plain upstream + kas patch series; name their revision
# host-independently and fail the parse when a series is not applied.
INHERIT += "avocado-kas-patches"

SDK_VENDOR = "-avocadosdk"
SDK_VERSION := "${@'${DISTRO_VERSION}'.replace('snapshot-${METADATA_REVISION}','snapshot')}"
SDK_VERSION[vardepvalue] = "${SDK_VERSION}"

MAINTAINER = "Avocado Developers <info@avocadolinux.org>"
HOMEPAGE = "${DISTRO_VENDOR_URL}"
TARGET_VENDOR = "-avocado"

REQUIRED_AVOCADO_BBLAYERS_CONF_VERSION = "${DISTRO}-1"

LOCALCONF_VERSION = "2"

MACHINE_SHORT_NAME = "${@d.getVar('MACHINE').replace('avocado-','')}"

# We don't actually package the yocto SDK, but declare these anyways
SDK_NAME = "${DISTRO}-${TCLIBC}-${SDKMACHINE}-${IMAGE_BASENAME}-${TUNE_PKGARCH}-${MACHINE}"
SDKPATHINSTALL = "/opt/${DISTRO}/${SDK_VERSION}"

# Configure the base sysroot directory for SDK packages.
#   Packaging breaks if this is configured to "/", or ""
#   Even though it would be preferrable considering we control the sysroot of installation
SDKPATH = "/opt/_avocado/${MACHINE_SHORT_NAME}/sdk"
SDKPATHNATIVE = "${SDKPATH}/${SDK_ARCH}"

SDK_VENDOR = "-avocadosdk"
SDKPKGSUFFIX = "avocadosdk"
SDKPKGARCH = "${SDK_ARCH}-${SDKPKGSUFFIX}"
SDKIMGARCH = "${MACHINE_SHORT_NAME}-${SDKPKGSUFFIX}"

PACKAGE_CLASSES ?= "package_rpm"

# SPDX SBOM configuration
# create-spdx is inherited by default via OE-Core INHERIT_DISTRO.
# These variables customize the metadata in generated SPDX documents.
SPDX_ORG = "${DISTRO_VENDOR}"
SPDX_SUPPLIER = "Organization: ${DISTRO_VENDOR}"
SPDX_PRETTY = "1"

SANITY_TESTED_DISTROS ?= " \
            ubuntu-22.04 \n \
            ubuntu-24.04 \n \
            fedora-40 \n \
            "

# Only the secure-boot key-path include is carried over from the scarthgap stack.
# That stack also required no-static-libs, yocto-uninative and security_flags here;
# wrynose dropped all three from this file deliberately and has no equivalent
# elsewhere, so reinstating them as part of a secure-boot port would be smuggling
# an unrelated distro change in behind it.
require conf/distro/include/avocado-security.inc
require conf/distro/include/avocado-cve-products.inc

# DISABLED 2026-05-31: the inline per-RPM upload (hooking do_package_write_rpm)
# is a Pulp task storm at full-distro scale (1 task + 2 RBAC roles per RPM x ~30k)
# -> DB bloat -> RDS CPU saturation -> api timeouts. Replaced by end-of-build feed
# generation (package-index) + Pulp sync (bulk, native dedup, O(1) tasks). The
# bbclass is kept as reference but no longer globally inherited. See
# infra/project_cloud_pulp_per_rpm_task_storm + pipeline-organization.md.
AVOCADO_PULP_UPLOAD ??= "0"
# INHERIT += "avocado-pulp-upload"   # superseded by package-index + Pulp sync
BB_BASEHASH_IGNORE_VARS:append = " AVOCADO_PULP_UPLOAD AVOCADO_PULP_UPLOAD_EXCLUDE PULP_BASE_URL PULP_USERNAME PULP_PASSWORD"

BB_SIGNATURE_HANDLER ?= "OEEquivHash"
BB_HASHSERVE ??= "${@os.getenv('BB_HASHSERVE') or 'auto'}"

# Keep the hash equivalency database alongside the shared SSTATE_DIR so
# every machine build sees the same equivalence records and can hit each
# other's sstate. Without this, each build dir has its own DB and the
# shared sstate cache is mostly wasted.
BB_HASHSERVE_DB_DIR ??= "${SSTATE_DIR}"

VIRTUAL-RUNTIME_avocado-sdk-metadata = "avocado-sdk-${MACHINE_SHORT_NAME}"
VIRTUAL-RUNTIME_dbus ?= "dbus"

ROOTFS_IMAGE_EXTRA_INSTALL ??= ""
INITRAMFS_IMAGE_EXTRA_INSTALL ??= ""
PKG_EXTRA_INSTALL ??= ""
SDK_TOOLCHAIN_EXTRA_INSTALL ??= ""
SDK_PKG_EXTRA_INSTALL ??= ""
