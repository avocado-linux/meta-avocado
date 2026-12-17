DESCRIPTION = "Packagegroup for PolarFire SoC extra packages"
LICENSE = "Apache-2.0"

PACKAGE_ARCH = "${MACHINE_ARCH}"
inherit packagegroup
PACKAGES = "${PN}"

# What a PolarFire SoC board extension composes from: every kernel module in
# the feed, plus the userspace tools for the peripherals the SoC and the
# Discovery Kit carry (GPIO, I2C, SPI, CAN, USB, Ethernet, PCIe).
RDEPENDS:${PN} = " \
    kernel-modules \
    libgpiod \
    libgpiod-tools \
    i2c-tools \
    can-utils \
    usbutils \
    pciutils \
    pciutils-ids \
    ethtool \
    mtd-utils \
"
