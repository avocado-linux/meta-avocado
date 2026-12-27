DESCRIPTION = "Avocado Linux users"
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

inherit allarch

# Configuration variable to allow root login with empty password
# Set AVOCADO_DEV_ROOT_LOGIN = "1" in local.conf to enable
AVOCADO_DEV_ROOT_LOGIN ??= "0"

SRC_URI = " \
  file://passwd \
  file://shadow \
  file://group \
  file://gshadow \
"

# Only file:// fetches: wrynose no longer auto-creates ${S}, so set
# it explicitly to UNPACKDIR (where bitbake places file:// files).
S = "${UNPACKDIR}"

# The shipped files REPLACE /etc/passwd and /etc/group wholesale, so any system
# user a package creates through the useradd class is silently discarded. That
# is why sshd is listed here: oe-core's openssh declares
# USERADD_PARAM:${PN}-sshd = "--system --no-create-home --home-dir /var/run/sshd
# --shell /bin/false --user-group sshd", and without the account OpenSSH refuses
# to start at all - it exits before writing a banner or a log line, so the only
# symptom is every ssh connection dying at kex_exchange_identification with
# nothing in the journal to explain it. The entry below mirrors that
# USERADD_PARAM's home directory and shell; keep them in step. The tss account
# is the same case: it mirrors meta-tpm's tpm2-tss USERADD_PARAM ("--system -M
# -d /var/lib/tpm -s /bin/false -g tss tss"), and the TPM device udev rules name
# that user and group.
#
# The debug group is the same case for a group alone: the Tegra BSP's tegra-configs-udev
# declares GROUPADD_PARAM = "--system debug" and ships /etc/udev/rules.d/99-tegra-devices.rules,
# whose GROUP="debug" lines name it. The group file shipped here had no such group, so udevd
# could not resolve it when it parsed the rules: every boot, and every udev reload that a
# deploy does, logged "Failed to resolve group 'debug'" and left the GPU debug nodes
# root:root, although /etc/group held the group later. The gid is 985, the one the group
# took on the robot where this was seen, so nodes and files keep their owner. A group
# listed here is left alone by sysusers.
#
# The adm and wheel groups are listed for the post-merge "systemd-tmpfiles --create": the
# journal ACLs it applies name both, and systemd's basic.conf only creates them at boot, after
# a merge has run. Without them the merge logged "Failed to parse ACL" for each. An extension
# that ships a sysusers.d file also runs systemd-sysusers, which makes them, but the order of
# the merge hooks was not fixed until avocadoctl ran sysusers hooks before tmpfiles hooks,
# and a merge with no such extension never runs sysusers at all, so the entries stay here.
# The ids (adm 989, wheel 988) are the ones basic.conf allocated on the robot where this was
# seen. From now on they are fixed. A device that allocated other ids earlier keeps those in
# the ACLs stored on /var.
#
# rpc is not listed. rpcbind is in no base packagegroup; an extension that carries it also
# ships its own sysusers.d file for rpc, and the sysusers-before-tmpfiles ordering above is
# what that case needs.
#
# The systemd-coredump account is the same case as sshd. systemd declares
# USERADD_PARAM "--system -d / -M --shell /sbin/nologin systemd-coredump" when its
# coredump PACKAGECONFIG is on (the coredump distro feature). systemd-coredump changes
# to this user before it reads a core file to make the stack trace. Without the account
# it logs "Cannot resolve systemd-coredump user" and reads the core as root. The ids are
# 987, which no other entry here uses.
#
# devtool-debt: sshd, tss, debug, adm, wheel and systemd-coredump are hand-copied here rather than the clobber being fixed.
# Ceiling: exactly the packages whose users someone has noticed and transcribed.
# Upgrade trigger: a third package needs a useradd-created system account, or
# any account here drifts from the USERADD_PARAM it mirrors. The second one, tss,
# has already arrived, so the follow-up is due. The real fix is to
# stop shipping a whole /etc/passwd - pin only the uid/gid this distro cares
# about via sysusers.d or USERADDEXTENSION and let useradd own the rest - which
# is a change to how every Avocado image gets its users and wants its own
# verification, not a line in this file.
do_install() {
    install -d ${D}${sysconfdir}
    install -m 0644 ${UNPACKDIR}/passwd ${D}${sysconfdir}/passwd
    install -m 0644 ${UNPACKDIR}/group ${D}${sysconfdir}/group
    install -m 0644 ${UNPACKDIR}/gshadow ${D}${sysconfdir}/gshadow

    # Handle shadow file with optional root login configuration
    if [ "${AVOCADO_DEV_ROOT_LOGIN}" = "1" ]; then
        # Enable root login with empty password by setting empty password field
        sed 's/^root:\*:/root::/' ${UNPACKDIR}/shadow > ${D}${sysconfdir}/shadow
        bbwarn "Root login with empty password is enabled. This is insecure and should only be used for development!"
    else
        # Use default shadow file (root login disabled)
        install -m 0644 ${UNPACKDIR}/shadow ${D}${sysconfdir}/shadow
    fi
}
do_install[vardeps] += "AVOCADO_DEV_ROOT_LOGIN"
