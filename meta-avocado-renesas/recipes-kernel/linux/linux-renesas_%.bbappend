FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI:append = " file://avocado-core.cfg \
        file://avocado-extra.cfg \
        file://panfrost.cfg \
        file://0001-dts-renesas-enable-mali-gpu.patch \
        file://0002-dts-renesas-add-fixed-gpu-regulator.patch"

inherit avocado-kernel-feed
inherit avocado-kernel-builtin-provides
require recipes-kernel/linux/avocado-kernel-modules-packagegroup.inc

# pstore: avocado-extra.cfg builds ramoops as a module. Put it in the rootfs,
# not only in the BSP extension (kernel-modules: '*'), so systemd-pstore can
# load it before it looks for records (systemd-pstore-avocado.conf in
# meta-avocado-distro). The extension is merged later in boot.
RDEPENDS:packagegroup-avocado-rootfs-modules:append = " kernel-module-ramoops-${KERNEL_VERSION}"
