#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0

"""The report's top-level keys, which its consumers read. A change that drops
or renames one fails here, not downstream.

  cd meta-avocado-sbom/tests && PYTHONPATH=../lib python3 -m unittest test_report_envelope
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from avocado_sbom.report import MANIFEST_SUFFIX, build_report  # noqa: E402

# Always present. "machine" is too when a machine is given, as the build does.
REQUIRED = {
    "version",
    "generated",
    "packages_digest",
    "status",
    "counts",
    "recipes",
    "packages",
    "unscanned_recipes",
    "no_cve_record_recipes",
    "alt_packages",
    "recipe_versions",
    "machine",
}

REQUIRED_COUNTS = {
    "recipes", "cves", "packaged_recipes", "packaged_cves", "packages",
    "cve_files", "stale_dropped", "unscanned_recipes", "cve_files_unreadable",
    "entries_unreadable", "pkgdata_unreadable", "package_collisions",
    "unpatched_cves", "ignored_cves", "patched_cves", "unknown_status_cves",
    "no_cve_record_recipes", "alt_recipes", "alt_cves", "unscanned_versions",
    "no_cve_record_versions", "unverified_compiled_source_cves",
}


class EnvelopeTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        self.pkgdata = os.path.join(root, "pkgdata")
        os.makedirs(os.path.join(self.pkgdata, "runtime-reverse"))
        with open(os.path.join(self.pkgdata, "runtime-reverse", "libssl3"), "w") as f:
            f.write("PN: openssl\nPV: 3.5.7\nPKGV: 3.5.7\nPKGR: r0\n")
        self.manifest = os.path.join(root, "image" + MANIFEST_SUFFIX)
        with open(self.manifest, "w") as f:
            json.dump({"package": [{"name": "openssl", "version": "3.5.7",
                                    "issue": [{"id": "CVE-2026-2",
                                               "status": "Unpatched"}]}]}, f)

    def build(self):
        return build_report([self.manifest], [self.pkgdata], machine="qemux86-64")[0]

    def test_every_required_key_is_present(self):
        missing = REQUIRED - set(self.build())
        self.assertFalse(missing, "report lost top-level key(s): %s" % sorted(missing))

    def test_every_required_count_is_present(self):
        missing = REQUIRED_COUNTS - set(self.build()["counts"])
        self.assertFalse(missing, "report lost count(s): %s" % sorted(missing))

    def test_the_version_is_1(self):
        self.assertEqual(self.build()["version"], "1")


if __name__ == "__main__":
    unittest.main()
