# Shared Avocado settings for PolarFire SoC (mpfs) machines. Required after
# the meta-mchp machine .conf, so these win over meta-mchp's mpfs-common.inc.
#
# Boot chain: the HSS (Hart Software Services, with OpenSBI built in) runs
# from eNVM, which is programmed with the FPGA design - not by Avocado. It
# loads the HSS payload (U-Boot, S-mode, all four U54s) from the GPT partition
# of type 21686148-6449-6E6F-744E-656564454649 on the microSD; U-Boot then
# boots the A/B slot from extlinux.conf.

# linux-mchp 6.18 (meta-mchp's newest; the mpfs machines pin no version).
PREFERRED_VERSION_linux-mchp ?= "6.18%"

# meta-mchp boots a FIT through boot.scr; Avocado boots a flat Image, the DTB
# and the initramfs through extlinux.conf from the slot's boot partition. Drop
# the FIT kernel package from the rootfs and the FIT deploy from the image
# dependency (mpfs-common.inc sets both).
MACHINE_ESSENTIAL_EXTRA_RDEPENDS:remove = "linux-yocto-fitimage"
KERNEL_DEPLOY_DEPEND = "virtual/kernel:do_deploy"

# Avocado provisions through stone (the manifest carries the partition
# layout); meta-mchp's wic pipeline and its dt-overlay image package are not
# used.
WKS_FILE = ""
IMAGE_FSTYPES:remove = "wic wic.gz wic.bmap"
IMAGE_INSTALL:remove = "dt-overlay-mchp"

# The A/B slot state lives in a redundant U-Boot environment on the microSD
# (u-boot-mchp/avocado-env-mmc.cfg). meta-mchp's machine sets 0x2000 for its
# FAT uboot.env; mkenvimage must match CONFIG_ENV_SIZE.
UBOOT_ENV_SIZE = "0x20000"

# The var partition by label, which the manifest names `var`. The initramfs
# carries avocado-var-grow, which extends var to the end of its disk, only for
# a /dev/disk/by-partlabel/ path.
AVOCADO_VAR_PART_DEV = "/dev/disk/by-partlabel/var"
