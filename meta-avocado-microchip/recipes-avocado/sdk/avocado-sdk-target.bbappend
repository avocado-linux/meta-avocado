FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}:"
FILESEXTRAPATHS:prepend := "${@':'.join(['%s/stone' % layer for layer in d.getVar('BBLAYERS').split()])}:"

# Stone bundle artifacts the mpfs-disco-kit provisioning scripts ship to the host.
do_compile[depends] += "u-boot-mchp:do_deploy"
do_compile[depends] += "extlinux-mpfs-disco-kit:do_deploy"

RDEPENDS:${PN}:append = " \
  nativesdk-gptfdisk \
  nativesdk-mtools \
  nativesdk-dosfstools \
  nativesdk-util-linux-lsblk \
  nativesdk-util-linux-blockdev \
"
