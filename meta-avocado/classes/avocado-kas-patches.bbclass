# SPDX-License-Identifier: Apache-2.0
#
# Vendored layers carry Avocado's changes as kas patch series
# (kas/patches/<repo>/<series>/, see kas/vendor/oe.yml). This class:
#
# - names oe-core's METADATA_REVISION as <upstream base>+avocado.<tree>, so it
#   is the same on every host (kas's own patch commits embed the build path);
# - stops the parse when a series is not applied, which kas only warns about
#   when the layer checkout is dirty.

METADATA_REVISION:forcevariable := "${@avocado_distro.kas_patches.revision(d.getVar('COREBASE'), d.getVar('METADATA_REVISION'))}"

AVOCADO_KAS_PATCHES_DIR ?= "${@os.path.join(os.path.dirname(d.getVar('AVOCADO_LAYER_DIR')), 'kas', 'patches')}"

addhandler avocado_kas_patches_check
avocado_kas_patches_check[eventmask] = "bb.event.ConfigParsed"
python avocado_kas_patches_check() {
    import avocado_distro.kas_patches as kp

    def toplevel(p):
        out = avocado_distro._git(p, "rev-parse", "--show-toplevel")
        return out.strip() if out else None

    repos = {}
    for layer in (d.getVar("BBLAYERS") or "").split():
        top = toplevel(layer)
        if top:
            repos.setdefault(os.path.basename(top), top)
    bb_top = toplevel(os.path.dirname(bb.__file__))
    if bb_top:
        repos.setdefault(os.path.basename(bb_top), bb_top)

    try:
        problems, warnings = kp.check(d.getVar("AVOCADO_KAS_PATCHES_DIR"), repos)
    except ValueError as e:
        bb.fatal(str(e))
    for w in warnings:
        bb.warn(w)
    if problems:
        bb.fatal("Avocado kas patches are not applied:\n  " + "\n  ".join(problems))
}
