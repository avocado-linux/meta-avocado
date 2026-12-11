# SPDX-License-Identifier: Apache-2.0
"""avocado-distro can be narrowed to chosen recipes and still write the repo map.

docs/multi-kernel.md ("Narrowing avocado-distro to chosen recipes") documents two
variables as the supported way to do that: AVOCADO_DISTRO_FEED_TASKS (the default
build's meta-targets) and AVOCADO_MULTIKERNEL_MC_RECIPES (the alternate-multiconfig
recipes). These tests pin the wiring that makes it work, without running bitbake:
the merge itself is covered in meta-avocado-sbom/tests/test_multikernel_merge.py.

Run with:
    python3 -m unittest discover -s meta-avocado/tests
"""

import os
import re
import textwrap
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LAYER = os.path.join(HERE, "..")
DISTRO_BB = os.path.join(LAYER, "recipes-avocado", "distro", "avocado-distro.bb")
BBCLASS = os.path.join(LAYER, "classes", "avocado-multikernel.bbclass")
FEED_TASK_NAMES = ("avocado-core", "avocado-stone", "avocado-pkg-extra",
                   "avocado-pkg-sdk-all", "avocado-image-rootfs",
                   "avocado-image-initramfs")


def _read(path):
    with open(path) as f:
        return f.read()


def _mcdepends(mc_recipes):
    """Run the class's anonymous python with AVOCADO_MULTIKERNEL_MC_RECIPES set."""
    m = re.search(r"^python \(\) \{\n(.*?)^\}\n", _read(BBCLASS), re.M | re.S)
    assert m, "the anonymous python block is not in %s" % BBCLASS
    appended, warnings = [], []

    class Datastore:
        def getVar(self, name):
            return mc_recipes if name == "AVOCADO_MULTIKERNEL_MC_RECIPES" else None

        def appendVarFlag(self, var, flag, value):
            appended.append((var, flag, value))

    bb = types.SimpleNamespace(warn=warnings.append)
    body = "def anon(d, bb):\n" + textwrap.indent(textwrap.dedent(m.group(1)), "    ")
    scope = {}
    exec(compile(body, BBCLASS, "exec"), scope)  # noqa: S102 - the repo's own class
    scope["anon"](Datastore(), bb)
    return appended, warnings


class TestFeedTasks(unittest.TestCase):
    def setUp(self):
        self.recipe = _read(DISTRO_BB)

    def test_the_default_value_names_the_six_feed_meta_targets(self):
        m = re.search(r'^AVOCADO_DISTRO_FEED_TASKS = "(.*?)"\n', self.recipe,
                      re.M | re.S)
        self.assertIsNotNone(m)
        tasks = m.group(1).replace("\\\n", " ").split()
        self.assertEqual(tasks, ["%s:do_build" % n for n in FEED_TASK_NAMES])

    def test_only_the_variable_names_those_tasks(self):
        # An empty value must drop every one of them: no code line may pull a
        # feed meta-target into avocado-distro. Comments explain, they do not build.
        outside = re.sub(r'^AVOCADO_DISTRO_FEED_TASKS = ".*?"\n', "", self.recipe,
                         flags=re.M | re.S)
        code = "\n".join(l for l in outside.splitlines()
                         if not l.lstrip().startswith("#"))
        for name in FEED_TASK_NAMES:
            self.assertNotIn(name, code)

    def test_compile_and_merge_depend_on_the_variable(self):
        self.assertIn('do_compile[depends] += "${AVOCADO_DISTRO_FEED_TASKS}"',
                      self.recipe)
        self.assertIn('do_multikernel_merge[depends] += "${AVOCADO_DISTRO_FEED_TASKS}"',
                      self.recipe)

    def test_the_feed_sbom_targets_follow_the_feed_tasks(self):
        # The default target is avocado-distro itself, whose tasks are read from
        # the variable, so narrowing the variable narrows the SBOM targets.
        self.assertIn('AVOCADO_FEED_SBOM_TARGETS ?= "avocado-distro"', self.recipe)
        self.assertIn('deps.extend(d.getVar("AVOCADO_DISTRO_FEED_TASKS").split())',
                      self.recipe)

    def test_the_map_is_written_by_do_compile_whatever_the_feed_tasks_are(self):
        m = re.search(r"^python do_compile\(\) \{\n(.*?)^\}\n", self.recipe, re.M | re.S)
        self.assertIsNotNone(m)
        self.assertIn("do_create_repo_map", m.group(1))
        self.assertNotIn("AVOCADO_DISTRO_FEED_TASKS", m.group(1))
        self.assertIn("addtask compile after do_configure before do_build", self.recipe)


class TestMulticonfigRecipes(unittest.TestCase):
    NARROW = "jetson-l4t:linux-jammy-nvidia-tegra jetson-l4t:nvidia-kernel-oot"
    FULL = NARROW + " jetson-l4t:kernel-devsrc"

    def test_a_narrowed_list_builds_only_the_named_recipes(self):
        appended, warnings = _mcdepends(self.NARROW)
        self.assertEqual(warnings, [])
        self.assertEqual(appended, [(
            "do_multikernel_merge", "mcdepends",
            " mc::jetson-l4t:linux-jammy-nvidia-tegra:do_build"
            " mc::jetson-l4t:nvidia-kernel-oot:do_build")])

    def test_a_longer_list_adds_the_other_recipe(self):
        appended, _ = _mcdepends(self.FULL)
        self.assertIn("mc::jetson-l4t:kernel-devsrc:do_build", appended[0][2])
        self.assertIn("mc::jetson-l4t:linux-jammy-nvidia-tegra:do_build", appended[0][2])

    def test_an_empty_list_adds_no_dependency(self):
        self.assertEqual(_mcdepends("")[0], [])

    def test_mcdepends_skips_an_entry_without_a_recipe_and_warns(self):
        appended, warnings = _mcdepends("jetson-l4t")
        self.assertEqual(appended, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("jetson-l4t", warnings[0])


if __name__ == "__main__":
    unittest.main()
