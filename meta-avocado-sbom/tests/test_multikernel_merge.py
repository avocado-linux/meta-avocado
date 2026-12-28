#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0

"""The RPM manifest lists exactly the alternate-kernel RPMs the merge published.

Runs avocado-multikernel.bbclass's do_multikernel_merge under bash, against a
fake pair of deploy trees, then builds the manifest from the list it wrote: with
rpms.build_manifest, and at feed scope with avocado-cve-report's own
do_rpm_manifest.

  python3 -m unittest discover -s meta-avocado-sbom/tests -p 'test_*.py'
"""

import itertools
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

BBCLASS = os.path.join(HERE, "..", "..", "meta-avocado", "classes",
                       "avocado-multikernel.bbclass")
REPORT_BB = os.path.join(HERE, "..", "recipes-avocado", "avocado-cve-report",
                         "avocado-cve-report.bb")
MC = "jetson-l4t"
ARCH = "armv8a"
L4T = "5.15.199-l4t-r36.5"
MACHINE = "avocado-jetson-orin-nx"
KERNEL = "linux-jammy-nvidia-tegra"
OOT = "nvidia-kernel-oot"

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
        self.sstate_manifests = os.path.join(self.top, "tmp", "sstate-control")
        self.alt_rpm = os.path.join(self.top, "tmp-%s" % MC, "deploy", "rpm")
        self.feed = os.path.join(self.deploy, "rpm")
        os.makedirs(self.feed)
        os.makedirs(self.sstate_manifests)

    def rpm(self, rpm_dir, name, version, release="r0.1", arch=ARCH):
        path = os.path.join(rpm_dir, arch, "%s-%s-%s.%s.rpm" % (name, version, release, arch))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(rpm_bytes(name, version, release, arch))

    def merge(self, spdx_dir="", check=True, prelude=""):
        # bitbake substitutes these datastore variables; plain shell variables
        # of the same names stand in for them.
        script = "\n".join([
            "set -e",
            "bbnote() { :; }",
            "bbwarn() { echo \"WARNING: $*\" >&2; }",
            "bbfatal() { echo \"ERROR: $*\" >&2; exit 1; }",
            prelude,
            'AVOCADO_MULTIKERNEL_MC_RECIPES="%s:linux-jammy-nvidia-tegra %s:nvidia-kernel-oot"'
            % (MC, MC),
            'TOPDIR="%s"' % self.top,
            'DEPLOY_DIR="%s"' % self.deploy,
            'SSTATE_MANIFESTS="%s"' % self.sstate_manifests,
            'DEPLOY_DIR_SPDX="%s"' % spdx_dir,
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

    def feed_rpm_manifest(self):
        out = os.path.join(self.deploy, "avocado-cve", "avocado-rpm-manifest.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        tmp = os.path.join(self.top, "tmp")
        report_rpm_manifest({
            "AVOCADO_CVE_SCOPE": "feed", "MACHINE": MACHINE, "DISTRO_VERSION": "2024.1",
            "TOPDIR": self.top, "TMPDIR": tmp, "DEPLOY_DIR": self.deploy,
            "DEPLOY_DIR_RPM": self.feed,
            "PKGDATA_DIR": os.path.join(tmp, "pkgdata", "jetson"),
            "AVOCADO_RPM_MANIFEST_FILE": out,
            "AVOCADO_CVE_REPORT_FILE": self.report_file(),
            "AVOCADO_MULTIKERNEL_MC_RECIPES":
                "%s:linux-jammy-nvidia-tegra %s:nvidia-kernel-oot" % (MC, MC),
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

    def feed_trees(self):
        self.build_alt_tree()
        self.rpm(self.feed, "base-files", "3.0.14")
        self.pkgdata("tmp", "base-files", {"base-files": ("3.0.14", "r0.1")})
        alt = "tmp-%s" % MC
        self.pkgdata(alt, "linux-jammy-nvidia-tegra",
                     {"kernel-%s" % L4T: ("5.15.199+git0+abc", "r0.1")})
        self.pkgdata(alt, "nvidia-kernel-oot",
                     {"nv-kernel-module-nvidia-%s" % L4T: ("36.5.2", "r0.3"),
                      "nvidia-kernel-oot": ("36.5.2", "r0.3")})
        # Built in the alternate tree, not one of its feed recipes.
        self.pkgdata(alt, "base-files", {"base-files": ("3.0.14", "r0.1")})

    def test_the_feed_scope_manifest_lists_what_the_merge_published(self):
        self.feed_trees()
        self.merge()
        published = self.listed()
        shutil.rmtree(self.alt_rpm)
        doc = self.feed_rpm_manifest()
        self.assertEqual(self.listed(), published)
        self.assertEqual(sorted((p["name"], p["file"]) for p in doc["packages"]), [
            ("base-files", "%s/base-files-3.0.14-r0.1.%s.rpm" % (ARCH, ARCH)),
            ("kernel-%s" % L4T,
             "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH)),
            ("nv-kernel-module-nvidia-%s" % L4T,
             "%s/nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (ARCH, L4T, ARCH)),
        ])

    def test_a_feed_package_without_its_rpm_fails_naming_its_recipe(self):
        # A completed feed must hold the release named by pkgdata.
        self.feed_trees()
        self.rpm(self.feed, "avocado-img-bootfiles", "2024.1", "r0.1")
        self.pkgdata("tmp", "avocado-img-bootfiles", {"avocado-img-bootfiles": ("2024.1", "r0.2")})
        self.merge()
        report = self.report_file(write=True)
        with self.assertRaises(Fatal) as caught:
            self.feed_rpm_manifest()
        self.assertIn("pkgdata names a release of 1 package(s) whose RPM is not under %s"
                      % self.feed, str(caught.exception))
        self.assertIn("Recipes: avocado-img-bootfiles.", str(caught.exception))
        # The report this run wrote describes another build than the feed's,
        # so it goes too.
        self.assertFalse(os.path.exists(report))
        self.assertIn("The CVE report is removed with it: build the feed first",
                      str(caught.exception))
        # Written, it is listed, and the report stays.
        self.rpm(self.feed, "avocado-img-bootfiles", "2024.1", "r0.2")
        self.report_file(write=True)
        self.assertIn(("avocado-img-bootfiles", "r0.2"),
                      [(p["name"], p["release"]) for p in self.feed_rpm_manifest()["packages"]])
        self.assertTrue(os.path.exists(report))

    def test_the_feed_scope_manifest_needs_the_merge_list(self):
        self.feed_trees()
        report = self.report_file(write=True)
        with self.assertRaises(Fatal) as caught:
            self.feed_rpm_manifest()
        self.assertIn("has no usable list of the RPMs its merge published", str(caught.exception))
        self.assertFalse(os.path.exists(report))

    def test_the_feed_scope_manifest_rejects_an_empty_or_unreadable_list(self):
        self.feed_trees()
        self.merge()
        path = rpms.merged_rpms_path(self.deploy, MC)
        for content in (b"", b"\xff\n"):
            with self.subTest(content=content):
                report = self.report_file(write=True)
                with open(path, "wb") as f:
                    f.write(content)
                with self.assertRaisesRegex(Fatal, "has no usable list of the RPMs"):
                    self.feed_rpm_manifest()
                self.assertFalse(os.path.exists(report))

    def build_alt_tree(self):
        self.rpm(self.alt_rpm, "kernel-%s" % L4T, "5.15.199+git0+abc")
        self.rpm(self.alt_rpm, "nv-kernel-module-nvidia-%s" % L4T, "36.5.2", "r0.3")
        # Unversioned names: built in the alt tree, never merged.
        self.rpm(self.alt_rpm, "nvidia-kernel-oot", "36.5.2", "r0.3")
        self.rpm(self.alt_rpm, "base-files", "3.0.14")
        self.alt_manifest(KERNEL, self.KERNEL_REL)
        self.alt_manifest(OOT, self.OOT_REL, "%s/nvidia-kernel-oot-36.5.2-r0.3.%s.rpm" % (ARCH, ARCH))

    def alt_manifest(self, recipe, *rels):
        """What the alternate tree's do_package_write_rpm installed: the
        directory it created, then each RPM."""
        control = os.path.join(self.top, "tmp-%s" % MC, "sstate-control")
        os.makedirs(control, exist_ok=True)
        path = os.path.join(control, "manifest-%s-%s.package_write_rpm" % (ARCH, recipe))
        with open(path, "w") as f:
            f.write("%s/%s/\n" % (self.alt_rpm, ARCH))
            f.writelines(os.path.join(self.alt_rpm, rel) + "\n" for rel in rels)
        return path

    def test_a_recipe_with_no_rpm_for_the_alt_kernel_fails_the_merge(self):
        for recipe, rel in ((KERNEL, self.KERNEL_REL), (OOT, self.OOT_REL)):
            with self.subTest(recipe=recipe):
                self.setUp()
                self.build_alt_tree()
                # Not the recipe's own, but the kernel version still derives from it.
                self.rpm(self.alt_rpm, "kernel-%s-other" % L4T, "1.0")
                os.remove(os.path.join(self.alt_rpm, rel))
                result = self.merge(check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("'%s' has no RPM for kernel 5.15.199 in" % recipe, result.stderr)
                with self.assertRaises(OSError):
                    self.listed()

    def test_a_recipe_without_its_sstate_manifest_fails_the_merge(self):
        self.build_alt_tree()
        os.remove(self.alt_manifest(OOT))
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no package_write_rpm manifest for '%s'" % OOT, result.stderr)
        with self.assertRaises(OSError):
            self.listed()

    def test_the_list_is_what_the_feed_received(self):
        self.build_alt_tree()
        self.merge()
        on_disk = {os.path.relpath(os.path.join(root, f), self.feed)
                   for root, _dirs, files in os.walk(self.feed) for f in files}
        self.assertEqual(self.listed(), on_disk)
        self.assertEqual(self.listed(), {
            "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH),
            "%s/nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (ARCH, L4T, ARCH),
        })

    def test_a_file_already_in_the_feed_is_still_listed(self):
        self.build_alt_tree()
        self.merge()
        self.merge()
        self.assertEqual(len(self.listed()), 2)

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

    def test_a_different_file_at_a_path_the_feed_holds_fails_the_merge(self):
        # Another build under one name-version-release: serving the feed's
        # copy would install the wrong kernel's packages. This multiconfig's
        # merges have a record, and it does not name the file.
        self.build_alt_tree()
        self.record(MC, "rpm/%s/earlier.rpm" % ARCH)
        rel = "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH)
        os.makedirs(os.path.dirname(os.path.join(self.feed, rel)), exist_ok=True)
        with open(os.path.join(self.feed, rel), "wb") as f:
            f.write(rpm_bytes("kernel-%s" % L4T, "5.15.199+git0+abc", "r0.1", ARCH, epoch=1))
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR: avocado-multikernel: %s and %s have the same "
                      "name-version-release but differ"
                      % (os.path.join(self.alt_rpm, rel), os.path.join(self.feed, rel)),
                      result.stderr)
        with self.assertRaises(OSError):
            self.listed()

    OOT_REL = "%s/nv-kernel-module-nvidia-%s-36.5.2-r0.3.%s.rpm" % (ARCH, L4T, ARCH)
    KERNEL_REL = "%s/kernel-%s-5.15.199+git0+abc-r0.1.%s.rpm" % (ARCH, L4T, ARCH)

    def rewrite_alt_kernel(self):
        # Same name-version-release, new bytes: a rebuild without a PR bump.
        with open(os.path.join(self.alt_rpm, self.KERNEL_REL), "wb") as f:
            f.write(rpm_bytes("kernel-%s" % L4T, "5.15.199+git0+abc", "r0.1", ARCH, epoch=1))

    def default_manifest(self):
        # A different default recipe can own this RPM path.
        path = os.path.join(self.sstate_manifests, "manifest-armv8a-linux-yocto.package_write_rpm")
        with open(path, "w") as f:
            f.write(os.path.join(self.feed, self.KERNEL_REL) + "\n")

    def adopting_marker(self):
        return os.path.join(self.deploy, "avocado-multikernel", "%s-adopting" % MC)

    def test_an_interrupted_first_merge_resumes_adopting(self):
        self.build_alt_tree()
        self.record(MC, "rpm/%s/earlier.rpm" % ARCH)
        with open(self.adopting_marker(), "w"):
            pass
        self.rpm(self.feed, "kernel-%s" % L4T, "5.15.199+git0+abc")
        self.rewrite_alt_kernel()
        self.merge()
        self.assertEqual(rpms.read_rpm_header(os.path.join(self.feed, self.KERNEL_REL))["epoch"], 1)
        self.assertIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.assertFalse(os.path.exists(self.adopting_marker()))

    def test_a_failed_first_merge_keeps_adopting_and_preserves_a_default_rpm(self):
        self.build_alt_tree()
        self.rpm(self.feed, "kernel-%s" % L4T, "5.15.199+git0+abc")
        self.default_manifest()
        self.rewrite_alt_kernel()
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)
        self.assertTrue(os.path.exists(self.adopting_marker()))
        self.assertNotIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.assertIsNone(rpms.read_rpm_header(os.path.join(self.feed, self.KERNEL_REL))["epoch"])
        with self.assertRaises(OSError):
            self.listed()

    def test_a_recorded_rpm_the_default_build_now_owns_is_not_refreshed(self):
        self.build_alt_tree()
        self.merge()
        self.default_manifest()
        self.rewrite_alt_kernel()
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def test_a_rebuilt_rpm_the_merge_copied_is_refreshed(self):
        self.build_alt_tree()
        self.merge()
        self.rewrite_alt_kernel()
        self.merge()
        with open(os.path.join(self.alt_rpm, self.KERNEL_REL), "rb") as a, \
                open(os.path.join(self.feed, self.KERNEL_REL), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertIn(self.KERNEL_REL, self.listed())

    def test_an_rpm_another_multiconfig_also_copied_is_not_refreshed(self):
        self.build_alt_tree()
        self.merge()
        with open(os.path.join(self.deploy, "avocado-multikernel",
                               "jetson-l4t-rt-copied.txt"), "w") as f:
            f.write("rpm/%s\n" % self.KERNEL_REL)
        self.rewrite_alt_kernel()
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def test_bytes_another_multiconfig_copied_are_shared_and_not_refreshed(self):
        # Another multiconfig's merge put these exact bytes in the feed first;
        # they are published for this one too.
        self.build_alt_tree()
        dest = os.path.join(self.feed, self.KERNEL_REL)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(os.path.join(self.alt_rpm, self.KERNEL_REL), dest)
        ledger = os.path.join(self.deploy, "avocado-multikernel")
        os.makedirs(ledger, exist_ok=True)
        with open(os.path.join(ledger, "jetson-l4t-rt-copied.txt"), "w") as f:
            f.write("rpm/%s\n" % self.KERNEL_REL)
        self.merge()
        with open(os.path.join(ledger, "%s-copied.txt" % MC)) as f:
            self.assertIn("rpm/%s" % self.KERNEL_REL, f.read().split())
        self.rewrite_alt_kernel()
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def test_a_default_build_file_with_the_same_bytes_is_not_claimed(self):
        # After the first merge: this multiconfig has a record that does not
        # list it, and another multiconfig's record does not either.
        self.build_alt_tree()
        dest = os.path.join(self.feed, self.KERNEL_REL)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(os.path.join(self.alt_rpm, self.KERNEL_REL), dest)
        self.record(MC, "rpm/%s/earlier.rpm" % ARCH)
        self.record("jetson-l4t-rt", "rpm/%s/other.rpm" % ARCH)
        self.merge()
        self.assertNotIn("rpm/%s" % self.KERNEL_REL, self.recorded())

    def test_a_first_merge_adopts_a_different_unclaimed_rpm(self):
        # A build directory whose earlier merges kept no record: the feed's
        # copy is the alternate tree's older build, rebuilt since under the
        # same name-version-release.
        self.build_alt_tree()
        dest = os.path.join(self.feed, self.KERNEL_REL)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(rpm_bytes("kernel-%s" % L4T, "5.15.199+git0+abc", "r0.1", ARCH, epoch=1))
        self.merge()
        with open(os.path.join(self.alt_rpm, self.KERNEL_REL), "rb") as a, \
                open(dest, "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.assertIn(self.KERNEL_REL, self.listed())

    def test_a_first_merge_adopts_the_same_bytes_so_a_later_rebuild_refreshes(self):
        self.build_alt_tree()
        dest = os.path.join(self.feed, self.KERNEL_REL)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(os.path.join(self.alt_rpm, self.KERNEL_REL), dest)
        self.merge()
        self.assertIn("rpm/%s" % self.KERNEL_REL, self.recorded())
        self.rewrite_alt_kernel()
        self.merge()
        with open(os.path.join(self.alt_rpm, self.KERNEL_REL), "rb") as a, \
                open(dest, "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_a_first_merge_adopts_only_once(self):
        # The record the first merge wrote ends adoption: a file that appears
        # in the feed afterwards is no copy of this multiconfig's.
        self.build_alt_tree()
        self.merge()
        os.remove(os.path.join(self.feed, self.KERNEL_REL))
        with open(os.path.join(self.feed, self.KERNEL_REL), "wb") as f:
            f.write(rpm_bytes("kernel-%s" % L4T, "5.15.199+git0+abc", "r0.1", ARCH, epoch=2))
        with open(os.path.join(self.deploy, "avocado-multikernel", "%s-copied.txt" % MC),
                  "w") as f:
            f.write("rpm/%s/earlier.rpm\n" % ARCH)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)

    def test_a_first_merge_does_not_adopt_what_another_multiconfig_copied(self):
        self.build_alt_tree()
        dest = os.path.join(self.feed, self.KERNEL_REL)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(rpm_bytes("kernel-%s" % L4T, "5.15.199+git0+abc", "r0.1", ARCH, epoch=1))
        self.record("jetson-l4t-rt", "rpm/%s" % self.KERNEL_REL)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("have the same name-version-release but differ", result.stderr)
        self.assertNotIn("rpm/%s" % self.KERNEL_REL, self.recorded())

    def test_a_rebuilt_pulp_upload_the_merge_copied_is_refreshed(self):
        self.build_alt_tree()
        pulp = os.path.join(self.top, "tmp-%s" % MC, "deploy", "pulp-uploads", "k.bin")
        os.makedirs(os.path.dirname(pulp))
        with open(pulp, "w") as f:
            f.write("one")
        self.merge()
        with open(pulp, "w") as f:
            f.write("two")
        self.merge()
        with open(os.path.join(self.deploy, "pulp-uploads", "k.bin")) as f:
            self.assertEqual(f.read(), "two")

    def test_a_rebuilt_pulp_upload_the_merge_does_not_own_warns_and_is_kept(self):
        # Another multiconfig's merge copied it, or (first merge) none did:
        # never refreshed, and the stale copy is named.
        for claimed in (True, False):
            with self.subTest(claimed=claimed):
                self.setUp()
                self.build_alt_tree()
                pulp = os.path.join(self.top, "tmp-%s" % MC, "deploy", "pulp-uploads", "k.bin")
                os.makedirs(os.path.dirname(pulp))
                with open(pulp, "w") as f:
                    f.write("two")
                served = os.path.join(self.deploy, "pulp-uploads", "k.bin")
                os.makedirs(os.path.dirname(served))
                with open(served, "w") as f:
                    f.write("one")
                if claimed:
                    self.record("jetson-l4t-rt", "pulp-uploads/k.bin")
                result = self.merge()
                self.assertIn("WARNING: avocado-multikernel: skip (already present) "
                              "pulp-uploads/k.bin: it differs from the build of %s" % MC,
                              result.stderr)
                with open(served) as f:
                    self.assertEqual(f.read(), "one")
                self.assertNotIn("pulp-uploads/k.bin", self.recorded())

    def test_a_merge_with_no_alt_kernel_fails_and_leaves_no_list(self):
        self.build_alt_tree()
        self.merge()
        shutil.rmtree(self.alt_rpm)
        self.rpm(self.alt_rpm, "base-files", "3.0.14")
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not derive a kernel version", result.stderr)
        with self.assertRaises(OSError):
            self.listed()

    def test_a_failed_rpm_directory_walk_leaves_no_list(self):
        self.build_alt_tree()
        self.merge()
        unreadable = os.path.join(self.alt_rpm, ARCH, "unreadable")
        os.mkdir(unreadable)
        os.chmod(unreadable, 0)
        self.addCleanup(os.chmod, unreadable, 0o755)
        result = self.merge(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Permission denied", result.stderr)
        with self.assertRaises(OSError):
            self.listed()

    def test_the_alt_kernels_spdx_documents_land_under_the_mc(self):
        self.build_alt_tree()
        spdx_dir = os.path.join(self.deploy, "spdx", "3.0.1")
        alt_spdx = os.path.join(self.top, "tmp-%s" % MC, "deploy", "spdx", "3.0.1")
        docs = {
            "armv8a/recipes/recipe-nvidia-kernel-oot.spdx.json": "nvidia-kernel-oot",
            "armv8a/packages/package-kernel.spdx.json": "linux-jammy-nvidia-tegra",
            "armv8a/recipes/recipe-base-files.spdx.json": "base-files",
        }
        for rel, pn in docs.items():
            path = os.path.join(alt_spdx, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write('{"@id": "http://spdx.org/spdxdocs/%s-0123abcd-0000"}' % pn)
        self.merge(spdx_dir=spdx_dir)
        merged = {os.path.relpath(os.path.join(root, f), os.path.join(spdx_dir, MC))
                  for root, _dirs, files in os.walk(os.path.join(spdx_dir, MC))
                  for f in files}
        self.assertEqual(merged, {
            "armv8a/recipes/recipe-nvidia-kernel-oot.spdx.json",
            "armv8a/packages/package-kernel.spdx.json",
        })

    def test_a_merge_that_fails_part_way_leaves_no_list(self):
        # A failed SPDX copy, in the first entry (before any RPM merge) or the
        # second (after the first entry for the same multiconfig merged its
        # RPMs), on top of a list a previous merge left. The copy fails either
        # creating its directory or copying the document.
        for failing, mode in itertools.product(
                ("linux-jammy-nvidia-tegra", "nvidia-kernel-oot"), ("mkdir", "cp")):
            with self.subTest(failing=failing, mode=mode):
                self.setUp()
                self.build_alt_tree()
                self.merge()
                self.assertTrue(self.listed())
                spdx_dir = os.path.join(self.deploy, "spdx", "3.0.1")
                alt_spdx = os.path.join(self.top, "tmp-%s" % MC, "deploy", "spdx", "3.0.1")
                for recipe in ("linux-jammy-nvidia-tegra", "nvidia-kernel-oot"):
                    doc = os.path.join(alt_spdx, recipe, "recipe-%s.spdx.json" % recipe)
                    os.makedirs(os.path.dirname(doc))
                    with open(doc, "w") as f:
                        f.write('{"@id": "http://spdx.org/spdxdocs/%s-0123abcd-0000"}' % recipe)
                prelude = ""
                if mode == "mkdir":
                    # A file where the copy needs a directory: mkdir -p fails.
                    os.makedirs(os.path.join(spdx_dir, MC))
                    with open(os.path.join(spdx_dir, MC, failing), "w") as f:
                        f.write("")
                else:
                    prelude = ('cp() { case "$*" in *recipe-%s.spdx.json*) return 1;; esac; '
                               'command cp "$@"; }' % failing)
                result = self.merge(spdx_dir=spdx_dir, check=False, prelude=prelude)
                self.assertNotEqual(result.returncode, 0)
                with self.assertRaises(OSError):
                    self.listed()

                # The first entry's documents were copied only when the
                # failure came in the second entry.
                first = os.path.join(spdx_dir, MC, "linux-jammy-nvidia-tegra",
                                     "recipe-linux-jammy-nvidia-tegra.spdx.json")
                self.assertEqual(os.path.exists(first), failing == "nvidia-kernel-oot")

    def test_the_manifest_leaves_out_what_the_merge_did_not_publish(self):
        self.build_alt_tree()
        self.rpm(self.feed, "kernel-6.6", "6.6.111", "r0.1")
        self.merge()

        def pkgdata(names):
            return {n: {"recipe": "x", "version": v, "origin": "x"}
                    for n, v in names.items()}

        alt = pkgdata({
            "kernel-%s" % L4T: "5.15.199-git0-abc-r0.1",
            "nv-kernel-module-nvidia-%s" % L4T: "36.5.2-r0.3",
            "nvidia-kernel-oot": "36.5.2-r0.3",
            "base-files": "3.0.14-r0.1",
        })
        doc = rpms.build_manifest(
            [(pkgdata({"kernel-6.6": "6.6.111-r0.1"}), self.feed),
             (alt, self.feed, self.listed())],
            machine="avocado-test")
        self.assertEqual(sorted(p["name"] for p in doc["packages"]),
                         ["kernel-%s" % L4T, "kernel-6.6",
                          "nv-kernel-module-nvidia-%s" % L4T])
        self.assertEqual(rpms.check_manifest(doc), [])

if __name__ == "__main__":
    unittest.main()
