#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0

"""What this layer changes in the sbom-cve-check stack to run on scarthgap.

The recipes and classes come from OE-core, which on scarthgap has none of
them. These are the parts that differ from OE-core's or from the wrynose
layer's, each read straight from the file that carries it:

  - avocado-cve-report is skipped at world scope, since scarthgap OE-core has
    no meta-world-recipe-sbom to scan; feed scope builds its own document from
    package documents instead (test_feedsbom_scarthgap.py);
  - the CVE databases unpack into S, since scarthgap's fetcher has no
    UNPACKDIR;
  - the NVD database's license, cve-tou, comes from the database itself
    (NO_GENERIC_LICENSE), since scarthgap's common-licenses lacks it;
  - spdx-python-model installs the published wheel instead of building the
    sdist, whose build backend scarthgap cannot provide.

  cd meta-avocado-sbom/tests && PYTHONPATH=../lib python3 -m unittest discover -p 'test_*.py'
"""

import os
import re
import tempfile
import textwrap
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LAYER = os.path.normpath(os.path.join(HERE, ".."))
REPORT_BB = os.path.join(LAYER, "recipes-avocado", "avocado-cve-report",
                         "avocado-cve-report.bb")
DB_DIR = os.path.join(LAYER, "recipes-devtools", "sbom-cve-check")
DB_INC = os.path.join(DB_DIR, "sbom-cve-check-update-db.inc")
MODEL_BB = os.path.join(LAYER, "recipes-devtools", "python",
                        "python3-spdx-python-model_0.0.6.bb")
LAYER_CONF = os.path.join(LAYER, "conf", "layer.conf")


def read(path):
    with open(path) as f:
        return f.read()


def python_function(path, header):
    """The body of a python function in a recipe or class, as a callable
    taking (d, bb) - the names a bitbake python function sees."""
    text = read(path)
    m = re.search(r"^%s \{\n(.*?)^\}" % re.escape(header), text, re.M | re.S)
    assert m, "%s not found in %s" % (header, path)
    ns = {}
    exec("def run(d, bb):\n" + textwrap.indent(textwrap.dedent(m.group(1)), "    "), ns)
    return ns["run"]


class SkipRecipe(Exception):
    pass


class Fatal(Exception):
    pass


def fake_bb(fetch=None, tasks=None):
    def fatal(msg):
        raise Fatal(msg)

    def addtask(task, before, after, d):
        tasks.append((task, before, after))

    def deltask(task, d):
        tasks.append(("deleted", task))
    return types.SimpleNamespace(
        parse=types.SimpleNamespace(SkipRecipe=SkipRecipe),
        fatal=fatal,
        fetch2=fetch,
        build=types.SimpleNamespace(addtask=addtask, deltask=deltask),
    )


class Data:
    def __init__(self, **values):
        self.values = values
        self.flags = {}

    def getVar(self, name):
        return self.values.get(name)

    def appendVarFlag(self, var, flag, value):
        self.flags[(var, flag)] = self.flags.get((var, flag), "") + value

    def setVarFlag(self, var, flag, value):
        self.flags[(var, flag)] = value


