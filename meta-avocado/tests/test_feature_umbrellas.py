# SPDX-License-Identifier: Apache-2.0
"""kas/feature/complete.yml and almost-complete.yml: how the two umbrellas relate.

complete.yml is what CI and the build cluster build, so its meaning must not
move. almost-complete.yml is the same set without the slow packages: browsers.yml
(chromium), the whole qt.yml stack, and, through AVOCADO_SKIP_WEB_ENGINES,
wpewebkit with its backend and launcher in the graphics group. This checks that
the two include lists cannot drift apart beyond those two fragments and that only
the almost-complete umbrellas set the skip variable.

Run with:
    python3 -m unittest discover -s meta-avocado/tests
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FEATURE = ROOT / "kas" / "feature"
QT_GROUP = ROOT / "meta-avocado" / "recipes-avocado" / "packagegroups" / "packagegroup-avocado-feature-qt.bb"

GRAPHICS_GROUP = ROOT / "meta-avocado" / "recipes-avocado" / "packagegroups" / "packagegroup-avocado-feature-graphics.bb"

# What almost-complete.yml leaves out of complete.yml, and nothing else: the
# browsers, and the Qt stack, which no image recipe in this layer installs.
SLOW = {"kas/feature/browsers.yml", "kas/feature/qt.yml"}

# The webkit stack the graphics group carries: the engine, the backend only it
# uses and the launcher only it runs.
WEBKIT = {"wpewebkit", "wpebackend-fdo", "cog"}


class _Datastore:
    """Just enough of a bitbake datastore for the group's inline python."""

    def __init__(self, **values):
        self.values = values

    def getVar(self, name):
        return self.values.get(name)


def opengl_packages(skip):
    """The graphics group's OPENGL_PACKAGES with AVOCADO_SKIP_WEB_ENGINES set to skip.

    Reads the list and every unqualified :remove the way bitbake does, with no
    machine override applied.
    """
    src = GRAPHICS_GROUP.read_text()
    listing = re.search(r'^OPENGL_PACKAGES = "(.*?)"$', src, re.M | re.S).group(1)
    packages = listing.replace("\\\n", " ").split()
    d = _Datastore(AVOCADO_SKIP_WEB_ENGINES=skip)
    for expr in re.findall(r'^OPENGL_PACKAGES:remove = "\$\{@(.*)\}"$', src, re.M):
        gone = eval(expr, {"d": d}).split()
        packages = [p for p in packages if p not in gone]
    return packages


def includes(path):
    """The kas/feature/*.yml fragments an umbrella lists, in order."""
    return re.findall(r"^\s*file:\s*(kas/feature/\S+\.yml)\s*$", path.read_text(), re.M)


class Umbrellas(unittest.TestCase):
    def test_complete_still_includes_browsers(self):
        self.assertIn("kas/feature/browsers.yml", includes(FEATURE / "complete.yml"))

    def test_almost_complete_is_complete_minus_the_slow_fragments(self):
        complete = includes(FEATURE / "complete.yml")
        almost = includes(FEATURE / "almost-complete.yml")
        self.assertEqual(almost, [f for f in complete if f not in SLOW])

    def test_only_almost_complete_skips_web_engines(self):
        skip = re.compile(r'^\s*AVOCADO_SKIP_WEB_ENGINES\s*=\s*"1"\s*$', re.M)
        self.assertRegex((FEATURE / "almost-complete.yml").read_text(), skip)
        self.assertNotRegex((FEATURE / "complete.yml").read_text(), skip)

    def test_qt_group_keeps_qtwebengine_unless_skipped(self):
        src = QT_GROUP.read_text()
        self.assertRegex(src, r"AVOCADO_SKIP_WEB_ENGINES")
        self.assertRegex(src, r"qtwebengine")

    def test_almost_complete_leaves_the_qt_stack_out(self):
        self.assertIn("kas/feature/qt.yml", includes(FEATURE / "complete.yml"))
        self.assertNotIn("kas/feature/qt.yml", includes(FEATURE / "almost-complete.yml"))

    def test_almost_complete_no_qt_lists_the_same_fragments_as_almost_complete(self):
        """The no-qt file copies the include list by hand; this is what keeps the copy honest."""
        self.assertEqual(
            includes(FEATURE / "almost-complete-no-qt.yml"),
            includes(FEATURE / "almost-complete.yml"),
        )

    def test_almost_complete_no_qt_keeps_the_web_engine_skip(self):
        skip = re.compile(r'^\s*AVOCADO_SKIP_WEB_ENGINES\s*=\s*"1"\s*$', re.M)
        self.assertRegex((FEATURE / "almost-complete-no-qt.yml").read_text(), skip)


MACHINE = ROOT / "meta-avocado-arm64" / "conf" / "machine" / "avocado-arm64-uefi-v9.conf"


class Armv8Userland(unittest.TestCase):
    """kas/feature/armv8-userland.yml is what made Avocado OS boot on a vSoC with an Armv8.2-class CPU."""

    def test_overlay_sets_the_baseline_aarch64_tune(self):
        text = (FEATURE / "armv8-userland.yml").read_text()
        self.assertRegex(text, re.compile(r'^\s*DEFAULTTUNE\s*=\s*"aarch64"\s*$', re.M))

    def test_machine_assigns_its_tune_weakly_so_the_overlay_wins(self):
        """A hard assignment in the machine file would beat the overlay's local.conf value silently."""
        text = MACHINE.read_text()
        assigned = re.findall(r"^\s*DEFAULTTUNE\s*(\?\??=|:=|\+=|=)", text, re.M)
        self.assertTrue(assigned, "the machine no longer sets DEFAULTTUNE at all")
        self.assertEqual(set(assigned), {"?="})

    def test_overlay_is_not_part_of_any_umbrella(self):
        """It is opt-in: no umbrella may pull the baseline tune in for every build."""
        for umbrella in FEATURE.glob("*.yml"):
            if umbrella.name == "armv8-userland.yml":
                continue
            self.assertNotIn("kas/feature/armv8-userland.yml", includes(umbrella), umbrella.name)


class GraphicsGroupWebkit(unittest.TestCase):
    def test_webkit_is_in_the_graphics_group_by_default(self):
        got = opengl_packages(None)
        self.assertTrue(WEBKIT <= set(got), got)
        self.assertIn("weston", got)

    def test_skipping_web_engines_drops_the_webkit_stack_and_nothing_else(self):
        kept = set(opengl_packages(None)) - WEBKIT
        self.assertEqual(set(opengl_packages("1")), kept)

    def test_other_values_of_the_variable_keep_webkit(self):
        self.assertTrue(WEBKIT <= set(opengl_packages("0")))


if __name__ == "__main__":
    unittest.main()
