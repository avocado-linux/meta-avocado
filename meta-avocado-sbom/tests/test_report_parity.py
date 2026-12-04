#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0

"""Prove the report fields a consumer binds package verdicts on: alt_versions
with recipe_version, no_cve_record_recipes, and the CVE_STATUS detail of an
Ignored CVE, each from a build tree and from a previous report.

  python3 -m unittest discover -s meta-avocado-sbom/tests -p 'test_*.py'
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import binding_rules  # noqa: E402
from avocado_sbom import feedsbom, report  # noqa: E402
from avocado_sbom.report import (  # noqa: E402
    MANIFEST_SUFFIX,
    REPORT_STATUSES,
    build_report,
    build_report_from_anchor,
    write_report,
)

DEFAULT = "6.12.87+git"
ALT = "6.6.78+git"

def issue(cve, status="Unpatched", **extra):
    item = {"id": cve, "status": status, "summary": "s " + cve,
            "description": "d " + cve, "scorev3": "7.5", "link": "l"}
    item.update(extra)
    return item

def entry(name, version, *issues):
    return {"name": name, "version": version, "issue": list(issues)}

def round_trip(doc, root):
    path = os.path.join(root, "anchor.json")
    write_report(doc, path)
    with open(path) as f:
        return json.load(f)

def as_bytes(doc, root):
    doc = dict(doc, generated="2000-01-01T00:00:00Z")
    path = os.path.join(root, "bytes.json")
    write_report(doc, path)
    with open(path, "rb") as f:
        data = f.read()
    os.unlink(path)
    return data

class Tree:
    """A multi-kernel build: the default multiconfig's pkgdata and one
    alternate multiconfig's, the second kernel at another version."""

    def __init__(self, root):
        self.root = root
        self.machine = os.path.join(root, "tmp", "pkgdata", "raspberrypi5")
        self.alt = os.path.join(root, "tmp-raspberrypi-6_6", "pkgdata", "raspberrypi5")
        for d in (self.machine, self.alt):
            os.makedirs(os.path.join(d, "runtime-reverse"))

    def pkg(self, name, recipe, pv, pkgv=None, alt=False):
        base = self.alt if alt else self.machine
        with open(os.path.join(base, "runtime-reverse", name), "w") as f:
            f.write("PN: %s\nPV: %s\nPKGV: %s\nPKGR: r0\n" % (recipe, pv, pkgv or pv))

    def manifest(self, name, entries):
        path = os.path.join(self.root, name + MANIFEST_SUFFIX)
        with open(path, "w") as f:
            json.dump({"package": entries}, f)
        return path

    def kernels(self):
        for alt, pv in ((False, DEFAULT), (True, ALT)):
            short = pv.split("+")[0]
            # kernel.bbclass never puts the version in these names, so both
            # multiconfigs package them; the default's copy wins.
            self.pkg("kernel", "linux-raspberrypi", pv, alt=alt)
            self.pkg("kernel-dev", "linux-raspberrypi", pv, alt=alt)
            self.pkg("kernel-image-image-%s" % short, "linux-raspberrypi", pv, alt=alt)
            self.pkg("kernel-module-foo-%s" % short, "linux-raspberrypi", pv, alt=alt)
            self.pkg("kernel-devsrc-%s" % short, "kernel-devsrc", pv, alt=alt)
        # The alternate multiconfig builds the rest of the image too; none of
        # it reaches the feed.
        self.pkg("base-files", "base-files", "3.0.14", alt=True)
        self.pkg("alt-only-tool", "alt-only-tool", "1.0", alt=True)
        self.pkg("base-files", "base-files", "3.0.14")
        self.pkg("libssl3", "openssl", "3.5.7")

    @property
    def alt_trees(self):
        return [(self.alt, {"linux-raspberrypi", "kernel-devsrc"})]

