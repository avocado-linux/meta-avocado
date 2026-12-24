# oe-core's journald.conf sets ForwardToSyslog=yes. The avocado distro has no
# syslog daemon (see conf/distro/avocado.conf), so nothing reads
# /run/systemd/journal/syslog, and journald only logs "Forwarding to syslog
# missed N messages". Use the journald default (no).
#
# Storage=persistent: journald creates /var/log/journal at the flush and keeps
# the journal on /var. With the default (auto), journald writes to disk only if
# the directory exists. It is set for parity with scarthgap, where nothing
# creates the directory, so the journal on /var does not depend on what else is
# in the image.
do_install:append() {
    sed -i -e '/^ForwardToSyslog=/d' -e '/^\[Journal\]$/a Storage=persistent' \
        ${D}${systemd_unitdir}/journald.conf.d/00-${PN}.conf
    grep -qx 'Storage=persistent' ${D}${systemd_unitdir}/journald.conf.d/00-${PN}.conf ||
        bbfatal "No [Journal] section in journald.conf, Storage=persistent is not set"
}