class ReportScopeTests(unittest.TestCase):
    def run_anonymous(self, **values):
        d = Data(**values)
        d.tasks = []
        python_function(REPORT_BB, "python ()")(d, fake_bb(tasks=d.tasks))
        return d

    def test_world_scope_skips_the_recipe(self):
        with self.assertRaises(SkipRecipe) as cm:
            self.run_anonymous(AVOCADO_CVE_SCOPE="world")
        self.assertIn('"image" scope', str(cm.exception))
        self.assertIn("kas/feature/cve-check-feed.yml", str(cm.exception))

    def test_image_is_the_default(self):
        # A build that stacks cve-check.yml alone reports on the image that
        # fragment adds the scan class to.
        self.assertRegex(read(REPORT_BB), r'(?m)^AVOCADO_CVE_SCOPE \?= "image"$')

    def test_the_boot_chain_default_is_kept(self):
        # The BSP layers append to it; image scope warns about what it lists.
        self.assertRegex(read(REPORT_BB),
                         r'(?m)^AVOCADO_CVE_BOOT_CHAIN \?= "u-boot trusted-firmware-a optee-os"$')
        self.assertIn('d.getVar("AVOCADO_CVE_BOOT_CHAIN")', read(REPORT_BB))

    def test_the_database_commits_go_beside_the_report(self):
        text = read(REPORT_BB)
        self.assertRegex(text, r"(?m)^AVOCADO_CVE_DATABASES_FILE \?= .*\.databases\.json\"$")
        self.assertRegex(text, r"(?m)^require conf/sbom-cve-check-config\.inc$")
        self.assertIn('scaninputs.revisions(d.getVar("SBOM_CVE_CHECK_DEPLOY_DB_DIR")', text)

    def test_the_image_paths_can_be_overridden(self):
        # Built from AVOCADO_CVE_IMAGE and the IMAGE_NAME avocado-image-rootfs
        # sets; another image points both at its own files.
        text = read(REPORT_BB)
        self.assertRegex(text, r"(?m)^AVOCADO_CVE_MANIFEST \?= ")
        self.assertRegex(text, r"(?m)^AVOCADO_CVE_IMAGE_INSTALLED \?= ")
        m = re.search(r'bb\.fatal\("No sbom-cve-check manifest at %s\.(.*?)% \(', text, re.S)
        self.assertTrue(m)
        for word in ("IMAGE_NAME", "AVOCADO_CVE_MANIFEST", "AVOCADO_CVE_IMAGE_INSTALLED"):
            self.assertIn(word, m.group(1))

    def test_image_scope_reads_the_image_scan(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="image",
                               AVOCADO_CVE_IMAGE="avocado-image-rootfs")
        self.assertEqual(d.flags[("do_cve_report", "depends")],
                         " avocado-image-rootfs:do_sbom_cve_check")

    def test_image_scope_adds_no_feed_task(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="image",
                               AVOCADO_CVE_IMAGE="avocado-image-rootfs")
        self.assertEqual(d.tasks, [])

    def test_feed_scope_runs_its_own_tasks(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed",
                               SBOM_CVE_CHECK_UPDATE_DB_DEPENDENCIES=" db-native:do_patch")
        self.assertEqual(d.tasks, [("do_feed_sbom", "do_cve_report", None),
                                   ("do_feed_scan", "do_cve_report", "do_feed_sbom"),
                                   ("deleted", "do_rm_work_all")])
        self.assertNotIn(("do_cve_report", "depends"), d.flags)
        self.assertEqual(d.flags[("do_feed_sbom", "nostamp")], "1")
        self.assertEqual(d.flags[("do_feed_scan", "nostamp")], "1")
        self.assertEqual(d.flags[("do_feed_scan", "depends")].split(),
                         ["python3-sbom-cve-check-native:do_populate_sysroot",
                          "db-native:do_patch"])
        self.assertNotIn(("do_feed_sbom", "depends"), d.flags)

    def test_feed_scope_on_a_multi_kernel_machine_reruns_the_merge(self):
        # The RPM manifest reads the list of RPMs the merge published, which is
        # this build's only if the merge reran. On the first feed task, so an
        # alternate kernel the merge's dependencies rebuild is complete before
        # the document reads it.
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed",
                               AVOCADO_MULTIKERNEL_MC_RECIPES="raspberrypi-6_6:linux-raspberrypi",
                               AVOCADO_FEED_SBOM_TARGETS="avocado-distro")
        self.assertEqual(d.flags[("do_feed_sbom", "depends")],
                         " avocado-distro:do_multikernel_merge")
        self.assertNotIn(("do_rpm_manifest", "depends"), d.flags)
        self.assertIn(("deleted", "do_rm_work_all"), d.tasks)

    def test_feed_scope_asks_for_every_spdx_task_of_the_feed_targets(self):
        # A recipe's build links to its build dependencies' builds, and sstate
        # restores those only for a task that runs. The targets' graph is read
        # through a task that is never scheduled.
        for mc_recipes in ("", "raspberrypi-6_6:linux-raspberrypi"):
            with self.subTest(mc_recipes=mc_recipes):
                d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed",
                                       AVOCADO_MULTIKERNEL_MC_RECIPES=mc_recipes,
                                       AVOCADO_FEED_SBOM_TARGETS="avocado-distro extra-feed")
                self.assertEqual(d.flags[("do_feed_sbom", "recrdeptask")],
                                 " do_create_spdx do_create_package_spdx")
                self.assertEqual(d.flags[("do_feed_sbom", "recideptask")], "do_feed_targets")
                self.assertEqual(d.flags[("do_feed_targets", "depends")].split(),
                                 ["avocado-distro:do_build", "extra-feed:do_build"])
                self.assertEqual(d.flags[("do_feed_targets", "noexec")], "1")
                self.assertIn(("do_feed_targets", None, None), d.tasks)
                self.assertNotIn(":do_build", d.flags.get(("do_feed_sbom", "depends"), ""))
                # Through the SPDX tasks rm_work would schedule their recipes' rm_work.
                self.assertIn(("deleted", "do_rm_work_all"), d.tasks)

    def test_no_feed_target_asks_for_nothing_beyond_this_recipe(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_FEED_SBOM_TARGETS="")
        self.assertNotIn(("do_feed_sbom", "depends"), d.flags)
        self.assertNotIn(("do_feed_sbom", "recrdeptask"), d.flags)
        self.assertFalse([t for t in d.tasks if t[0] == "do_feed_targets"])

    def test_the_default_feed_target_is_avocado_distro(self):
        self.assertRegex(read(REPORT_BB), r'(?m)^AVOCADO_FEED_SBOM_TARGETS \?= "avocado-distro"$')

    def test_image_scope_leaves_the_merge_alone(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="image", AVOCADO_CVE_IMAGE="x",
                               AVOCADO_MULTIKERNEL_MC_RECIPES="raspberrypi-6_6:linux-raspberrypi",
                               AVOCADO_FEED_SBOM_TARGETS="avocado-distro")
        self.assertNotIn(("do_feed_sbom", "recrdeptask"), d.flags)
        self.assertNotIn(("do_feed_sbom", "depends"), d.flags)
        self.assertNotIn(("do_rpm_manifest", "depends"), d.flags)
        self.assertEqual(d.tasks, [])

    def test_an_unknown_scope_is_fatal(self):
        with self.assertRaises(Fatal):
            self.run_anonymous(AVOCADO_CVE_SCOPE="bogus")

    def test_the_recipe_uses_the_layer_nospdx(self):
        # avocado-nospdx also deletes the runtime SPDX task scarthgap's nospdx
        # misses (meta-avocado/classes/avocado-nospdx.bbclass).
        self.assertRegex(read(REPORT_BB), r"(?m)^inherit nopackages avocado-nospdx$")


