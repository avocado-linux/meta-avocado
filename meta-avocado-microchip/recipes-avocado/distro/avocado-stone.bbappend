# Stone bundle deps: the HSS payload (payload.bin, which u-boot-mchp's deploy
# builds with hss-payload-generator), the seed U-Boot environment (uboot.env),
# the kernel Image + DTB, and the boot-partition extlinux.conf must all be in
# DEPLOY_DIR_IMAGE before stone runs. meta-mchp's wic pipeline would have
# wired these; Avocado provisions through stone, so name the producers.
do_compile[depends] += "u-boot-mchp:do_deploy"
do_compile[depends] += "virtual/kernel:do_deploy"
do_compile[depends] += "extlinux-mpfs-disco-kit:do_deploy"

DEPENDS += " jq-native"

# GPT-image-build helper the sd profile script runs. The base avocado-stone.bb
# stages the stone-sd script and avocado-safe-disk.sh itself.
SRC_URI += " \
    file://build-disk-image.sh \
"

do_deploy:append() {
  install -d ${DEPLOYDIR}
  install -m 0755 ${UNPACKDIR}/build-disk-image.sh ${DEPLOYDIR}/build-disk-image.sh
}
