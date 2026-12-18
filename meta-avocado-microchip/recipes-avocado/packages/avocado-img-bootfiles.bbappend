# The package copies DEPLOY_DIR_IMAGE, but only avocado-stone and the kernel
# are task dependencies of its own: depend on everything the mpfs-disco-kit
# stone bundle ships, as avocado-stone.bbappend does, so a rebuilt U-Boot
# (HSS payload) reaches the package.
do_compile[depends] += "u-boot-mchp:do_deploy"
do_compile[depends] += "extlinux-mpfs-disco-kit:do_deploy"