class SharedNameReleasesTests(unittest.TestCase):
    """Jetson: nvidia-kernel-oot built against four kernels, at one recipe
    version. With a PR server each multiconfig's build gets its own release,
    so nvidia-kernel-oot-base is four RPMs of one name, while the modules
    carry the kernel version in their names."""

    MCS = (("jetson-l4t", "r0.7", "6.8.12-l4t"), ("jetson-rt", "r0.8", "6.18.52-rt"),
           ("jetson-l4t-rt", "r0.9", "6.8.12-l4t-rt"))

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.trees = []
        for mc, release, kver in (("", "r0.6", "6.18.52"),) + self.MCS:
            base = os.path.join(self.root, "tmp-" + mc if mc else "tmp", "pkgdata", "jetson")
            reverse = os.path.join(base, "runtime-reverse")
            os.makedirs(reverse)
            for name in ("nvidia-kernel-oot-base", "nv-kernel-module-x-" + kver):
                with open(os.path.join(reverse, name), "w") as f:
                    f.write("PN: nvidia-kernel-oot\nPV: 39.2.1\nPKGV: 39.2.1\nPKGR: %s\n"
                            % release)
            self.trees.append(base)
        self.scan = os.path.join(self.root, "feed" + MANIFEST_SUFFIX)
        with open(self.scan, "w") as f:
            # One scanner entry per build, the same CVEs in each: they share
            # product and statements, or the feed document left them out.
            json.dump({"package": [entry("nvidia-kernel-oot", "39.2.1", issue("CVE-2026-7"))
                                   for _ in range(4)]}, f)

    def test_one_record_and_each_module_bound_to_it(self):
        doc, _stats = build_report([self.scan], [self.trees[0]], machine="m", status="All",
                                   alt_trees=[(t, {"nvidia-kernel-oot"}) for t in self.trees[1:]])
        record = doc["recipes"]["nvidia-kernel-oot"]
        self.assertEqual([c["id"] for c in record["cves"]], ["CVE-2026-7"])
        self.assertNotIn("alt_versions", record)
        packages = doc["packages"]
        self.assertEqual(packages["nvidia-kernel-oot-base"]["version"], "39.2.1-r0.6")
        for _mc, release, kver in self.MCS:
            module = packages["nv-kernel-module-x-" + kver]
            self.assertEqual((module["version"], module["recipe_version"]),
                             ("39.2.1-" + release, "39.2.1"))

        def rpm(name, release, arch="jetson"):
            return {"name": name, "version": "39.2.1", "release": release, "arch": arch}
        manifest = {"packages": [rpm("nvidia-kernel-oot-base", r)
                                 for r in ("r0.6", "r0.7", "r0.8", "r0.9")]
                    + [rpm("nv-kernel-module-x-" + k, r) for _mc, r, k in self.MCS]}
        verdicts = binding_rules.rpm_verdicts(doc, manifest)
        checked = ("checked", {"CVE-2026-7": "affected"})
        # The default's release binds; the alternates' releases of the shared
        # name meet the default's version in the package map, and bind nothing.
        self.assertEqual(verdicts[("nvidia-kernel-oot-base", "39.2.1", "r0.6", "jetson")],
                         checked)
        for release in ("r0.7", "r0.8", "r0.9"):
            self.assertEqual(verdicts[("nvidia-kernel-oot-base", "39.2.1", release, "jetson")],
                             ("not_checked", "version-mismatch"))
        for _mc, release, kver in self.MCS:
            self.assertEqual(verdicts[("nv-kernel-module-x-" + kver, "39.2.1", release, "jetson")],
                             checked)
        # Two rows of the default's release, one per arch, both match: ambiguous.
        manifest["packages"].append(rpm("nvidia-kernel-oot-base", "r0.6", "armv8a"))
        verdicts = binding_rules.rpm_verdicts(doc, manifest)
        for arch in ("jetson", "armv8a"):
            self.assertEqual(verdicts[("nvidia-kernel-oot-base", "39.2.1", "r0.6", arch)],
                             ("not_checked", "ambiguous-version"))


