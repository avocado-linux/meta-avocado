FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}:"
FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}/env:"

# meta-mchp's bbappend adds file://${MACHINE}.cfg; ${PN}/avocado-mpfs-disco-kit.cfg
# answers that name (MACHINE is avocado-mpfs-disco-kit) with the board settings
# of meta-mchp's mpfs-disco-kit.cfg and none of its FAT environment.
SRC_URI:append:mpfs-disco-kit = " \
  file://avocado.cfg \
  file://avocado-env-mmc.cfg \
  file://env-compiled-in.cfg \
  file://avocado-mpfs-disco-kit.env \
  file://0001-mpfs-discokit-permit-list-for-the-saved-environment.patch \
"

# A/B boot (BOOTVARS = "ubootenv"): a redundant environment on the microSD
# holding the slot state, which avocadoctl flips with fw_setenv.
# env/${MACHINE}.txt seeds it (mkenvimage, via meta-avocado-distro's
# u-boot-env.inc) and stone writes that image at provision time. The boot flow
# that reads it is compiled into U-Boot from avocado-mpfs-disco-kit.env.
# u-boot-env.inc's ENV_FILEPATH also points meta-mchp's own envs/${MACHINE}.txt
# step (u-boot-envs-mchp.inc) at a path that does not exist, so only this
# uboot.env is built.
MKENVIMAGE_EXTRA_ARGS:bootvars-ubootenv = "-r"
require recipes-bsp/u-boot/u-boot-env.inc

# env-compiled-in.cfg: CONFIG_ENV_SOURCE_FILE="avocado" resolves to
# board/$(SYS_VENDOR)/$(SYS_BOARD)/avocado.env = board/microchip/mpfs_discokit
# here. A missing file builds an EMPTY default environment without an error,
# so fail loudly if Microchip moves the board directory.
do_configure:prepend:mpfs-disco-kit() {
    if [ ! -d ${S}/board/microchip/mpfs_discokit ]; then
        bbfatal "board/microchip/mpfs_discokit is absent from ${S}: the compiled-in Avocado environment (env-compiled-in.cfg) has nowhere to go"
    fi
    # U-Boot's env2string keeps '#' and blank lines and glues them onto the
    # neighbouring variable: drop them.
    sed -e '/^#/d' -e '/^[[:space:]]*$/d' ${UNPACKDIR}/avocado-mpfs-disco-kit.env \
        >${S}/board/microchip/mpfs_discokit/avocado.env
    # U-Boot's hush treats a single quote as a quote even inside double
    # quotes: one in a message swallows the rest of the command.
    if grep -n "'" ${S}/board/microchip/mpfs_discokit/avocado.env; then
        bbfatal "avocado-mpfs-disco-kit.env: a single quote in a command line breaks U-Boot's hush parser"
    fi
}