class ImageClassTests(unittest.TestCase):
    """The scan class goes on the image the report reads, not on every image:
    the initramfs's result is never read, and the packages-only images write
    no SBOM for it to scan."""

    KAS = os.path.normpath(os.path.join(LAYER, "..", "kas"))

    def appends(self):
        found = []
        for root, _, files in os.walk(self.KAS):
            for name in files:
                if name.endswith(".yml"):
                    for line in read(os.path.join(root, name)).splitlines():
                        if re.match(r"\s*IMAGE_CLASSES\b.*sbom-cve-check", line):
                            found.append((name, line.strip()))
        return found

    def test_only_the_report_image_gets_the_class(self):
        # And the feed fragment takes it off again: at feed scope the report
        # reads the feed document, which covers that image's packages, so the
        # image scan would be work nothing reads.
        image = re.search(r'(?m)^AVOCADO_CVE_IMAGE \?= "([^"]+)"$', read(REPORT_BB)).group(1)
        self.assertEqual(sorted(self.appends()), [
            ("cve-check-feed.yml",
             'IMAGE_CLASSES:remove:pn-%s = "sbom-cve-check"' % image),
            ("cve-check.yml",
             'IMAGE_CLASSES:append:pn-%s = " sbom-cve-check"' % image)])


class DatabaseUnpackTests(unittest.TestCase):
    def test_s_is_the_database_directory(self):
        self.assertRegex(
            read(DB_INC),
            r'(?m)^S = "\$\{SBOM_CVE_CHECK_DEPLOY_DB_DIR\}/\$\{SBOM_CVE_CHECK_DB_NAME\}"$')

    def test_no_unpackdir(self):
        # scarthgap's fetcher never reads it, so setting it would only look
        # like it worked.
        self.assertNotRegex(read(DB_INC), r"(?m)^UNPACKDIR\b")

    def test_do_unpack_unpacks_into_s(self):
        roots = []

        class Fetch:
            def __init__(self, urls, d):
                self.urls = urls

            def unpack(self, root):
                roots.append((self.urls, root))

        fetch2 = types.SimpleNamespace(Fetch=Fetch, BBFetchException=Exception)
        d = Data(SRC_URI="git://example.com/db.git;branch=main;destsuffix=",
                 S="/deploy/sbom-cve-check/databases/nvd-fkie")
        python_function(DB_INC, "python do_unpack()")(d, fake_bb(fetch2))
        self.assertEqual(roots, [(["git://example.com/db.git;branch=main;destsuffix="],
                                  "/deploy/sbom-cve-check/databases/nvd-fkie")])

    def test_a_fetch_error_is_fatal(self):
        class Broken(Exception):
            pass

        class Fetch:
            def __init__(self, urls, d):
                raise Broken("no network")

        fetch2 = types.SimpleNamespace(Fetch=Fetch, BBFetchException=Broken)
        d = Data(SRC_URI="git://example.com/db.git", S="/s")
        with self.assertRaises(Fatal):
            python_function(DB_INC, "python do_unpack()")(d, fake_bb(fetch2))

    def test_both_database_recipes_unpack_with_an_empty_destsuffix(self):
        # The clone lands in S itself only with destsuffix empty; the git
        # fetcher's default would put it in S/git/.
        recipes = [f for f in os.listdir(DB_DIR) if f.startswith("sbom-cve-check-update-")
                   and f.endswith(".bb")]
        self.assertEqual(len(recipes), 2, recipes)
        for name in recipes:
            text = read(os.path.join(DB_DIR, name))
            with self.subTest(recipe=name):
                self.assertRegex(text, r'(?m)^SRC_URI = "git://[^"]*;destsuffix="$')
                self.assertRegex(text, r"(?m)^require sbom-cve-check-update-db\.inc$")


