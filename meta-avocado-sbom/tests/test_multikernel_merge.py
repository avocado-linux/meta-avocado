#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0

"""The RPM manifest lists exactly the alternate-kernel RPMs the merge published.

Runs avocado-multikernel.bbclass's do_multikernel_merge under bash, against a
fake pair of deploy trees and the alternate tree's sstate manifests, then
builds the manifest from the list it wrote with avocado-cve-report's own
do_rpm_manifest at feed scope.

  python3 -m unittest discover -s meta-avocado-sbom/tests -p 'test_*.py'
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)

from avocado_sbom import rpms  # noqa: E402
from test_rpms import rpm_bytes  # noqa: E402

BBCLASS = os.path.join(HERE, "..", "..", "meta-avocado-distro", "classes",
                       "avocado-multikernel.bbclass")
REPORT_BB = os.path.join(HERE, "..", "recipes-avocado", "avocado-cve-report",
                         "avocado-cve-report.bb")
DISTRO_BB = os.path.join(HERE, "..", "..", "meta-avocado-distro", "recipes-avocado",
                         "distro", "avocado-distro.bb")
MC = "jetson-l4t"
ARCH = "armv8a"
L4T = "5.15.199-l4t-r36.5"
MACHINE = "avocado-jetson-orin-nx"
KERNEL = "linux-noble-nvidia-tegra"
OOT = "nvidia-kernel-oot"
MC_RECIPES = "%s:%s %s:%s" % (MC, KERNEL, MC, OOT)

class Fatal(Exception):
    pass

def report_rpm_manifest(values):
    """Run avocado-cve-report's do_rpm_manifest, with the recipe's own helper
    functions, against a datastore holding values."""
    with open(REPORT_BB) as f:
        text = f.read()
    m = re.search(r"^python do_rpm_manifest\(\) \{\n(.*?)^\}\n", text, re.M | re.S)
    assert m, "do_rpm_manifest not found in %s" % REPORT_BB

    def fatal(msg):
        raise Fatal(msg)

    def remove(path):
        if os.path.lexists(path):
            os.remove(path)
    bb = types.SimpleNamespace(fatal=fatal, warn=lambda *a: None, note=lambda *a: None,
                               plain=lambda *a: None, utils=types.SimpleNamespace(remove=remove))
    d = types.SimpleNamespace(getVar=lambda name: values.get(name))
    ns = {"bb": bb, "os": os}
    for block in re.findall(r"^(def \w+\(.*?)(?=^\S)", text + "\n#", re.M | re.S):
        exec(block, ns)
    exec("def task(d):\n" + textwrap.indent(textwrap.dedent(m.group(1)), "    "), ns)
    ns["task"](d)

def merge_body():
    with open(BBCLASS) as f:
        text = f.read()
    m = re.search(r"^do_multikernel_merge\(\) \{\n(.*?)^\}\naddtask multikernel_merge",
                  text, re.S | re.M)
    assert m, "do_multikernel_merge not found in %s" % BBCLASS
    return m.group(1)

@unittest.skipUnless(shutil.which("bash"), "bash not installed")
class MergeListTests(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="avocado-multikernel-test-")
        self.addCleanup(shutil.rmtree, self.top, ignore_errors=True)
        self.deploy = os.path.join(self.top, "tmp", "deploy")
        self.alt_base = os.path.join(self.top, "tmp-%s" % MC)
        self.alt_rpm = os.path.join(self.alt_base, "deploy", "rpm")
        self.feed = os.path.join(self.deploy, "rpm")
        os.makedirs(self.feed)
        self.owned = {}

    def rpm(self, rpm_dir, name, version, release="r0.1", epoch=None, recipe=None):
        rel = "%s/%s-%s-%s.%s.rpm" % (ARCH, name, version, release, ARCH)
        path = os.path.join(rpm_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(rpm_bytes(name, version, release, ARCH, epoch=epoch))
        if recipe:
            self.owned.setdefault(recipe, []).append(path)
        return rel

    def write_sstate_manifests(self):
        # What do_package_write_rpm's sstate manifest lists: the directory it
        # created and every file it installed into DEPLOY_DIR_RPM.
        control = os.path.join(self.alt_base, "sstate-control")
        os.makedirs(control, exist_ok=True)
        for recipe, paths in self.owned.items():
            name = "manifest-%s-%s.package_write_rpm" % (ARCH, recipe)
            with open(os.path.join(control, name), "w") as f:
                f.write("%s/%s/\n" % (self.alt_rpm, ARCH))
                for path in paths:
                    f.write(path + "\n")

    def default_manifest(self, recipe, *rels):
        # What the default multiconfig's do_package_write_rpm installed.
        control = os.path.join(self.top, "tmp", "sstate-control")
        os.makedirs(control, exist_ok=True)
        with open(os.path.join(control, "manifest-%s-%s.package_write_rpm" % (ARCH, recipe)),
                  "w") as f:
            f.write("%s/%s/\n" % (self.feed, ARCH))
            f.writelines(os.path.join(self.feed, rel) + "\n" for rel in rels)

    def merge(self, check=True, mc_recipes=MC_RECIPES):
        # bitbake substitutes these datastore variables; plain shell variables
        # of the same names stand in for them.
        script = "\n".join([
            "set -e",
            "bbnote() { :; }",
            "bbwarn() { echo \"WARNING: $*\" >&2; }",
            "bbfatal() { echo \"ERROR: $*\" >&2; exit 1; }",
            'AVOCADO_MULTIKERNEL_MC_RECIPES="%s"' % mc_recipes,
            'TOPDIR="%s"' % self.top,
            'DEPLOY_DIR="%s"' % self.deploy,
            'SSTATE_MANIFESTS="%s"' % os.path.join(self.top, "tmp", "sstate-control"),
            "do_multikernel_merge() {",
            merge_body(),
            "}",
            "do_multikernel_merge",
        ])
        return subprocess.run(["bash", "-c", script], capture_output=True,
                              text=True, check=check)

    def listed(self):
        return rpms.read_merged_rpms(rpms.merged_rpms_path(self.deploy, MC))

    def pkgdata(self, tmp, recipe, packages):
        reverse = os.path.join(self.top, tmp, "pkgdata", "jetson", "runtime-reverse")
        os.makedirs(reverse, exist_ok=True)
        for name, (pkgv, pkgr) in packages.items():
            with open(os.path.join(reverse, name), "w") as f:
                f.write("PN: %s\nPV: %s\nPKGV: %s\nPKGR: %s\nPKGSIZE:%s: 10\n"
                        % (recipe, pkgv, pkgv, pkgr, name))

    def build_trees(self, oot_epoch=None):
        # The default multiconfig's feed already holds nvidia-kernel-oot's own
        # package, which its build installed; the alternate tree built the
        # same NEVRA, the same file unless oot_epoch gives it another header.
        self.default_manifest(OOT, self.rpm(self.feed, OOT, "36.5.2", "r0.3"))
        self.rpm(self.feed, "base-files", "3.0.14")
        self.rpm(self.alt_rpm, "kernel-%s" % L4T, "5.15.199+git0+abc", recipe=KERNEL)
        self.rpm(self.alt_rpm, "nv-kernel-module-nvidia-%s" % L4T, "36.5.2", "r0.3",
                 recipe=OOT)
        self.rpm(self.alt_rpm, OOT, "36.5.2", "r0.3", epoch=oot_epoch, recipe=OOT)
        # Built in the alternate tree, not by a recipe it names.
        self.rpm(self.alt_rpm, "base-files", "3.0.14", epoch=1)
        self.write_sstate_manifests()

    def feed_trees(self):
        self.build_trees()
        self.pkgdata("tmp", "base-files", {"base-files": ("3.0.14", "r0.1")})
        self.pkgdata("tmp", OOT, {OOT: ("36.5.2", "r0.3")})
        alt = "tmp-%s" % MC
        self.pkgdata(alt, KERNEL, {"kernel-%s" % L4T: ("5.15.199+git0+abc", "r0.1")})
        self.pkgdata(alt, OOT, {"nv-kernel-module-nvidia-%s" % L4T: ("36.5.2", "r0.3"),
                                OOT: ("36.5.2", "r0.3")})
        self.pkgdata(alt, "base-files", {"base-files": ("3.0.14", "r0.1")})

    def feed_rpm_manifest(self):
        out = os.path.join(self.deploy, "avocado-cve", "avocado-rpm-manifest.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp = os.path.join(self.top, "tmp")
        report_rpm_manifest({
            "AVOCADO_CVE_SCOPE": "feed", "MACHINE": MACHINE, "DISTRO_VERSION": "2026.1",
            "TOPDIR": self.top, "TMPDIR": tmp, "DEPLOY_DIR": self.deploy,
            "DEPLOY_DIR_RPM": self.feed,
            "PKGDATA_DIR": os.path.join(tmp, "pkgdata", "jetson"),
            "AVOCADO_RPM_MANIFEST_FILE": out,
            "AVOCADO_CVE_REPORT_FILE": self.report_file(),
            "AVOCADO_MULTIKERNEL_MC_RECIPES": MC_RECIPES,
        })
        with open(out) as f:
            return json.load(f)

    def report_file(self, write=False):
        """The report do_cve_report wrote just before, at feed scope."""
        path = os.path.join(self.deploy, "avocado-cve", "avocado-cve-report.json")
        if write:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("{}")
        return path

    def test_the_list_is_what_the_feed_serves_from_the_merge(self):
        self.build_trees()
        self.merge()
        self.assertEqual(self.listed(), {
            "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH),
            "%s/nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (ARCH, L4T, ARCH),
            # Already in the feed as the same file: still served.
            "%s/%s-36.5.2-r0.3.%s.rpm" % (ARCH, OOT, ARCH),
        })
        on_disk = {os.path.relpath(os.path.join(root, f), self.feed)
                   for root, _dirs, files in os.walk(self.feed) for f in files}
        self.assertLessEqual(self.listed(), on_disk)

    def test_a_narrowed_recipe_list_merges_only_the_named_recipes(self):
        # AVOCADO_MULTIKERNEL_MC_RECIPES narrowed to the kernel alone, as a feed-only
        # build of that kernel would set it: the other recipe's RPMs stay out of
        # the feed and the published list names only the kernel's.
        self.build_trees()
        os.remove(os.path.join(
            self.feed, ARCH, "%s-36.5.2-r0.3.%s.rpm" % (OOT, ARCH)))
        self.merge(mc_recipes="%s:%s" % (MC, KERNEL))
        kernel_rpm = "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH)
        oot_module = "%s/nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (ARCH, L4T, ARCH)
        self.assertEqual(self.listed(), {kernel_rpm})
        self.assertTrue(os.path.exists(os.path.join(self.feed, kernel_rpm)))
        self.assertFalse(os.path.exists(os.path.join(self.feed, oot_module)))

    def test_a_merge_with_no_recipes_copies_nothing_and_succeeds(self):
        self.build_trees()
        before = {os.path.relpath(os.path.join(root, f), self.feed)
                  for root, _dirs, files in os.walk(self.feed) for f in files}
        self.merge(mc_recipes="")
        after = {os.path.relpath(os.path.join(root, f), self.feed)
                 for root, _dirs, files in os.walk(self.feed) for f in files}
        self.assertEqual(after, before)

    def test_a_second_merge_lists_the_same(self):
        self.build_trees()
        self.merge()
        first = self.listed()
        self.merge()
        self.assertEqual(self.listed(), first)

    def test_the_feed_scope_manifest_reads_the_feed_copy(self):
        self.feed_trees()
        self.merge()
        doc = self.feed_rpm_manifest()
        self.assertEqual(sorted((p["name"], p["file"]) for p in doc["packages"]), [
            ("base-files", "%s/base-files-3.0.14-r0.1.%s.rpm" % (ARCH, ARCH)),
            ("kernel-%s" % L4T,
             "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH)),
            ("nv-kernel-module-nvidia-%s" % L4T,
             "%s/nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (ARCH, L4T, ARCH)),
            (OOT, "%s/%s-36.5.2-r0.3.%s.rpm" % (ARCH, OOT, ARCH)),
        ])
        oot = next(p for p in doc["packages"] if p["name"] == OOT)
        # The header the feed serves, not the alternate tree's copy.
        self.assertIsNone(oot["epoch"])
        self.assertEqual(rpms.check_manifest(doc), [])

    def test_a_list_from_an_earlier_merge_fails_the_manifest(self):
        # nvidia-kernel-oot was rebuilt in the alternate tree at a new release
        # after the merge that wrote the list; the report run does not merge.
        self.feed_trees()
        self.merge()
        self.rpm(self.alt_rpm, "nv-kernel-module-nvidia-%s" % L4T, "36.5.2", "r0.4",
                 recipe=OOT)
        self.pkgdata("tmp-%s" % MC, OOT, {"nv-kernel-module-nvidia-%s" % L4T: ("36.5.2", "r0.4"),
                                          OOT: ("36.5.2", "r0.3")})
        report = self.report_file(write=True)
        with self.assertRaises(Fatal) as caught:
            self.feed_rpm_manifest()
        self.assertIn("nv-kernel-module-nvidia-%s: pkgdata says this build made "
                      "36.5.2-r0.4, which the merge list does not name (it lists "
                      "36.5.2-r0.3); the merge list is older than this build; "
                      "rerun the feed build" % L4T, str(caught.exception))
        # The report this run wrote describes another build than the feed's,
        # so it goes too.
        self.assertFalse(os.path.exists(report))
        self.assertIn("The CVE report is removed with it: build the feed first",
                      str(caught.exception))
        # Merged, it is listed, and the report stays.
        self.write_sstate_manifests()
        self.merge()
        self.report_file(write=True)
        doc = self.feed_rpm_manifest()
        self.assertTrue(os.path.exists(report))
        self.assertIn(("nv-kernel-module-nvidia-%s" % L4T, "r0.4"),
                      [(p["name"], p["release"]) for p in doc["packages"]])

    def test_a_different_file_at_a_path_the_feed_holds_fails_the_merge(self):
        # Built against another kernel under one NEVRA: serving the default's
        # file would install the wrong kernel's modules. A first merge, so
        # nothing is recorded yet, and the default build installed the file:
        # it is never adopted.
        self.build_trees(oot_epoch=1)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        rel = "%s/%s-36.5.2-r0.3.%s.rpm" % (ARCH, OOT, ARCH)
        self.assertIn("ERROR: avocado-multikernel: %s and %s have the same "
                      "name-version-release but differ"
                      % (os.path.join(self.alt_rpm, rel), os.path.join(self.feed, rel)),
                      result.stderr)
        with self.assertRaises(OSError):
            self.listed()
        # The feed keeps the default's file.
        self.assertIsNone(rpms.read_rpm_header(os.path.join(self.feed, rel))["epoch"])
        self.assertNotIn("rpm/%s" % rel, self.recorded())

    def record(self, mc, *keys):
        ledger = os.path.join(self.deploy, "avocado-multikernel")
        os.makedirs(ledger, exist_ok=True)
        with open(os.path.join(ledger, "%s-copied.txt" % mc), "a") as f:
            f.writelines(key + "\n" for key in keys)

    def recorded(self, mc=MC):
        path = os.path.join(self.deploy, "avocado-multikernel", "%s-copied.txt" % mc)
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().split()

    KERNEL_REL = "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH)

    def rewrite_alt_kernel(self, epoch=1):
        # Same name-version-release, new bytes: a rebuild without a PR bump.
        with open(os.path.join(self.alt_rpm, self.KERNEL_REL), "wb") as f:
            f.write(rpm_bytes("kernel-%s" % L4T, "5.15.199+git0+abc", "r0.1", ARCH, epoch=epoch))

    def feed_kernel(self, epoch=None):
        # A kernel RPM in the feed at the path the alternate tree built: the
        # alternate's bytes, or another build's with epoch.
        dest = os.path.join(self.feed, self.KERNEL_REL)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if epoch is None:
            shutil.copyfile(os.path.join(self.alt_rpm, self.KERNEL_REL), dest)
        else:
            with open(dest, "wb") as f:
                f.write(rpm_bytes("kernel-%s" % L4T, "5.15.199+git0+abc", "r0.1", ARCH,
                                  epoch=epoch))
        return dest

    def assert_feed_serves_the_alt_kernel(self):
        with open(os.path.join(self.alt_rpm, self.KERNEL_REL), "rb") as a, \
                open(os.path.join(self.feed, self.KERNEL_REL), "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_a_different_unrecorded_file_fails_the_merge_once_a_record_exists(self):
        # After the first merge: this multiconfig's record does not name it.
        self.build_trees()
        self.record(MC, "rpm/%s/earlier.rpm" % ARCH)
        self.feed_kernel(epoch=1)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR: avocado-multikernel: %s and %s have the same "
                      "name-version-release but differ"
                      % (os.path.join(self.alt_rpm, self.KERNEL_REL),
                         os.path.join(self.feed, self.KERNEL_REL)), result.stderr)
        with self.assertRaises(OSError):
            self.listed()

    def test_the_merge_records_what_it_copied_and_not_the_default_file(self):
        self.build_trees()
        self.merge()
        self.assertEqual(sorted(self.recorded()), sorted([
            "rpm/%s" % self.KERNEL_REL,
            "rpm/%s/nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (ARCH, L4T, ARCH),
        ]))

    def test_a_rebuilt_rpm_the_merge_copied_is_refreshed(self):
        self.build_trees()
        self.merge()
        self.rewrite_alt_kernel()
        self.merge()
        self.assert_feed_serves_the_alt_kernel()
        self.assertIn(self.KERNEL_REL, self.listed())

    def test_an_rpm_another_multiconfig_also_copied_is_not_refreshed(self):
        self.build_trees()
        self.merge()
        self.record("jetson-l4t-rt", "rpm/%s" % self.KERNEL_REL)
        self.rewrite_alt_kernel()
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def test_bytes_another_multiconfig_copied_are_shared_and_not_refreshed(self):
        # Another multiconfig's merge put these exact bytes in the feed first;
        # they are published for this one too.
        self.build_trees()
        self.feed_kernel()
        self.record("jetson-l4t-rt", "rpm/%s" % self.KERNEL_REL)
        self.merge()
        self.assertIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.rewrite_alt_kernel()
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def test_a_default_build_file_with_the_same_bytes_is_not_claimed(self):
        # The default build installed it: on the first merge, and after it,
        # when this multiconfig's record and another's do not list it.
        for first in (True, False):
            with self.subTest(first=first):
                self.setUp()
                self.build_trees()
                self.default_manifest(KERNEL, self.KERNEL_REL)
                self.feed_kernel()
                if not first:
                    self.record(MC, "rpm/%s/earlier.rpm" % ARCH)
                    self.record("jetson-l4t-rt", "rpm/%s/other.rpm" % ARCH)
                self.merge()
                self.assertNotIn("rpm/%s" % self.KERNEL_REL, self.recorded())
                self.assertNotIn("rpm/%s/%s-36.5.2-r0.3.%s.rpm" % (ARCH, OOT, ARCH),
                                 self.recorded())
                self.assertIn(self.KERNEL_REL, self.listed())

    def test_a_first_merge_adopts_a_different_unclaimed_rpm(self):
        # A build directory whose earlier merges kept no record: the feed's
        # copy is the alternate tree's older build, rebuilt since under the
        # same name-version-release.
        self.build_trees()
        self.feed_kernel(epoch=2)
        self.merge()
        self.assert_feed_serves_the_alt_kernel()
        self.assertIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.assertIn(self.KERNEL_REL, self.listed())

    def test_a_first_merge_adopts_the_same_bytes_so_a_later_rebuild_refreshes(self):
        self.build_trees()
        self.feed_kernel()
        self.merge()
        self.assertIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.rewrite_alt_kernel()
        self.merge()
        self.assert_feed_serves_the_alt_kernel()

    def test_a_first_merge_adopts_only_once(self):
        # The record the first merge wrote ends adoption: a file that appears
        # in the feed afterwards is no copy of this multiconfig's.
        self.build_trees()
        self.merge()
        os.remove(os.path.join(self.feed, self.KERNEL_REL))
        self.feed_kernel(epoch=2)
        with open(os.path.join(self.deploy, "avocado-multikernel", "%s-copied.txt" % MC),
                  "w") as f:
            f.write("rpm/%s/earlier.rpm\n" % ARCH)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def adopting_marker(self):
        return os.path.join(self.deploy, "avocado-multikernel", "%s-adopting" % MC)

    def test_an_interrupted_first_merge_resumes_adopting(self):
        # It recorded one copy and stopped: the retry still adopts the rest.
        self.build_trees()
        os.makedirs(os.path.dirname(self.adopting_marker()), exist_ok=True)
        with open(os.path.join(self.deploy, "avocado-multikernel", "%s-copied.txt" % MC),
                  "w") as f:
            f.write("rpm/%s/earlier.rpm\n" % ARCH)
        open(self.adopting_marker(), "w").close()
        self.feed_kernel(epoch=2)
        self.merge()
        self.assert_feed_serves_the_alt_kernel()
        self.assertIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.assertFalse(os.path.exists(self.adopting_marker()))

    def test_a_failed_first_merge_keeps_adopting_for_its_retry(self):
        self.build_trees()
        self.default_manifest(KERNEL, self.KERNEL_REL)
        self.feed_kernel(epoch=2)
        self.assertNotEqual(self.merge(check=False).returncode, 0)
        self.assertTrue(os.path.exists(self.adopting_marker()))

    def test_a_first_merge_does_not_adopt_what_another_multiconfig_copied(self):
        self.build_trees()
        self.feed_kernel(epoch=2)
        self.record("jetson-l4t-rt", "rpm/%s" % self.KERNEL_REL)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)
        self.assertNotIn("rpm/%s" % self.KERNEL_REL, self.recorded())

    def test_a_first_merge_does_not_adopt_what_the_default_build_installed(self):
        self.build_trees()
        self.default_manifest(KERNEL, self.KERNEL_REL)
        dest = self.feed_kernel(epoch=2)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)
        self.assertEqual(rpms.read_rpm_header(dest)["epoch"], 2)
        self.assertNotIn("rpm/%s" % self.KERNEL_REL, self.recorded())

    def test_a_first_merge_does_not_adopt_what_another_default_recipe_installed(self):
        # The default kernel is another recipe that installed the same path.
        self.build_trees()
        self.default_manifest("linux-yocto", self.KERNEL_REL)
        dest = self.feed_kernel(epoch=2)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)
        self.assertEqual(rpms.read_rpm_header(dest)["epoch"], 2)
        self.assertNotIn("rpm/%s" % self.KERNEL_REL, self.recorded())

    def test_a_recorded_rpm_the_default_build_installed_is_not_refreshed(self):
        # The record lists it, but a default build owns the path now.
        self.build_trees()
        self.merge()
        self.default_manifest("linux-yocto", self.KERNEL_REL)
        self.rewrite_alt_kernel()
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def pulp_upload(self, alt, served=None):
        pulp = os.path.join(self.alt_base, "deploy", "pulp-uploads", "k.jsonl")
        os.makedirs(os.path.dirname(pulp), exist_ok=True)
        with open(pulp, "w") as f:
            f.write(alt)
        path = os.path.join(self.deploy, "pulp-uploads", "k.jsonl")
        if served is not None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(served)
        return path

    def test_a_rebuilt_pulp_upload_the_merge_copied_is_refreshed(self):
        self.build_trees()
        served = self.pulp_upload("one")
        self.merge()
        self.assertIn("pulp-uploads/k.jsonl", self.recorded())
        self.pulp_upload("two")
        result = self.merge()
        self.assertNotIn("WARNING", result.stderr)
        with open(served) as f:
            self.assertEqual(f.read(), "two")

    def test_a_rebuilt_pulp_upload_the_merge_does_not_own_warns_and_is_kept(self):
        # Another multiconfig's merge copied it, or (first merge) none did:
        # never refreshed, and the stale copy is named.
        for claimed in (True, False):
            with self.subTest(claimed=claimed):
                self.setUp()
                self.build_trees()
                served = self.pulp_upload("two", served="one")
                if claimed:
                    self.record("jetson-l4t-rt", "pulp-uploads/k.jsonl")
                result = self.merge()
                self.assertIn("WARNING: avocado-multikernel: skip (already present) "
                              "pulp-uploads/k.jsonl: it differs from the build of %s" % MC,
                              result.stderr)
                with open(served) as f:
                    self.assertEqual(f.read(), "one")
                self.assertNotIn("pulp-uploads/k.jsonl", self.recorded())

    def test_a_recipe_without_its_sstate_manifest_fails_the_merge(self):
        # The feed would be served without that recipe's RPMs.
        self.feed_trees()
        os.remove(os.path.join(self.alt_base, "sstate-control",
                               "manifest-%s-%s.package_write_rpm" % (ARCH, KERNEL)))
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no package_write_rpm manifest for '%s'" % KERNEL, result.stderr)
        with self.assertRaises(OSError):
            self.listed()
        with self.assertRaises(Fatal) as caught:
            self.feed_rpm_manifest()
        self.assertIn("no list of the RPMs its merge published", str(caught.exception))
        # Once the manifest is back the next merge publishes it.
        self.write_sstate_manifests()
        self.merge()
        self.assertIn("%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH),
                      self.listed())

    def test_a_recipe_whose_rpms_are_all_gone_fails_the_merge(self):
        # Its manifest is still there, so only the files say what is missing.
        for recipe in (KERNEL, OOT):
            with self.subTest(recipe=recipe):
                self.setUp()
                self.build_trees()
                for path in self.owned[recipe]:
                    os.remove(path)
                result = self.merge(check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("lists for '%s' are in" % recipe, result.stderr)
                with self.assertRaises(OSError):
                    self.listed()

    def test_a_recipe_missing_some_rpms_merges_the_rest(self):
        self.build_trees()
        gone, kept = self.owned[OOT]
        os.remove(gone)
        self.merge()
        self.assertIn(os.path.relpath(kept, self.alt_rpm), self.listed())
        self.assertNotIn(os.path.relpath(gone, self.alt_rpm), self.listed())

    def test_the_feed_scope_manifest_needs_the_merge_list(self):
        self.feed_trees()
        with self.assertRaises(Fatal) as caught:
            self.feed_rpm_manifest()
        self.assertIn("no list of the RPMs its merge published", str(caught.exception))

    def test_a_merge_that_fails_part_way_leaves_no_list(self):
        self.build_trees()
        self.merge()
        self.assertTrue(self.listed())
        # The second entry's copy fails after the first entry merged.
        os.remove(os.path.join(self.feed, ARCH,
                               "nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (L4T, ARCH)))
        os.chmod(os.path.join(self.feed, ARCH), 0o555)
        self.addCleanup(os.chmod, os.path.join(self.feed, ARCH), 0o755)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        with self.assertRaises(OSError):
            self.listed()

JETSON_MCS = (("jetson-l4t", "linux-noble-nvidia-tegra", "6.8.12-l4t"),
              ("jetson-rt", "linux-yocto-rt", "6.18.52-rt6-yocto-preempt-rt"),
              ("jetson-l4t-rt", "linux-noble-nvidia-tegra-rt", "6.8.12-l4t-rt"))
JETSON_MC_RECIPES = " ".join("%s:%s %s:%s" % (mc, kernel, mc, OOT)
                             for mc, kernel, _k in JETSON_MCS)


@unittest.skipUnless(shutil.which("bash"), "bash not installed")
class ThreeAlternatesTests(unittest.TestCase):
    """Jetson: three alternate multiconfigs each build nvidia-kernel-oot against
    their own kernel, beside the default multiconfig's. Its packages carry the
    kernel version in some names and not in others (nvidia-kernel-oot-base)."""

    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="avocado-multikernel-3-")
        self.addCleanup(shutil.rmtree, self.top, ignore_errors=True)
        self.deploy = os.path.join(self.top, "tmp", "deploy")
        self.feed = os.path.join(self.deploy, "rpm")
        os.makedirs(self.feed)

    def write_rpm(self, rpm_dir, name, version, release, buildtime=None):
        rel = "%s/%s-%s-%s.%s.rpm" % (ARCH, name, version, release, ARCH)
        path = os.path.join(rpm_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(rpm_bytes(name, version, release, ARCH, buildtime=buildtime))
        return path

    def pkgdata(self, tmp, recipe, packages):
        reverse = os.path.join(self.top, tmp, "pkgdata", "jetson", "runtime-reverse")
        os.makedirs(reverse, exist_ok=True)
        for name, pkgr in packages.items():
            with open(os.path.join(reverse, name), "w") as f:
                f.write("PN: %s\nPV: 39.2.1\nPKGV: 39.2.1\nPKGR: %s\nPKGSIZE:%s: 10\n"
                        % (recipe, pkgr, name))

    def trees(self, releases, same_file=False):
        """releases: the default's nvidia-kernel-oot release, then each
        alternate's. The same release in two trees is one NEVRA and one file
        path, as without a PR server; the alternate's copy then has another
        header (its build time), unless same_file."""
        default = releases[0]
        default_control = os.path.join(self.top, "tmp", "sstate-control")
        os.makedirs(default_control, exist_ok=True)
        with open(os.path.join(default_control, "manifest-%s-%s.package_write_rpm"
                               % (ARCH, OOT)), "w") as f:
            f.write("%s/%s/\n" % (self.feed, ARCH))
            for name in ("nvidia-kernel-oot-base", "nv-kernel-module-x-6.18.52"):
                f.write(self.write_rpm(self.feed, name, "39.2.1", default) + "\n")
        self.pkgdata("tmp", OOT, {"nvidia-kernel-oot-base": default,
                                  "nv-kernel-module-x-6.18.52": default})
        for i, ((mc, kernel, kver), release) in enumerate(zip(JETSON_MCS, releases[1:])):
            base = os.path.join(self.top, "tmp-%s" % mc)
            rpm_dir = os.path.join(base, "deploy", "rpm")
            owned = {
                kernel: [self.write_rpm(rpm_dir, "kernel-%s" % kver, "39.2.1", "r0")],
                OOT: [self.write_rpm(rpm_dir, "nvidia-kernel-oot-base", "39.2.1", release,
                                     buildtime=None if same_file else 1001 + i),
                      self.write_rpm(rpm_dir, "nv-kernel-module-x-%s" % kver, "39.2.1",
                                     release)],
            }
            control = os.path.join(base, "sstate-control")
            os.makedirs(control, exist_ok=True)
            for recipe, paths in owned.items():
                with open(os.path.join(control, "manifest-%s-%s.package_write_rpm"
                                       % (ARCH, recipe)), "w") as f:
                    f.write("%s/%s/\n" % (rpm_dir, ARCH))
                    f.writelines(path + "\n" for path in paths)
            self.pkgdata("tmp-%s" % mc, kernel, {"kernel-%s" % kver: "r0"})
            self.pkgdata("tmp-%s" % mc, OOT, {"nvidia-kernel-oot-base": release,
                                              "nv-kernel-module-x-%s" % kver: release})
        script = "\n".join([
            "set -e", "bbnote() { :; }", "bbwarn() { echo \"WARNING: $*\" >&2; }",
            "bbfatal() { echo \"ERROR: $*\" >&2; exit 1; }",
            'AVOCADO_MULTIKERNEL_MC_RECIPES="%s"' % JETSON_MC_RECIPES,
            'TOPDIR="%s"' % self.top, 'DEPLOY_DIR="%s"' % self.deploy,
            'SSTATE_MANIFESTS="%s"' % default_control,
            "do_multikernel_merge() {", merge_body(), "}", "do_multikernel_merge"])
        subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
        out = os.path.join(self.deploy, "avocado-cve", "avocado-rpm-manifest.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp = os.path.join(self.top, "tmp")
        report_rpm_manifest({
            "AVOCADO_CVE_SCOPE": "feed", "MACHINE": MACHINE, "DISTRO_VERSION": "2026.1",
            "TOPDIR": self.top, "TMPDIR": tmp, "DEPLOY_DIR": self.deploy,
            "DEPLOY_DIR_RPM": self.feed, "PKGDATA_DIR": os.path.join(tmp, "pkgdata", "jetson"),
            "AVOCADO_RPM_MANIFEST_FILE": out, "AVOCADO_MULTIKERNEL_MC_RECIPES": JETSON_MC_RECIPES,
        })
        with open(out) as f:
            doc = json.load(f)
        self.assertEqual(rpms.check_manifest(doc), [])
        # Each entry's digest is the header of the file the feed serves there.
        for p in doc["packages"]:
            served = rpms.read_rpm_header(os.path.join(self.feed, p["file"]))
            self.assertEqual((p["sha256header"], p["epoch"], p["release"]),
                             (served["sha256header"], served["epoch"], served["release"]))
        return doc

    @staticmethod
    def entries(doc, name):
        return [(p["release"], p["epoch"], p["file"]) for p in doc["packages"] if p["name"] == name]

    def test_one_nevra_built_differently_in_four_trees_fails_the_merge(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.trees(["r0.3"] * 4)
        self.assertIn("nvidia-kernel-oot-base-39.2.1-r0.3.%s.rpm have the same "
                      "name-version-release but differ" % ARCH, caught.exception.stderr)
        for mc, _kernel, _kver in JETSON_MCS:
            self.assertFalse(os.path.exists(rpms.merged_rpms_path(self.deploy, mc)))

    def test_one_nevra_two_alternates_built_differently_fails_the_first_merge(self):
        # No record yet, and the default built another release: the first
        # alternate copies its file, and the next one's differs from a copy
        # the first one's record now claims.
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.trees(["r0.2", "r0.3", "r0.3", "r0.3"])
        self.assertIn("nvidia-kernel-oot-base-39.2.1-r0.3.%s.rpm have the same "
                      "name-version-release but differ" % ARCH, caught.exception.stderr)

    def test_one_nevra_built_as_one_file_in_four_trees_is_listed_once(self):
        doc = self.trees(["r0.3"] * 4, same_file=True)
        self.assertEqual(self.entries(doc, "nvidia-kernel-oot-base"), [
            ("r0.3", None, "%s/nvidia-kernel-oot-base-39.2.1-r0.3.%s.rpm" % (ARCH, ARCH))])
        # Every published list names the default's file.
        for mc, _kernel, _kver in JETSON_MCS:
            self.assertIn("%s/nvidia-kernel-oot-base-39.2.1-r0.3.%s.rpm" % (ARCH, ARCH),
                          rpms.read_merged_rpms(rpms.merged_rpms_path(self.deploy, mc)))
        self.assertEqual(len(doc["packages"]), 1 + 4 + 3)

    def test_with_a_pr_server_each_tree_has_its_own_release_and_each_file_is_listed(self):
        doc = self.trees(["r0.6", "r0.7", "r0.8", "r0.9"])
        self.assertEqual(self.entries(doc, "nvidia-kernel-oot-base"), [
            (r, None, "%s/nvidia-kernel-oot-base-39.2.1-%s.%s.rpm" % (ARCH, r, ARCH))
            for r in ("r0.6", "r0.7", "r0.8", "r0.9")])
        # Four files, four headers: no digest repeats.
        digests = [p["sha256header"] for p in doc["packages"]]
        self.assertEqual(len(digests), len(set(digests)))
        on_disk = {os.path.relpath(os.path.join(root, f), self.feed)
                   for root, _dirs, files in os.walk(self.feed) for f in files}
        self.assertEqual({p["file"] for p in doc["packages"]}, on_disk)


class Data:
    def __init__(self, **values):
        self.values = values
        self.flags = {}
        self.tasks = []

    def getVar(self, name):
        return self.values.get(name)

    def appendVarFlag(self, var, flag, value):
        self.flags[(var, flag)] = self.flags.get((var, flag), "") + value

    def setVarFlag(self, var, flag, value):
        self.flags[(var, flag)] = value

class MergeOrderTests(unittest.TestCase):
    """The feed tasks wait for the merge whose list the RPM manifest reads."""

    def run_anonymous(self, **values):
        with open(REPORT_BB) as f:
            text = f.read()
        m = re.search(r"^python \(\) \{\n(.*?)^\}", text, re.M | re.S)
        d = Data(**values)

        def fatal(msg):
            raise Fatal(msg)
        bb = types.SimpleNamespace(fatal=fatal, build=types.SimpleNamespace(
            addtask=lambda task, before, after, d: d.tasks.append((task, before, after)),
            deltask=lambda task, d: d.tasks.append(("deleted", task))))
        ns = {}
        exec("def run(d, bb):\n" + textwrap.indent(textwrap.dedent(m.group(1)), "    "), ns)
        ns["run"](d, bb)
        return d

    def test_feed_scope_on_a_multi_kernel_machine_leaves_the_merge_to_the_feed_build(self):
        # The merge's mcdepends would bring every mcdepends of the multiconfig,
        # an add-on feed's do_build among them. do_rpm_manifest stops on a
        # missing list instead.
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_MULTIKERNEL_MC_RECIPES=MC_RECIPES,
                               AVOCADO_FEED_SBOM_TARGETS="avocado-distro")
        self.assertNotIn(("do_feed_sbom", "depends"), d.flags)
        self.assertFalse([k for k, v in d.flags.items() if "multikernel_merge" in v])
        self.assertIn(("deleted", "do_rm_work_all"), d.tasks)

    def test_a_single_kernel_feed_leaves_the_merge_alone(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_FEED_SBOM_TARGETS="avocado-distro")
        self.assertNotIn(("do_feed_sbom", "depends"), d.flags)

    def test_feed_scope_asks_for_every_recipe_level_spdx_task_of_the_feed_targets(self):
        # A recipe's documents link to its build dependencies' documents, and
        # sstate restores those only for a task that runs. The targets' graph
        # is read through a task that is never scheduled.
        for mc_recipes in ("", MC_RECIPES):
            with self.subTest(mc_recipes=mc_recipes):
                d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed",
                                       AVOCADO_MULTIKERNEL_MC_RECIPES=mc_recipes,
                                       AVOCADO_FEED_SBOM_TARGETS="avocado-distro extra-feed")
                self.assertEqual(d.flags[("do_feed_sbom", "recrdeptask")],
                                 " do_create_recipe_spdx")
                self.assertEqual(d.flags[("do_feed_sbom", "recideptask")], "do_feed_targets")
                self.assertEqual(d.flags[("do_feed_targets", "depends")].split(),
                                 ["avocado-distro:do_build", "extra-feed:do_build"])
                self.assertEqual(d.flags[("do_feed_targets", "noexec")], "1")
                self.assertIn(("do_feed_targets", None, None), d.tasks)
                # Through the SPDX tasks rm_work would schedule their recipes' rm_work.
                self.assertIn(("deleted", "do_rm_work_all"), d.tasks)

    def test_the_kernel_with_compiled_sources_brings_its_build_graph(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_FEED_SBOM_TARGETS="avocado-distro",
                               **{"PREFERRED_PROVIDER_virtual/kernel": "linux-yocto",
                                  "SPDX_INCLUDE_COMPILED_SOURCES:pn-linux-yocto": "1"})
        self.assertIn(("do_feed_builds", "do_feed_sbom", None), d.tasks)
        self.assertEqual(d.flags[("do_feed_builds", "depends")].split(),
                         ["virtual/kernel:do_create_spdx", "virtual/kernel:do_create_package_spdx"])
        self.assertEqual(d.flags[("do_feed_builds", "recrdeptask")],
                         " do_create_spdx do_create_package_spdx")
        self.assertEqual(d.flags[("do_feed_builds", "noexec")], "1")
        self.assertNotIn(("do_feed_builds", "mcdepends"), d.flags)
        self.assertNotIn(("do_feed_sbom", "mcdepends"), d.flags)

    def test_an_alternate_kernel_with_compiled_sources_brings_its_build_graph(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_FEED_SBOM_TARGETS="avocado-distro",
                               AVOCADO_MULTIKERNEL_MC_RECIPES=MC_RECIPES,
                               **{"PREFERRED_PROVIDER_virtual/kernel": "linux-yocto",
                                  "SPDX_INCLUDE_COMPILED_SOURCES:pn-%s" % KERNEL: "1"})
        # Its own documents come from the feed build: bitbake pools a
        # multiconfig's mcdepends, so no task here may carry any.
        self.assertFalse([k for k in d.flags if k[1] == "mcdepends"])
        # Its links to its build dependencies' builds resolve in the default
        # tree, so the default kernel's build graph comes instead.
        self.assertEqual(d.flags[("do_feed_builds", "depends")].split(),
                         ["virtual/kernel:do_create_spdx", "virtual/kernel:do_create_package_spdx"])

    def test_the_kernel_preferred_through_preferred_providers(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_FEED_SBOM_TARGETS="avocado-distro",
                               PREFERRED_PROVIDERS="virtual/bootloader:u-boot virtual/kernel:linux-yocto",
                               **{"SPDX_INCLUDE_COMPILED_SOURCES:pn-linux-yocto": "1"})
        self.assertEqual(d.flags[("do_feed_builds", "depends")].split(),
                         ["virtual/kernel:do_create_spdx", "virtual/kernel:do_create_package_spdx"])

    def test_no_kernel_with_compiled_sources_adds_no_build_task(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_FEED_SBOM_TARGETS="avocado-distro",
                               AVOCADO_MULTIKERNEL_MC_RECIPES=MC_RECIPES,
                               **{"PREFERRED_PROVIDER_virtual/kernel": "linux-yocto"})
        self.assertFalse([t for t in d.tasks if t[0] == "do_feed_builds"])
        self.assertFalse([f for f in d.flags if f[0] == "do_feed_builds"])

    def test_no_feed_target_asks_for_nothing_beyond_this_recipe(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="feed", AVOCADO_FEED_SBOM_TARGETS="",
                               **{"PREFERRED_PROVIDER_virtual/kernel": "linux-yocto",
                                  "SPDX_INCLUDE_COMPILED_SOURCES": "1"})
        self.assertNotIn(("do_feed_sbom", "depends"), d.flags)
        self.assertNotIn(("do_feed_sbom", "recrdeptask"), d.flags)
        self.assertFalse([t for t in d.tasks if t[0] in ("do_feed_targets", "do_feed_builds")])

    def test_image_scope_leaves_the_merge_alone(self):
        d = self.run_anonymous(AVOCADO_CVE_SCOPE="image", AVOCADO_CVE_IMAGE="x",
                               AVOCADO_MULTIKERNEL_MC_RECIPES=MC_RECIPES,
                               AVOCADO_FEED_SBOM_TARGETS="avocado-distro")
        self.assertNotIn(("do_feed_sbom", "depends"), d.flags)
        self.assertNotIn(("do_feed_sbom", "recrdeptask"), d.flags)
        self.assertEqual(d.tasks, [])

    def test_the_default_feed_targets_are_what_avocado_distro_builds(self):
        # Not avocado-distro itself, whose merge carries mcdepends
        # (test_feed_task_graph checks the list against its do_compile).
        with open(REPORT_BB) as f:
            self.assertRegex(f.read(), r'(?m)^AVOCADO_FEED_SBOM_TARGETS \?= "avocado-core '
                             r'avocado-stone avocado-pkg-extra avocado-pkg-sdk-all"$')

    def test_the_merge_waits_for_every_default_feed_target_compile_waits_for(self):
        # The merge reads what the default build installed; packaging that
        # ran alongside it could install a file it then adopts.
        with open(DISTRO_BB) as f:
            text = f.read()
        flags = dict(re.findall(r'(?m)^(do_\w+)\[depends\] \+= "(.*)"$', text))
        self.assertEqual(flags.get("do_multikernel_merge"), flags.get("do_compile"))
        self.assertEqual(flags["do_compile"], "${AVOCADO_DISTRO_FEED_TASKS}")

if __name__ == "__main__":
    unittest.main()