class AltVersionsTests(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.tree = Tree(self.root)
        self.tree.kernels()
        self.scan = self.tree.manifest("feed", [
            entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1"),
                  issue("CVE-2026-2", "Patched", detail="fixed-version: 6.12.50")),
            # The same id in both kernels: one record each, never merged.
            entry("linux-raspberrypi", ALT, issue("CVE-2026-1"), issue("CVE-2026-3")),
            entry("kernel-devsrc", DEFAULT),
            entry("kernel-devsrc", ALT),
            entry("openssl", "3.5.7", issue("CVE-2026-9")),
            entry("base-files", "3.0.14"),
        ])

    def build(self, scan=None, alt=True, status="All"):
        return build_report([scan or self.scan], [self.tree.machine], machine="m",
                            status=status,
                            alt_trees=self.tree.alt_trees if alt else ())

    def test_the_second_version_is_an_alt_record(self):
        doc, stats = self.build()
        kernel = doc["recipes"]["linux-raspberrypi"]
        self.assertEqual(kernel["version"], DEFAULT)
        self.assertEqual([c["id"] for c in kernel["cves"]], ["CVE-2026-1", "CVE-2026-2"])
        self.assertEqual(kernel["alt_versions"], [{
            "version": ALT, "packaged": True,
            "cves": [issue("CVE-2026-1"), issue("CVE-2026-3")],
        }])
        self.assertEqual(stats.stale_dropped, 0)
        self.assertEqual(doc["counts"]["alt_recipes"], 1)
        self.assertEqual(doc["counts"]["alt_cves"], 2)
        self.assertEqual(doc["counts"]["cves"], 3)
        counts = doc["counts"]
        self.assertEqual(counts["unpatched_cves"] + counts["patched_cves"]
                         + counts["ignored_cves"], counts["cves"] + counts["alt_cves"])

    def test_packages_carry_the_version_they_were_built_from(self):
        doc, _ = self.build()
        packages = doc["packages"]
        self.assertEqual(packages["kernel-module-foo-6.6.78"]["recipe_version"], ALT)
        self.assertEqual(packages["kernel-image-image-6.6.78"]["recipe_version"], ALT)
        self.assertEqual(packages["kernel-module-foo-6.12.87"]["recipe_version"], DEFAULT)
        # A name both multiconfigs package stays the default's.
        self.assertEqual(packages["kernel"]["version"], DEFAULT + "-r0")
        self.assertEqual(packages["kernel"]["recipe_version"], DEFAULT)
        self.assertEqual(packages["libssl3"]["recipe_version"], "3.5.7")
        self.assertEqual(doc["alt_packages"], {
            "kernel-devsrc": {ALT: ["kernel-devsrc-6.6.78"]},
            "linux-raspberrypi": {ALT: ["kernel-image-image-6.6.78",
                                        "kernel-module-foo-6.6.78"]},
        })
        self.assertGreater(doc["counts"]["package_collisions"], 0)

    def test_only_the_named_recipes_are_read_from_the_alternate_tree(self):
        doc, _ = self.build()
        self.assertNotIn("alt-only-tool", doc["packages"])
        self.assertEqual(doc["packages"]["base-files"]["origin"], "raspberrypi5")

    def test_the_binding_files_each_kernel_under_its_own_record(self):
        doc, _ = self.build()
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.6.78"),
                         ("checked", {"CVE-2026-1": "affected", "CVE-2026-3": "affected"}))
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.12.87"),
                         ("checked", {"CVE-2026-1": "affected", "CVE-2026-2": "patched"}))
        self.assertEqual(binding_rules.verdict(doc, "libssl3"),
                         ("checked", {"CVE-2026-9": "affected"}))

    def test_without_the_alternate_tree_the_second_version_is_stale(self):
        doc, stats = self.build(alt=False)
        self.assertNotIn("alt_versions", doc["recipes"]["linux-raspberrypi"])
        self.assertEqual(stats.stale_dropped, 2)
        self.assertEqual(doc["alt_packages"], {})
        self.assertNotIn("kernel-module-foo-6.6.78", doc["packages"])

    def test_an_alt_version_with_nothing_listed_binds_nothing(self):
        scan = self.tree.manifest("quiet-alt", [
            entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1")),
            entry("linux-raspberrypi", ALT),
        ])
        doc, _ = self.build(scan)
        # Scanned and matched no CVE record: said so, as for a default version.
        self.assertEqual(doc["recipes"]["linux-raspberrypi"]["alt_versions"], [{
            "version": ALT, "packaged": True, "cves": [], "coverage": "no-cve-record"}])
        self.assertEqual(doc["counts"]["no_cve_record_versions"], 1)
        self.assertNotIn("recipe_version", doc["packages"]["kernel-module-foo-6.6.78"])
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.6.78"),
                         ("not_checked", "recipe-version-unmatched"))

    def test_a_default_version_that_matched_no_record_stays_the_entry(self):
        # Never an alternate in its place: the default kernel's gap would read
        # as one kernel, and the counters would miss the second.
        scan = self.tree.manifest("quiet-default", [
            entry("linux-raspberrypi", DEFAULT),
            entry("linux-raspberrypi", ALT, issue("CVE-2026-3")),
        ])
        doc, _ = self.build(scan)
        kernel = doc["recipes"]["linux-raspberrypi"]
        self.assertEqual(kernel, {
            "version": DEFAULT, "packaged": True, "cves": [], "coverage": "no-cve-record",
            "alt_versions": [{"version": ALT, "packaged": True, "cves": [issue("CVE-2026-3")]}],
        })
        counts = doc["counts"]
        self.assertEqual((counts["alt_recipes"], counts["alt_cves"]), (1, 1))
        self.assertEqual((counts["no_cve_record_versions"], counts["unscanned_versions"]),
                         (1, 0))
        # An empty record binds as clean, so its packages carry no version.
        self.assertNotIn("recipe_version", doc["packages"]["kernel-module-foo-6.12.87"])
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.12.87"),
                         ("not_checked", "recipe-version-unmatched"))
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.6.78"),
                         ("checked", {"CVE-2026-3": "affected"}))
        self.assertNotIn("linux-raspberrypi", doc["no_cve_record_recipes"])

    def test_a_default_version_with_no_entry_is_marked_unscanned(self):
        # The default kernel's document was missing, so the scan has only the
        # alternate's entry.
        scan = self.tree.manifest("no-default", [
            entry("linux-raspberrypi", ALT, issue("CVE-2026-3")),
        ])
        for status in REPORT_STATUSES:
            with self.subTest(status=status):
                doc, _ = self.build(scan, status=status)
                # At Patched and Ignored nothing is listed, and the recipe
                # would read as scanned and clean.
                kernel = doc["recipes"]["linux-raspberrypi"]
                self.assertEqual((kernel["version"], kernel["cves"], kernel["coverage"]),
                                 (DEFAULT, [], "unscanned"))
                self.assertEqual([a["version"] for a in kernel.get("alt_versions", [])],
                                 [ALT] if status in ("All", "Unpatched") else [])
                self.assertEqual(doc["counts"]["unscanned_versions"], 1)
                self.assertNotIn("recipe_version", doc["packages"]["kernel-module-foo-6.12.87"])
        doc, _ = self.build(scan)
        self.assertEqual(doc["counts"]["alt_cves"], 1)
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.12.87"),
                         ("not_checked", "recipe-version-unmatched"))

    def test_an_alternate_the_feed_document_left_out_is_marked_unscanned(self):
        # Its packages are in the feed, but no entry scanned its version.
        for default, status in (([issue("CVE-2026-1")], "All"),
                                ([issue("CVE-2026-1", "Patched", detail="fixed-version: 6.12.50")],
                                 "Unpatched")):
            with self.subTest(status=status):
                scan = self.tree.manifest("left-out-" + status, [
                    entry("linux-raspberrypi", DEFAULT, *default)])
                doc, _ = self.build(scan, status=status)
                kernel = doc["recipes"]["linux-raspberrypi"]
                self.assertNotIn("coverage", kernel)
                self.assertEqual(kernel["alt_versions"], [{
                    "version": ALT, "packaged": True, "cves": [], "coverage": "unscanned"}])
                self.assertEqual(doc["counts"]["unscanned_versions"], 1)
                self.assertNotIn("recipe_version", doc["packages"]["kernel-module-foo-6.6.78"])
                self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.6.78"),
                                 ("not_checked", "recipe-version-unmatched"))

    def test_a_missing_default_beside_a_quiet_alternate_is_not_a_no_record_recipe(self):
        scan = self.tree.manifest("missing-default", [entry("linux-raspberrypi", ALT)])
        doc, _ = self.build(scan)
        kernel = doc["recipes"]["linux-raspberrypi"]
        self.assertEqual(kernel["coverage"], "unscanned")
        self.assertEqual([(a["version"], a["coverage"]) for a in kernel["alt_versions"]],
                         [(ALT, "no-cve-record")])
        self.assertNotIn("linux-raspberrypi", doc["no_cve_record_recipes"])
        self.assertNotIn("linux-raspberrypi", doc["unscanned_recipes"])
        self.assertEqual((doc["counts"]["unscanned_versions"],
                          doc["counts"]["no_cve_record_versions"]), (1, 1))

    def test_the_warning_names_each_version_that_was_not_scanned(self):
        cases = (
            # The default scanned and stamped, the alternate left out.
            ("alt-gap", [entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1"))],
             [("linux-raspberrypi", ALT, "alternate", "unscanned")]),
            ("both-gaps", [entry("linux-raspberrypi", ALT)],
             [("linux-raspberrypi", DEFAULT, "default", "unscanned"),
              ("linux-raspberrypi", ALT, "alternate", "no-cve-record")]),
            ("none", [entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1")),
                      entry("linux-raspberrypi", ALT, issue("CVE-2026-3"))], []),
        )
        for label, entries, gaps in cases:
            with self.subTest(label):
                doc, _ = self.build(self.tree.manifest(label, entries))
                self.assertEqual(report.version_gaps(doc), gaps)
                counts = doc["counts"]
                self.assertEqual(counts["unscanned_versions"] + counts["no_cve_record_versions"],
                                 len(gaps))
                warning = report.version_gaps_warning(doc)
                if not gaps:
                    self.assertIsNone(warning)
                    continue
                for name, version, which, state in gaps:
                    self.assertIn("%s %s (%s, %s)" % (name, version, which, state), warning)
                if label == "alt-gap":
                    self.assertNotIn(DEFAULT, warning)
                    self.assertEqual(doc["packages"]["kernel-module-foo-6.12.87"]["recipe_version"],
                                     DEFAULT)

    def test_an_alternate_whose_pkgv_extends_its_pv_is_one_build(self):
        # An entry names the build by PV; its PKGV is a second key of the same
        # build, never a second build left unscanned.
        for name in ("kernel-image-image-6.6.78", "kernel-module-foo-6.6.78"):
            self.tree.pkg(name, "linux-raspberrypi", ALT, pkgv=ALT + "0+abc", alt=True)
        cases = (
            ("clean", [entry("linux-raspberrypi", DEFAULT), entry("linux-raspberrypi", ALT)],
             None),
            ("listed", [entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1")),
                        entry("linux-raspberrypi", ALT, issue("CVE-2026-3"))],
             [(ALT, None)]),
            ("default only", [entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1"))],
             [(ALT, "unscanned")]),
        )
        for label, entries, alts in cases:
            with self.subTest(label):
                doc, _ = self.build(self.tree.manifest(label.replace(" ", "-"), entries))
                kernel = doc["recipes"].get("linux-raspberrypi")
                if alts is None:
                    self.assertIsNone(kernel)
                    self.assertIn("linux-raspberrypi", doc["no_cve_record_recipes"])
                else:
                    self.assertEqual([(a["version"], a.get("coverage"))
                                      for a in kernel["alt_versions"]], alts)
                self.assertEqual(doc["counts"]["unscanned_versions"],
                                 1 if label == "default only" else 0)

    def test_an_alternate_whose_names_the_default_took_is_still_one_build(self):
        # Its PV and PKGV keys share no package name, both lists being empty.
        self.assertEqual(report._alt_builds({"1.2": [], "1.2+git0+abc": []}),
                         [{"1.2", "1.2+git0+abc"}])
        self.assertEqual(report._alt_builds({"1.2+git": ["a"], "1.2+git0+abc": ["a"],
                                             "1.3": []}),
                         [{"1.2+git", "1.2+git0+abc"}, {"1.3"}])
        self.assertEqual(report._alt_builds({"2.1": [], "2.10": [], "2.1.1": []}),
                         [{"2.1"}, {"2.1.1"}, {"2.10"}])
        # A revision on another upstream version never joins: the extension must
        # start a "+" field or continue PV's own.
        self.assertEqual(report._alt_builds({"2.1": [], "2.10+git0+abc": []}),
                         [{"2.1"}, {"2.10+git0+abc"}])
        self.assertEqual(report._alt_builds({"2.1": [], "2.1.1+git0+abc": []}),
                         [{"2.1"}, {"2.1.1+git0+abc"}])
        self.assertEqual(report._alt_builds({"6.6.78+git": [], "6.6.78+git0+abc": []}),
                         [{"6.6.78+git", "6.6.78+git0+abc"}])
        self.tree.pkg("libfoo", "foo", "2.0")
        self.tree.pkg("libfoo", "foo", "2.1+git", pkgv="2.1+git0+abc", alt=True)
        cases = (
            ("listed", "All", [issue("CVE-2026-8")], [("2.1+git", None)]),
            ("clean at the status", "Unpatched",
             [issue("CVE-2026-8", "Patched", detail="fixed-version: 2.2")], []),
        )
        for label, status, alt_issues, alts in cases:
            with self.subTest(label):
                scan = self.tree.manifest("foo-" + label.replace(" ", "-"), [
                    entry("foo", "2.0", issue("CVE-2026-7")),
                    entry("foo", "2.1+git", *alt_issues),
                ])
                doc, _ = build_report([scan], [self.tree.machine], status=status,
                                      alt_trees=[(self.tree.alt, {"foo"})])
                self.assertEqual(doc["alt_packages"],
                                 {"foo": {"2.1+git": [], "2.1+git0+abc": []}})
                foo = doc["recipes"]["foo"]
                self.assertEqual([(a["version"], a.get("coverage"))
                                  for a in foo.get("alt_versions", [])], alts)
                self.assertEqual((doc["counts"]["unscanned_versions"],
                                  doc["counts"]["no_cve_record_versions"]), (0, 0))
                again, _ = build_report_from_anchor([scan], round_trip(doc, self.root))
                self.assertEqual(again["recipes"], doc["recipes"])
                self.assertEqual(again["counts"], doc["counts"])

    def test_a_default_version_clean_at_the_status_binds_as_clean(self):
        scan = self.tree.manifest("clean-default", [
            entry("linux-raspberrypi", DEFAULT,
                  issue("CVE-2026-1", "Patched", detail="fixed-version: 6.12.50")),
            entry("linux-raspberrypi", ALT, issue("CVE-2026-3")),
        ])
        doc, _ = self.build(scan, status="Unpatched")
        kernel = doc["recipes"]["linux-raspberrypi"]
        self.assertEqual((kernel["version"], kernel["cves"]), (DEFAULT, []))
        self.assertNotIn("coverage", kernel)
        self.assertEqual(doc["packages"]["kernel-module-foo-6.12.87"]["recipe_version"],
                         DEFAULT)
        self.assertEqual((doc["counts"]["unscanned_versions"],
                          doc["counts"]["no_cve_record_versions"]), (0, 0))

    def test_alternate_records_follow_version_order_not_entry_order(self):
        self.tree.pkg("kernel-module-foo-6.1.1", "linux-raspberrypi", "6.1.1+git", alt=True)
        records = []
        for name, order in (("a", ("6.1.1+git", ALT)), ("b", (ALT, "6.1.1+git"))):
            scan = self.tree.manifest(name, [entry("linux-raspberrypi", v, issue("CVE-2026-3"))
                                             for v in order])
            records.append(self.build(scan)[0]["recipes"]["linux-raspberrypi"])
        self.assertEqual(records[0], records[1])
        self.assertEqual([a["version"] for a in records[0]["alt_versions"]],
                         sorted(["6.1.1+git", ALT]))
        self.assertEqual(records[0]["coverage"], "unscanned")

    def test_two_entries_that_disagree_keep_the_worse_status(self):
        # An alternate build at the default's version files into the default
        # record; where its filter result differs from the default's, the
        # Unpatched one stands whichever entry comes first.
        ignored = issue("CVE-2026-5", "Ignored", detail="not-applicable-config",
                        description="vulnerable_code_not_present: Source code not "
                        "compiled by config")
        for order in ((ignored, issue("CVE-2026-5")), (issue("CVE-2026-5"), ignored)):
            with self.subTest(first=order[0]["status"]):
                scan = self.tree.manifest("twins", [
                    entry("linux-raspberrypi", DEFAULT, order[0]),
                    entry("linux-raspberrypi", DEFAULT, order[1]),
                ])
                # The kernel's filter result is trusted, so its Ignored stands
                # on its own.
                doc, _ = build_report([scan], [self.tree.machine], machine="m", status="All",
                                      alt_trees=self.tree.alt_trees,
                                      compiled_sources={"linux-raspberrypi"})
                cves = doc["recipes"]["linux-raspberrypi"]["cves"]
                self.assertEqual([(c["id"], c["status"]) for c in cves],
                                 [("CVE-2026-5", "Unpatched")])
                self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.12.87"),
                                 ("checked", {"CVE-2026-5": "affected"}))
                self.assertEqual((doc["counts"]["unpatched_cves"],
                                  doc["counts"]["ignored_cves"]), (1, 0))

    def test_a_single_status_report_lists_only_the_status_that_stands(self):
        # The All report lists the CVE Unpatched, so a Patched or Ignored
        # report must leave it out, whichever entry comes first.
        others = (
            issue("CVE-2026-5", "Patched", detail="fixed-version: 6.12.50"),
            issue("CVE-2026-5", "Ignored", detail="not-applicable-config",
                  description="vulnerable_code_not_present: Source code not "
                  "compiled by config"),
        )
        for other in others:
            for order in ((other, issue("CVE-2026-5")), (issue("CVE-2026-5"), other)):
                with self.subTest(status=other["status"], first=order[0]["status"]):
                    scan = self.tree.manifest("twins", [
                        entry("linux-raspberrypi", DEFAULT, order[0]),
                        entry("linux-raspberrypi", DEFAULT, order[1]),
                    ])
                    docs = {status: build_report(
                        [scan], [self.tree.machine], machine="m", status=status,
                        alt_trees=self.tree.alt_trees,
                        compiled_sources={"linux-raspberrypi"})[0]
                        for status in ("All", "Unpatched", other["status"])}
                    self.assertEqual(
                        [(c["id"], c["status"])
                         for c in docs["All"]["recipes"]["linux-raspberrypi"]["cves"]],
                        [("CVE-2026-5", "Unpatched")])
                    self.assertEqual(
                        [c["id"] for c in docs["Unpatched"]["recipes"]["linux-raspberrypi"]["cves"]],
                        ["CVE-2026-5"])
                    doc = docs[other["status"]]
                    self.assertNotIn("CVE-2026-5", [
                        c["id"] for c in doc["recipes"].get("linux-raspberrypi", {}).get("cves", [])])
                    counts = doc["counts"]
                    self.assertEqual((counts["cves"], counts["unpatched_cves"],
                                      counts["patched_cves"], counts["ignored_cves"]),
                                     (0, 1, 0, 0))

    def test_a_rescan_from_the_report_files_them_the_same_way(self):
        anchor = round_trip(self.build()[0], self.root)
        rescan = self.tree.manifest("rescan", [
            entry("linux-raspberrypi", DEFAULT,
                  issue("CVE-2026-1", "Patched", detail="fixed-version: 6.12.90")),
            entry("linux-raspberrypi", ALT, issue("CVE-2026-3"), issue("CVE-2026-4")),
            entry("openssl", "3.5.7"),
        ])
        for status in REPORT_STATUSES:
            with self.subTest(status=status):
                want, want_stats = self.build(rescan, status=status)
                got, got_stats = build_report_from_anchor([rescan], anchor, status=status)
                self.assertEqual(as_bytes(got, self.root), as_bytes(want, self.root))
                self.assertEqual(dict(got_stats), dict(want_stats))
        got, _ = build_report_from_anchor([rescan], anchor)
        self.assertEqual(binding_rules.verdict(got, "kernel-module-foo-6.6.78"),
                         ("checked", {"CVE-2026-3": "affected", "CVE-2026-4": "affected"}))

    def test_a_version_whose_every_name_the_default_took_is_still_its_own(self):
        # Each of its packages lost its name to the default's, so none carries
        # the version; its CVEs still must not join the default's record.
        self.tree.pkg("libfoo", "foo", "2.0")
        self.tree.pkg("libfoo", "foo", "2.1", alt=True)
        scan = self.tree.manifest("foo", [
            entry("foo", "2.0", issue("CVE-2026-7")),
            entry("foo", "2.1", issue("CVE-2026-8")),
        ])
        doc, _ = build_report([scan], [self.tree.machine], status="All",
                              alt_trees=[(self.tree.alt, {"foo"})])
        foo = doc["recipes"]["foo"]
        self.assertEqual([c["id"] for c in foo["cves"]], ["CVE-2026-7"])
        self.assertEqual(foo["alt_versions"][0]["version"], "2.1")
        self.assertEqual(doc["alt_packages"], {"foo": {"2.1": []}})
        self.assertEqual(binding_rules.verdict(doc, "libfoo"),
                         ("checked", {"CVE-2026-7": "affected"}))

    def test_an_earlier_report_keeps_an_alt_record_that_owns_no_package(self):
        self.tree.pkg("libfoo", "foo", "2.0")
        self.tree.pkg("libfoo", "foo", "2.1", alt=True)
        scan = self.tree.manifest("foo", [
            entry("foo", "2.0", issue("CVE-2026-7")),
            entry("foo", "2.1", issue("CVE-2026-8")),
        ])
        doc, _ = build_report([scan], [self.tree.machine], status="All",
                              alt_trees=[(self.tree.alt, {"foo"})])
        anchor = round_trip(doc, self.root)
        del anchor["alt_packages"]
        again, _ = build_report_from_anchor([scan], anchor)
        self.assertEqual(again["alt_packages"]["foo"], {"2.1": []})
        self.assertEqual(binding_rules.verdict(again, "libfoo"),
                         ("checked", {"CVE-2026-7": "affected"}))

    def test_a_rescan_leaves_the_report_it_was_given_alone(self):
        anchor = round_trip(self.build()[0], self.root)
        before = json.dumps(anchor, sort_keys=True)
        quiet = self.tree.manifest("quiet", [entry("openssl", "3.5.7")])
        doc, _ = build_report_from_anchor([quiet], anchor)
        self.assertEqual(json.dumps(anchor, sort_keys=True), before)
        self.assertNotIn("recipe_version", doc["packages"]["kernel-module-foo-6.6.78"])

    def test_a_report_with_an_earlier_alt_record_keeps_the_split(self):
        # A report written before alt_packages existed, which already filed the
        # second kernel under alt_versions and stamped its packages.
        anchor = round_trip(self.build()[0], self.root)
        del anchor["alt_packages"]
        rescan = self.tree.manifest("image-only", [
            entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1")),
        ])
        doc, _ = build_report_from_anchor([rescan], anchor)
        self.assertEqual(doc["alt_packages"]["linux-raspberrypi"],
                         {ALT: ["kernel-image-image-6.6.78", "kernel-module-foo-6.6.78"]})
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.6.78"),
                         ("not_checked", "recipe-version-unmatched"))
        self.assertEqual(binding_rules.verdict(doc, "kernel-module-foo-6.12.87"),
                         ("checked", {"CVE-2026-1": "affected"}))

    def test_a_malformed_alt_packages_is_refused(self):
        anchor = round_trip(self.build()[0], self.root)
        for value in ([], {"linux-raspberrypi": []},
                      {"linux-raspberrypi": {ALT: "kernel"}},
                      {"linux-raspberrypi": {"": []}},
                      {"linux-raspberrypi": {ALT: ["no-such-package"]}},
                      {"openssl": {ALT: ["kernel-module-foo-6.6.78"]}}):
            with self.subTest(value=value):
                bad = json.loads(json.dumps(anchor))
                bad["alt_packages"] = value
                with self.assertRaises(ValueError) as ctx:
                    build_report_from_anchor([self.scan], bad)
                self.assertIn("alt_packages", str(ctx.exception))

