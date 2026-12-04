# SPDX-License-Identifier: Apache-2.0
"""A machine whose stone manifest uses efibootmgr slot actions ships efibootmgr.

avocadoctl runs the manifest's activate and commit actions from the rootfs,
and a commit or rollback in the initrd from the initramfs. qemux86-64 moved to
systemd-boot with efibootmgr actions but installed the tool in neither, so
every A/B OS update failed with "Failed to run efibootmgr -v".

Activate only sets BootNext, a one-shot. Without a commit action that moves
the new slot to the head of BootOrder, the next reboot returns to the old slot.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = "efibootmgr"
INSTALL_VARS = ("ROOTFS_IMAGE_EXTRA_INSTALL", "INITRAMFS_IMAGE_EXTRA_INSTALL")


def efibootmgr_manifests():
    for path in sorted(ROOT.glob("meta-avocado*/stone/stone-*.json")):
        update = json.loads(path.read_text()).get("update", {})
        actions = {k: update.get(k) for k in ("activate", "commit", "rollback")}
        if any(isinstance(a, dict) and a.get("type") == TOOL for a in actions.values()):
            yield path, actions


def kas_chain(path, seen=None):
    """The kas file and every meta-avocado file it includes, recursively."""
    seen = seen if seen is not None else []
    if path in seen:
        return seen
    seen.append(path)
    for inc in re.findall(r"^\s*file:\s*(\S+)", path.read_text(), re.M):
        kas_chain(ROOT / inc, seen)
    return seen


def kas_installs(machine_yml, var):
    pkgs = []
    for f in kas_chain(machine_yml):
        for value in re.findall(rf'^\s*{var}:append\s*=\s*"([^"]*)"', f.read_text(), re.M):
            pkgs += value.split()
    return pkgs


def recipe(pn):
    hits = list(ROOT.glob(f"meta-avocado*/recipes-*/**/{pn}.bb"))
    return hits[0] if hits else None


def expand(pkgs, depth=0):
    """Packages plus the RDEPENDS of every packagegroup among them."""
    out = set(pkgs)
    for pkg in pkgs:
        bb = recipe(pkg) if pkg.startswith("packagegroup-") and depth < 3 else None
        if not bb:
            continue
        code = "\n".join(l for l in bb.read_text().splitlines() if not l.lstrip().startswith("#"))
        assigns = dict(re.findall(r'^([A-Z_]+)\s*\??=\s*"([^"]*)"', code, re.M))
        for value in re.findall(r'^RDEPENDS:\$\{PN\}\s*\+?=\s*"([^"]*)"', code, re.M):
            value = re.sub(r"\$\{([A-Z_]+)\}", lambda m: assigns.get(m.group(1), ""), value)
            out |= expand(value.split(), depth + 1)
    return out


class EfibootmgrSlotActions(unittest.TestCase):
    def test_manifests_found(self):
        names = [p.name for p, _ in efibootmgr_manifests()]
        self.assertIn("stone-qemux86-64.json", names)

    def test_rootfs_and_initramfs_ship_efibootmgr(self):
        for manifest, _ in efibootmgr_manifests():
            machine = manifest.stem.removeprefix("stone-")
            machine_yml = ROOT / "kas/machine" / f"{machine}.yml"
            self.assertTrue(machine_yml.exists(), f"{manifest.name}: no {machine_yml}")
            for var in INSTALL_VARS:
                with self.subTest(machine=machine, var=var):
                    self.assertIn(TOOL, expand(kas_installs(machine_yml, var)))

    def test_activate_has_a_commit(self):
        for manifest, actions in efibootmgr_manifests():
            with self.subTest(manifest=manifest.name):
                self.assertEqual((actions["commit"] or {}).get("type"), TOOL)

    def test_missing_tool_is_caught(self):
        self.assertNotIn(TOOL, expand(["packagegroup-avocado-rootfs"]))
        self.assertIn(TOOL, expand(["packagegroup-avocado-x86-64-rootfs"]))


if __name__ == "__main__":
    unittest.main()
