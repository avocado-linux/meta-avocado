require recipes-kernel/linux/cve-exclusion.inc

# The Raspberry Pi kernel trees do not contain AUFS.
CVE_STATUS[CVE-2020-11935] = "not-applicable-config: AUFS is absent from the Raspberry Pi kernel"

# This CVE covers Chrome's V8 engine.
CVE_STATUS[CVE-2023-3079] = "not-applicable-config: Chrome's V8 engine is outside the kernel"

# The list is curated for linux-yocto. An entry fixed in a release newer than
# this kernel's version says nothing about this tree (backports included), so
# drop it and let the kernel CNA's stable-series ranges decide.
python () {
    import re
    kernel = d.getVar('LINUX_VERSION')
    fixed_from = re.compile(r'(?:fixed-version|cpe-stable-backport): Fixed from (?:version )?v?(\d[\w.]*)')
    for cve, status in (d.getVarFlags('CVE_STATUS') or {}).items():
        m = fixed_from.match(status) if isinstance(status, str) else None
        if kernel and m and bb.utils.vercmp_string_op(m.group(1), kernel, '>'):
            d.delVarFlag('CVE_STATUS', cve)
}

FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI:append = " \
  file://avocado-core.cfg \
  file://avocado-extra.cfg \
  file://pstore.cfg \
"

# Debug-info kernel for the kernel CVE filter, on the switch
# avocado-kernel-feed.bbclass applies to linux-yocto only. The bcm27xx
# defconfigs set EXPERT, which selects DEBUG_KERNEL, so this adds debug info
# only.
SRC_URI:append = " ${@'file://avocado-cve-debug.cfg' if d.getVar('AVOCADO_KERNEL_DEBUGINFO') == '1' else ''}"

# The defconfigs install modules as .ko.xz, which OE-core neither splits nor
# strips: their DWARF would ship and their sources would be missing from the
# compiled-source list, so a CVE in a module would read as not compiled.
# Unpack them in PKGD for the split and compress them again after it, with
# the kernel's own xz options. PKGD is a copy of D, so D, and the deploy
# modules tarball made from it, keep .ko.xz.
PACKAGE_PREPROCESS_FUNCS += "avocado_unpack_modules"
avocado_unpack_modules() {
	if [ "${AVOCADO_KERNEL_DEBUGINFO}" = "1" ]; then
		find ${PKGD}${nonarch_base_libdir}/modules -name '*.ko.xz' -exec xz -d {} +
	fi
}

PACKAGESPLITFUNCS:prepend = "avocado_recompress_modules "
avocado_recompress_modules() {
	if [ "${AVOCADO_KERNEL_DEBUGINFO}" = "1" ]; then
		find ${PKGD}${nonarch_base_libdir}/modules -name '*.ko' ! -path '*/.debug/*' \
			-exec xz --check=crc32 --lzma2=dict=1MiB {} +
	fi
}

SRC_URI:append:reterminal = " file://reterminal.cfg"
SRC_URI:append:reterminal-dm = " file://reterminal.cfg"

inherit avocado-kernel-feed
inherit avocado-kernel-builtin-provides
require recipes-kernel/linux/avocado-kernel-modules-packagegroup.inc

# encrypted-var in the initramfs. linux-raspberrypi already builds dm-crypt and
# its crypto as modules on both feed kernels, so the kernel config is left
# alone: forcing them =y (avocado-security-kernel.inc) made libaes built in
# while the feed's kernel-module-libaes kept shipping, and hci_uart's module
# chain then failed with "exports duplicate symbol" - Bluetooth never came up.
# cryptsetup-var.sh modprobes dm-crypt; cryptsetup opens keyslots through the
# kernel's userspace crypto API (af-alg). Versioned so dnf takes this
# kernel's modules in the multi-kernel feed.
RDEPENDS:packagegroup-avocado-initramfs-modules:append = " \
    kernel-module-dm-mod-${KERNEL_VERSION} \
    kernel-module-dm-crypt-${KERNEL_VERSION} \
    kernel-module-af-alg-${KERNEL_VERSION} \
    kernel-module-algif-skcipher-${KERNEL_VERSION} \
    kernel-module-algif-hash-${KERNEL_VERSION} \
    kernel-module-aes-ce-blk-${KERNEL_VERSION} \
    kernel-module-aes-ce-cipher-${KERNEL_VERSION} \
"

# The boot partition takes its device trees from the same kernel as its Image
# (avocado-build-rpi stages both from the rootfs /boot), so the image package
# brings its own trees: a project pinned to a non-default kernel otherwise
# boots that kernel on the default kernel's trees.
RDEPENDS:${KERNEL_PACKAGE_NAME}-image:append = " ${KERNEL_PACKAGE_NAME}-devicetree"

