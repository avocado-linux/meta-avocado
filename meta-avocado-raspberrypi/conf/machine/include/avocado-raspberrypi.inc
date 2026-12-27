PREFERRED_VERSION_linux-raspberrypi ?= "6.12.%"

UBOOT_ENV_SIZE = "0x20000"

IMAGE_BOOT_FILES:append = " avocado-image-initramfs-${MACHINE}.cpio.zst;avocado-initramfs.cpio.zst"

RPI_USE_U_BOOT = "1"
ENABLE_DWC2_HOST = "1"

CMDLINE_ROOT_PARTITION = "/dev/mmcblk0p2"
CMDLINE_ROOT_FSTYPE = "rootfstype=erofs"
CMDLINE:append = " audit=0"

# What this machine can deliver on the security side; the declaration is what
# pulls a capability's tooling into the feed (docs/security-capabilities.md).
# encrypted-var: linux-raspberrypi builds dm-crypt as a module and the
# initramfs carries it (linux-raspberrypi_%.bbappend), and cryptsetup-var opens the MBR var
# partition by its raw node, AVOCADO_VAR_PART_DEV below
# (avocado-var-device.bbclass). There is no TPM or key-wrapping engine, so a
# runtime with var.hardware auto unlocks with the Argon2id key var-key.sh
# derives from the board serial: encryption at rest, not bound to hardware.
AVOCADO_SECURITY_CAPABILITIES = "encrypted-var"

# The plaintext var partition; /var mounts /dev/disk/by-avocado/var, which
# resolves here. A raw node rather than /dev/disk/by-partlabel/var: MBR carries
# no GPT PARTLABEL.
AVOCADO_VAR_PART_DEV = "/dev/mmcblk0p3"

# pstore: the Raspberry Pi kernel's ramoops overlay reserves 64 KiB at
# 0x0b000000 for the ramoops backend (four 16 KiB panic records). rpi-config
# loads it from config.txt. bcm2711 and bcm2712 boards take the -pi4 variant
# (two-cell addresses); the Zero 2 W takes the base one. The firmware applies
# it to the device tree that U-Boot passes on unchanged, and U-Boot loads
# nothing at that address.
AVOCADO_RPI_RAMOOPS_OVERLAY ?= "ramoops-pi4"
AVOCADO_RPI_RAMOOPS_OVERLAY:raspberrypi0-2w-64 = "ramoops"
RPI_KERNEL_DEVICETREE_OVERLAYS:append = " overlays/${AVOCADO_RPI_RAMOOPS_OVERLAY}.dtbo"

DEPENDS:append:pn-mesa = " libxshmfence"
