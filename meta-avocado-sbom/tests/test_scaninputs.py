#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0

"""The database commits written beside the report, and the boot chain
recipes an image scan did not cover.

  cd meta-avocado-sbom/tests && PYTHONPATH=../lib python3 -m unittest test_scaninputs
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from avocado_sbom import scaninputs  # noqa: E402


def git(*args, cwd):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


class RevisionsTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def checkout(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(path)
        git("init", "-q", cwd=path)
        with open(os.path.join(path, "f"), "w") as f:
            f.write(name)
        git("add", "f", cwd=path)
        git("commit", "-q", "-m", name, cwd=path)
        return git("rev-parse", "HEAD", cwd=path)

    def test_each_database_is_read_at_its_head(self):
        nvd = self.checkout("nvd-fkie")
        cvelist = self.checkout("cvelist")
        self.assertEqual(scaninputs.revisions(self.root),
                         {"nvd-fkie": nvd, "cvelist": cvelist})

    def test_the_names_are_the_database_recipes(self):
        for recipe, name in (("sbom-cve-check-update-nvd-native_2026.09.12-000023.bb", "nvd-fkie"),
                             ("sbom-cve-check-update-cvelist-native_2026-09-12.bb", "cvelist")):
            with open(os.path.join(HERE, "..", "recipes-devtools", "sbom-cve-check", recipe)) as f:
                self.assertIn('SBOM_CVE_CHECK_DB_NAME = "%s"' % name, f.read())
        self.assertEqual(set(scaninputs.DATABASES), {"nvd-fkie", "cvelist"})

    def test_a_non_git_checkout_is_unknown_with_the_reason(self):
        self.checkout("nvd-fkie")
        os.makedirs(os.path.join(self.root, "cvelist"))
        revs = scaninputs.revisions(self.root)
        self.assertIsNone(revs["cvelist"])
        self.assertRegex(revs["nvd-fkie"], r"^[0-9a-f]{40}$")
        self.assertEqual(set(revs["unknown"]), {"cvelist"})
        self.assertIn("is not a git checkout", revs["unknown"]["cvelist"])

    def test_a_missing_checkout_is_unknown_never_guessed(self):
        # A fresh TMPDIR with the scan restored from sstate, had the report
        # not depended on the checkouts.
        db = os.path.join(self.root, "none")
        revs = scaninputs.revisions(db)
        self.assertEqual({k: revs[k] for k in scaninputs.DATABASES},
                         {"nvd-fkie": None, "cvelist": None})
        self.assertEqual(revs["unknown"], {
            "nvd-fkie": "no checkout at %s" % os.path.join(db, "nvd-fkie"),
            "cvelist": "no checkout at %s" % os.path.join(db, "cvelist")})

    def test_no_unknown_key_when_every_revision_is_read(self):
        self.checkout("nvd-fkie")
        self.checkout("cvelist")
        self.assertNotIn("unknown", scaninputs.revisions(self.root))

    def test_the_report_depends_on_both_checkouts(self):
        # So they exist, at the scan's revision, when the report reads them,
        # even with the scan restored from sstate.
        with open(os.path.join(HERE, "..", "recipes-avocado", "avocado-cve-report",
                               "avocado-cve-report.bb")) as f:
            text = f.read()
        m = re.search(r'(?ms)^do_cve_report\[depends\] \+= "(.*?)"$', text)
        self.assertTrue(m)
        self.assertEqual(sorted(m.group(1).replace("\\", " ").split()), [
            "sbom-cve-check-update-cvelist-native:do_patch",
            "sbom-cve-check-update-nvd-native:do_patch"])


class BootChainTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def manifest(self, *names):
        path = os.path.join(self.root, "%d.json" % len(os.listdir(self.root)))
        with open(path, "w") as f:
            json.dump({"package": [{"name": n, "version": "1", "issue": []}
                                   for n in names]}, f)
        return path

    def test_names_what_no_manifest_scanned_in_order_once(self):
        m = self.manifest("openssl", "u-boot")
        self.assertEqual(
            scaninputs.uncovered_boot_chain([m], ["optee-os", "u-boot", "tf-a", "optee-os"]),
            ["optee-os", "tf-a"])

    def test_an_unreadable_manifest_covers_nothing(self):
        bad = os.path.join(self.root, "bad.json")
        with open(bad, "w") as f:
            f.write("{")
        self.assertEqual(scaninputs.uncovered_boot_chain([bad], ["u-boot"]), ["u-boot"])

    def write(self, name, doc):
        path = os.path.join(self.root, name)
        with open(path, "w") as f:
            json.dump(doc, f)
        return path

    def test_malformed_documents_are_skipped_as_the_report_skips_them(self):
        good = self.manifest("u-boot")
        bad = [
            self.write("list.json", []),
            self.write("string.json", "x"),
            self.write("no-list.json", {"package": {"name": "optee-os"}}),
            self.write("non-object-entry.json",
                       {"package": [{"name": "optee-os", "version": "1"}, "x"]}),
        ]
        self.assertEqual(
            scaninputs.uncovered_boot_chain([good] + bad, ["u-boot", "optee-os"]),
            ["optee-os"])

    def test_malformed_entries_are_skipped_as_the_report_skips_them(self):
        path = self.write("entries.json", {"package": [
            {"name": ["u-boot"], "version": "1", "issue": []},
            {"name": "", "version": "1", "issue": []},
            {"name": "optee-os", "version": 1, "issue": []},
            {"name": "tf-a", "version": "1", "issue": []},
            {"name": "trusted-firmware-m", "version": "1"},
            {"name": "imx-boot", "version": "1", "issue": [{"id": ""}]},
        ]})
        self.assertEqual(
            scaninputs.uncovered_boot_chain(
                [path], ["u-boot", "optee-os", "tf-a", "trusted-firmware-m", "imx-boot"]),
            ["u-boot", "optee-os", "trusted-firmware-m", "imx-boot"])

    def test_agrees_with_the_report_reader(self):
        from avocado_sbom import report
        paths = [self.manifest("u-boot"), self.write("list.json", []),
                 self.write("e.json", {"package": [{"name": "tf-a", "version": 2},
                                                   {"name": "optee-os", "version": "1",
                                                    "issue": []},
                                                   {"name": "imx-boot", "version": "1"}]})]
        _, coverage = report.read_cve_data(paths, {}, report.Stats())
        self.assertEqual(scaninputs.manifest_recipes(paths), coverage.seen)
        self.assertEqual(coverage.seen, {"u-boot", "optee-os"})

    def test_nothing_listed_nothing_named(self):
        self.assertEqual(scaninputs.uncovered_boot_chain([self.manifest("u-boot")], []), [])


if __name__ == "__main__":
    unittest.main()
