CVE_PRODUCT = "treasuredata:fluent_bit fluent:fluent_bit"

# prometheus_textfile logs a warning and an error at every scrape when its
# path glob matches no file. The patch is upstream from Fluent Bit 5.2.0 on.
# Drop it when the recipe moves to 5.2.0 or later.
FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}:"
SRC_URI:append = " file://0005-in_prometheus_textfile-an-empty-glob-is-not-an-error.patch"

# The journald input plugin backs the persistent /var/log/journal rolling
# window, so it has to be present in every build that ships fluentbit, not
# present by luck. Upstream leaves FLB_IN_SYSTEMD unset and lets cmake auto-
# detect libsystemd: the plugin is built when the probe finds it and silently
# dropped when it does not, with no build failure to notice. Pin it.
#
# Key the pin on the same DISTRO_FEATURES check that gates systemd entering
# DEPENDS upstream. The avocado-container distro removes systemd and sets
# INIT_MANAGER none, so forcing On there would fail configure looking for a
# libsystemd that was never a dependency.
EXTRA_OECMAKE += "${@bb.utils.contains('DISTRO_FEATURES', 'systemd', '-DFLB_IN_SYSTEMD=On', '-DFLB_IN_SYSTEMD=Off', d)}"