class NoCveRecordTests(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.tree = Tree(self.root)
        for recipe in ("avocadoctl", "glibc-locale", "zlib", "attr", "acl",
                       "busybox", "dbus", "cmocka", "twice"):
            self.tree.pkg("pkg-" + recipe, recipe, "1.0")

    def build(self, entries, status="All"):
        scan = self.tree.manifest("scan", entries)
        doc, stats = build_report([scan], [self.tree.machine], status=status)
        return doc, stats, scan

    def entries(self):
        return [
            # A CPE no CVE record names, and none at all: both export an
            # empty issue list.
            entry("avocadoctl", "1.0"),
            entry("glibc-locale", "1.0"),
            entry("zlib", "1.0", issue("CVE-2026-1", "Patched",
                                       detail="fixed-version: 0.9")),
            # Scanned only at a version this build does not have.
            entry("attr", "0.9", issue("CVE-2026-2")),
            # Only a status this report does not know.
            entry("busybox", "1.0", issue("CVE-2026-3", "Bogus")),
            # A malformed issue list, and none at all.
            {"name": "dbus", "version": "1.0", "issue": "none"},
            {"name": "cmocka", "version": "1.0"},
            # Two copies, one with a match.
            entry("twice", "1.0"),
            entry("twice", "1.0", issue("CVE-2026-4")),
            # "acl" has no entry at all.
        ]

    def test_an_issue_without_a_string_id_costs_its_entry(self):
        # Two entries' CVEs are merged on the id, so one that is not a string
        # would otherwise abort the whole report.
        for bad in ([], {}, None, "", 7):
            for status in ("All", "Patched"):
                with self.subTest(id=bad, status=status):
                    doc, stats, _ = self.build([
                        entry("zlib", "1.0", issue("CVE-2026-1")),
                        entry("dbus", "1.0", issue("CVE-2026-2"), dict(issue("x"), id=bad)),
                    ], status=status)
                    self.assertEqual(stats.entries_unreadable, 1)
                    self.assertIn("dbus", doc["unscanned_recipes"])
                    self.assertEqual("zlib" in doc["recipes"], status == "All")

    def test_the_list_is_what_the_scanner_could_not_match(self):
        doc, stats, _ = self.build(self.entries())
        self.assertEqual(doc["no_cve_record_recipes"], ["avocadoctl", "glibc-locale"])
        self.assertEqual(doc["counts"]["no_cve_record_recipes"], 2)
        self.assertEqual(binding_rules.verdict(doc, "pkg-avocadoctl"),
                         ("not_checked", "no-cve-record"))

    def test_what_was_not_usably_scanned_is_unscanned_never_clean(self):
        doc, stats, _ = self.build(self.entries())
        self.assertEqual(doc["unscanned_recipes"],
                         ["acl", "attr", "busybox", "cmocka", "dbus"])
        self.assertEqual(stats.stale_dropped, 1)
        self.assertEqual(stats.entries_unreadable, 2)
        for recipe in ("acl", "attr", "busybox", "cmocka", "dbus"):
            self.assertEqual(binding_rules.verdict(doc, "pkg-" + recipe),
                             ("not_checked", "recipe-unscanned"))

    def test_every_shipped_recipe_is_accounted_for_at_all(self):
        doc, _, _ = self.build(self.entries())
        lists = [set(doc["recipes"]), set(doc["no_cve_record_recipes"]),
                 set(doc["unscanned_recipes"])]
        shipped = {p["recipe"] for p in doc["packages"].values()}
        for recipe in shipped:
            self.assertEqual(sum(recipe in each for each in lists), 1, recipe)
        for name in doc["packages"]:
            self.assertNotEqual(binding_rules.coverage(doc, name), ("scanned", []), name)

    def test_a_single_status_report_keeps_matched_recipes_out_of_the_lists(self):
        # zlib matched a CVE that this status leaves out: clean at Unpatched,
        # as before, rather than unscanned.
        doc, _, _ = self.build(self.entries(), status="Unpatched")
        self.assertNotIn("zlib", doc["recipes"])
        self.assertNotIn("zlib", doc["unscanned_recipes"])
        self.assertNotIn("zlib", doc["no_cve_record_recipes"])

    def test_the_list_is_scoped_to_recipes_that_shipped(self):
        doc, _, _ = self.build(self.entries() + [entry("gcc-cross", "1.0")])
        self.assertNotIn("gcc-cross", doc["no_cve_record_recipes"])

    def test_a_rescan_from_the_report_lists_the_same(self):
        doc, _, _ = self.build(self.entries())
        anchor = round_trip(doc, self.root)
        rescan = self.tree.manifest("rescan", self.entries()[2:] + [
            entry("avocadoctl", "1.0", issue("CVE-2026-5")),
            entry("acl", "1.0"),
        ])
        want, _ = build_report([rescan], [self.tree.machine], status="All")
        got, _ = build_report_from_anchor([rescan], anchor)
        self.assertEqual(as_bytes(got, self.root), as_bytes(want, self.root))
        self.assertEqual(got["no_cve_record_recipes"], ["acl"])
        self.assertIn("avocadoctl", got["recipes"])

class UpstreamWontfixTests(unittest.TestCase):
    """create-spdx writes a CVE_STATUS keyword as the VEX statement's status
    notes and sbom-cve-check exports those as "detail"; the report keeps it."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.tree = Tree(self.root)
        self.tree.pkg("shadow", "shadow", "4.19.4")
        self.scan = self.tree.manifest("scan", [entry(
            "shadow", "4.19.4",
            issue("CVE-2013-4235", "Ignored", detail="upstream-wontfix",
                  description="Severity is low and marked as closed and won't fix."),
            issue("CVE-2026-6", "Ignored", detail="cpe-incorrect"),
        )])

    def test_the_detail_survives_both_paths_and_no_summary(self):
        for summary in (True, False):
            with self.subTest(summary=summary):
                doc, _ = build_report([self.scan], [self.tree.machine],
                                      status="All", summary=summary)
                anchor = round_trip(doc, self.root)
                again, _ = build_report_from_anchor([self.scan], anchor, summary=summary)
                for each in (doc, again):
                    cves = {c["id"]: c for c in each["recipes"]["shadow"]["cves"]}
                    self.assertEqual(cves["CVE-2013-4235"]["detail"], "upstream-wontfix")
                    self.assertEqual(binding_rules.verdict(each, "shadow"),
                                     ("checked", {"CVE-2013-4235": "affected"}))

class AltTreeHelpersTests(unittest.TestCase):

    def test_alt_path(self):
        self.assertEqual(
            feedsbom.alt_path("/b", "/b/tmp", "/b/tmp/pkgdata/raspberrypi5", "rpi-6_6"),
            "/b/tmp-rpi-6_6/pkgdata/raspberrypi5")
        self.assertEqual(
            feedsbom.alt_path("/b", "/b/tmp/", "/b/tmp/deploy/rpm", "mc"),
            "/b/tmp-mc/deploy/rpm")
        for path in ("/b/tmpx/pkgdata", "/elsewhere/pkgdata", "/b/tmp"):
            with self.subTest(path=path):
                with self.assertRaises(feedsbom.FeedSbomError):
                    feedsbom.alt_path("/b", "/b/tmp", path, "mc")

    def test_an_alternate_tree_must_hold_every_declared_recipe(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        tree = Tree(root)
        recipes = {"linux-raspberrypi", "kernel-devsrc"}
        # Empty, then only a dependency the feed does not take from it.
        self.assertIn("no package of kernel-devsrc, linux-raspberrypi",
                      report.alt_tree_problem(tree.alt, recipes))
        self.assertEqual(report.alt_tree_problem(tree.alt, None),
                         "%s holds no readable package data" % tree.alt)
        tree.pkg("base-files", "base-files", "3.0.14", alt=True)
        self.assertIn("no package of kernel-devsrc, linux-raspberrypi",
                      report.alt_tree_problem(tree.alt, recipes))
        self.assertIsNone(report.alt_tree_problem(tree.alt, None))
        tree.pkg("kernel-image-6.6.78", "linux-raspberrypi", ALT, alt=True)
        self.assertIn("no package of kernel-devsrc",
                      report.alt_tree_problem(tree.alt, recipes))
        tree.pkg("kernel-devsrc-6.6.78", "kernel-devsrc", ALT, alt=True)
        self.assertIsNone(report.alt_tree_problem(tree.alt, recipes))
        self.assertIn("no runtime-reverse",
                      report.alt_tree_problem(os.path.join(root, "nowhere"), recipes))

    def test_alt_recipes_by_mc(self):
        pairs, _ = feedsbom.parse_alt_recipes(
            "b:linux b:kernel-devsrc a:linux-l4t b:linux")
        self.assertEqual(list(feedsbom.alt_recipes_by_mc(pairs).items()),
                         [("b", {"linux", "kernel-devsrc"}), ("a", {"linux-l4t"})])

class CliTests(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.tree = Tree(self.root)
        self.tree.kernels()
        self.scan = self.tree.manifest("feed", [
            entry("linux-raspberrypi", DEFAULT, issue("CVE-2026-1")),
            entry("linux-raspberrypi", ALT, issue("CVE-2026-3")),
        ])

    def run_main(self, *argv):
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["report"] + list(argv)), \
                contextlib.redirect_stderr(err):
            try:
                rc = report.main()
            except SystemExit as e:
                rc = e.code
        return rc, err.getvalue()

    def test_the_cli_reads_an_alternate_tree(self):
        out = os.path.join(self.root, "out.json")
        rc, err = self.run_main(
            "--manifest", self.scan, "--pkgdata-dir", self.tree.machine,
            "--alt-pkgdata-dir", self.tree.alt, "--alt-recipe", "linux-raspberrypi",
            "--alt-recipe", "kernel-devsrc", "--status", "All", "-o", out)
        self.assertEqual(rc, 0, err)
        self.assertIn("alt_recipes: 1", err)
        with open(out) as f:
            doc = json.load(f)
        want, _ = build_report([self.scan], [self.tree.machine], status="All",
                               alt_trees=self.tree.alt_trees)
        doc["generated"] = want["generated"]
        self.assertEqual(doc, json.loads(json.dumps(want)))

    def test_the_cli_refuses_an_alternate_tree_without_package_data(self):
        empty = os.path.join(self.root, "tmp-empty", "pkgdata", "raspberrypi5")
        os.makedirs(empty)
        out = os.path.join(self.root, "out.json")
        rc, err = self.run_main(
            "--manifest", self.scan, "--pkgdata-dir", self.tree.machine,
            "--alt-pkgdata-dir", empty, "--status", "All", "-o", out)
        self.assertEqual(rc, 2)
        self.assertIn("runtime-reverse", err)
        self.assertFalse(os.path.exists(out))

    def test_the_cli_refuses_an_alternate_tree_without_a_declared_recipe(self):
        out = os.path.join(self.root, "out.json")
        rc, err = self.run_main(
            "--manifest", self.scan, "--pkgdata-dir", self.tree.machine,
            "--alt-pkgdata-dir", self.tree.alt, "--alt-recipe", "linux-raspberrypi",
            "--alt-recipe", "linux-other", "--status", "All", "-o", out)
        self.assertEqual(rc, 2)
        self.assertIn("no package of linux-other", err)
        self.assertFalse(os.path.exists(out))

    def test_from_report_refuses_an_alternate_tree(self):
        out = os.path.join(self.root, "out.json")
        rc, _ = self.run_main("--from-report", out, "--manifest", self.scan,
                              "--alt-pkgdata-dir", self.tree.alt, "-o", out)
        self.assertEqual(rc, 2)

if __name__ == "__main__":
    unittest.main()
