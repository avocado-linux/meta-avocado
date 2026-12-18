# SPDX-License-Identifier: Apache-2.0
"""The OOT base aggregate must not install NVIDIA's tegra-se crypto modules.

L4T denylists the out-of-tree tegra-se, tegra-se-kds and tegra-se-nvrng modules,
but the vendored layer lists tegra-se and tegra-se-nvrng in its base driver
group, which becomes the runtime dependency list of nvidia-kernel-oot-base.
The append removes both names from that list. BitBake's `:remove` compares
expanded tokens, so a removal written without the module prefix matches nothing
and the build still succeeds; this test applies the removal rule to a copy of
the vendored list so that failure mode is caught on every run.

Run with:
    PYTHONPATH=meta-avocado/lib python3 -m unittest discover -s meta-avocado/tests
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BBAPPEND = ROOT / "meta-avocado-nvidia" / "recipes-kernel" / "nvidia-kernel-oot" / "nvidia-kernel-oot_%.bbappend"

PREFIX_VAR = "${KERNEL_MODULE_PACKAGE_PREFIX}"
# Value of KERNEL_MODULE_PACKAGE_PREFIX (line 36 of nvidia-kernel-oot.inc).
PREFIX = "nv-"

# Excerpt of TEGRA_OOT_BASE_DRIVERS, copied from nvidia-kernel-oot.inc lines
# 250-293 at meta-tegra commit feab7664000f313f655d20d2f39c04432214dc25 (the pin
# in kas/vendor/nvidia.yml): the neighbours of the two crypto modules and both
# ends of the group. The BSP bump deletes this test together with the override.
VENDORED_BASE_EXCERPT = [
    PREFIX_VAR + "kernel-module-" + name
    for name in (
        "host1x",
        "mc-utils",
        "nvethernet",
        "tegra-bpmp",
        "tegra-mce",
        "tegra-se",
        "tegra-se-nvrng",
        "tegra-wmark",
        "tsecriscv",
    )
]

TEGRA_SE_NAMES = [
    PREFIX + "kernel-module-tegra-se",
    PREFIX + "kernel-module-tegra-se-nvrng",
]


def removed_names(text):
    """Tokens removed from the aggregate's RDEPENDS by `text`, unexpanded."""
    names = []
    for m in re.finditer(r'^RDEPENDS:\$\{PN\}-base:remove\s*=\s*"([^"]*)"', text, re.M):
        names.extend(m.group(1).split())
    return names


def _expand(token):
    return token.replace(PREFIX_VAR, PREFIX)


def apply_remove(tokens, removed):
    """BitBake's :remove rule: expand both sides, drop tokens exactly equal."""
    drop = {_expand(t) for t in removed}
    return [t for t in (_expand(t) for t in tokens) if t not in drop]


class NvidiaKernelOotBase(unittest.TestCase):
    def _resolved(self, text):
        return apply_remove(VENDORED_BASE_EXCERPT, removed_names(text))

    def test_tegra_se_is_not_in_the_resolved_base_list(self):
        resolved = self._resolved(BBAPPEND.read_text())
        left = [t for t in resolved if "tegra-se" in t]
        self.assertEqual([], left, "tegra-se modules still in the base aggregate: %s" % left)

    def test_only_the_two_crypto_modules_are_removed(self):
        removed = sorted(_expand(t) for t in removed_names(BBAPPEND.read_text()))
        self.assertEqual(sorted(TEGRA_SE_NAMES), removed)
        resolved = self._resolved(BBAPPEND.read_text())
        expected = [t for t in apply_remove(VENDORED_BASE_EXCERPT, []) if t not in TEGRA_SE_NAMES]
        self.assertEqual(expected, resolved)

    def test_a_removal_without_the_prefix_removes_nothing(self):
        text = BBAPPEND.read_text().replace(PREFIX_VAR, "")
        resolved = self._resolved(text)
        for name in TEGRA_SE_NAMES:
            self.assertIn(name, resolved)

    def test_an_absent_override_removes_nothing(self):
        resolved = self._resolved("")
        for name in TEGRA_SE_NAMES:
            self.assertIn(name, resolved)


if __name__ == "__main__":
    unittest.main()
