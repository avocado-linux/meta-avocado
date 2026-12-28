# The qcom weston.ini replaces weston-init's. It used to be installed by a
# weston bbappend, so weston and weston-init both owned
# /etc/xdg/weston/weston.ini with different contents, and installing weston
# (which RRECOMMENDS weston-init) failed dnf's transaction test.
#
# weston-init already lists file://weston.ini; putting this layer's files dir
# first makes that entry resolve to the qcom file. The base do_install then
# applies its DEFAULTBACKEND and PACKAGECONFIG (xwayland, no-idle-timeout,
# use-pixman) edits on top, so don't reinstall the file here.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
