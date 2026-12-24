# oe-core's journald.conf sets ForwardToSyslog=yes. The avocado distro has no
# syslog daemon (see conf/distro/avocado.conf), so nothing reads
# /run/systemd/journal/syslog, and journald only logs "Forwarding to syslog
# missed N messages". Use the journald default (no).
do_install:append() {
    sed -i '/^ForwardToSyslog=/d' ${D}${systemd_unitdir}/journald.conf.d/00-${PN}.conf
}
