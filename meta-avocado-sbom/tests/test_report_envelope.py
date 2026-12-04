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
    "summary",
    "counts",
    "builds",
    "packages",
    "machine",
}

REQUIRED_COUNTS = {
    "builds", "alternate_builds", "packaged_builds", "cves", "packaged_cves",
    "packages", "shared_package_builds", "package_collisions", "unscanned_builds",
    "no_cve_record_builds", "not_covered_builds", "cve_files", "stale_dropped",
    "cve_files_unreadable", "entries_unreadable", "pkgdata_unreadable",
    "unpatched_cves", "ignored_cves", "patched_cves", "unknown_status_cves",
    "unverified_compiled_source_cves",
}

SCHEMA = os.path.join(HERE, "..", "schema", "avocado-cve-report-v2.schema.json")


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

    def test_the_version_is_2(self):
        self.assertEqual(self.build()["version"], "2")

    def test_the_schema_requires_the_same_keys(self):
        # "machine" is optional there: a report built without one has none.
        with open(SCHEMA) as f:
            schema = json.load(f)
        self.assertEqual(set(schema["required"]), REQUIRED - {"machine"})
        self.assertEqual(set(schema["properties"]["counts"]["required"]), REQUIRED_COUNTS)


if __name__ == "__main__":
    unittest.main()