class LicenseTests(unittest.TestCase):
    def test_a_database_license_without_a_generic_text_names_its_own_file(self):
        for name in os.listdir(DB_DIR):
            if not name.endswith(".bb"):
                continue
            text = read(os.path.join(DB_DIR, name))
            lic = re.search(r'(?m)^LICENSE = "([^"]+)"$', text).group(1)
            if lic in ("MIT", "GPL-2.0-or-later"):
                continue
            with self.subTest(recipe=name, license=lic):
                chksum = re.search(r'(?m)^LIC_FILES_CHKSUM = "file://([^;"]+)', text).group(1)
                self.assertIn('NO_GENERIC_LICENSE[%s] = "%s"' % (lic, chksum), text)



class ScannerRecipeTests(unittest.TestCase):
    def test_the_target_package_pulls_in_the_standard_library(self):
        # On a target image python3-core alone lacks logging and json, which
        # the tool imports at startup, and the database backend runs git.
        text = read(os.path.join(DB_DIR, "python3-sbom-cve-check_1.4.0.bb"))
        self.assertRegex(text, r'(?m)^RDEPENDS:\$\{PN\}:append:class-target = " python3-modules git"$')
        self.assertNotRegex(text, r'(?m)^RDEPENDS:\$\{PN\}(:append)? *\+?= *"[^"]*python3-modules')


class SpdxPythonModelTests(unittest.TestCase):
    def setUp(self):
        self.text = read(MODEL_BB)

    def test_fetches_the_wheel_as_a_zip(self):
        # downloadfilename .zip is what makes the fetcher unzip it and
        # base.bbclass add unzip-native to do_unpack.
        m = re.search(r'(?m)^PYPI_SRC_URI = "([^"]+)"$', self.text)
        self.assertTrue(m)
        uri = m.group(1)
        self.assertIn("-py3-none-any.whl;", uri)
        self.assertIn(";downloadfilename=${PYPI_PACKAGE}-${PV}-py3-none-any.zip", uri)
        self.assertIn(";subdir=${PYPI_PACKAGE}-${PV}", uri)

    def test_installs_the_package_and_its_metadata(self):
        install = re.search(r"(?ms)^do_install\(\) \{\n(.*?)^\}", self.text).group(1)
        self.assertIn("${S}/spdx_python_model ", install)
        self.assertIn("${S}/spdx_python_model-${PV}.dist-info", install)
        self.assertIn("${D}${PYTHON_SITEPACKAGES_DIR}", install)

    def test_the_license_is_read_from_the_wheel(self):
        self.assertIn("file://spdx_python_model-${PV}.dist-info/licenses/LICENSE;",
                      self.text)

    @unittest.skipUnless(os.environ.get("SPDX_PYTHON_MODEL_WHEEL"),
                         "set SPDX_PYTHON_MODEL_WHEEL to a downloaded wheel to check it")
    def test_the_wheel_holds_what_do_install_copies(self):
        import zipfile
        names = zipfile.ZipFile(os.environ["SPDX_PYTHON_MODEL_WHEEL"]).namelist()
        tops = {n.split("/", 1)[0] for n in names}
        self.assertEqual(tops, {"spdx_python_model", "spdx_python_model-0.0.6.dist-info"})
        self.assertIn("spdx_python_model-0.0.6.dist-info/licenses/LICENSE", names)


if __name__ == "__main__":
    unittest.main()
