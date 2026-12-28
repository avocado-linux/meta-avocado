# SPDX-License-Identifier: Apache-2.0
"""kas patch series: host-independent revision and the applied-patches check.

Run with:
    PYTHONPATH=meta-avocado/lib python3 -m unittest discover -s meta-avocado/tests
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from avocado_distro import kas_patches as kp


def git(cwd, *args, email="t@t", name="t", date=None):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(
        ["git", "-c", "user.name=%s" % name, "-c", "user.email=%s" % email,
         "-c", "commit.gpgsign=false", *args],
        cwd=cwd, env=env, check=True, capture_output=True, text=True,
    ).stdout.strip()


class KasPatches(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kas-patches-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        p = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull})
        p.start()
        self.addCleanup(p.stop)
        self.patches = os.path.join(self.tmp, "patches")
        os.makedirs(os.path.join(self.patches, "oe", "wrynose"))
        self.series(["0001-a.patch", "0002-b.patch"])

    def series(self, names):
        with open(os.path.join(self.patches, "oe", "wrynose", "series"), "w") as f:
            f.write("# comment\n" + "".join(n + "\n" for n in names))

    def upstream(self, where):
        os.makedirs(where)
        git(where, "init", "-q")
        with open(os.path.join(where, "f"), "w") as f:
            f.write("base\n")
        git(where, "add", "f")
        git(where, "commit", "-qm", "upstream", date="2026-01-01T00:00:00Z")
        return git(where, "rev-parse", "HEAD")

    def kas_apply(self, where, builddir, names):
        """What kas does: one commit per patch, message naming the absolute path."""
        for n in names:
            with open(os.path.join(where, "f"), "a") as f:
                f.write(n + "\n")
            git(where, "commit", "-qam",
                "kas: avocado\n\npatch %s/meta-avocado/kas/patches/oe/wrynose/%s applied by kas" % (builddir, n),
                email=kp.KAS_EMAIL, name="kas", date="2026-02-01T00:00:00Z")

    def test_revision_is_host_independent(self):
        a, b = os.path.join(self.tmp, "a"), os.path.join(self.tmp, "b")
        base = self.upstream(a)
        self.upstream(b)
        self.kas_apply(a, "/build-one", ["0001-a.patch", "0002-b.patch"])
        self.kas_apply(b, "/elsewhere/build-two", ["0001-a.patch", "0002-b.patch"])
        self.assertNotEqual(git(a, "rev-parse", "HEAD"), git(b, "rev-parse", "HEAD"))
        ra, rb = kp.revision(a, "x"), kp.revision(b, "x")
        self.assertEqual(ra, rb)
        self.assertTrue(ra.startswith(base + "+avocado."))

    def test_revision_falls_back_when_unpatched(self):
        a = os.path.join(self.tmp, "a")
        self.upstream(a)
        self.assertEqual(kp.revision(a, "fallback"), "fallback")
        self.assertEqual(kp.revision(os.path.join(self.tmp, "nope"), "fallback"), "fallback")

    def test_check_passes_when_series_applied(self):
        a = os.path.join(self.tmp, "a")
        self.upstream(a)
        self.kas_apply(a, "/b", ["0001-a.patch", "0002-b.patch"])
        self.assertEqual(kp.check(self.patches, {"oe": a}), ([], []))

    def test_check_fails_when_kas_skipped_patching(self):
        a = os.path.join(self.tmp, "a")
        self.upstream(a)
        problems, _ = kp.check(self.patches, {"oe": a})
        self.assertEqual(len(problems), 1)
        self.assertIn("nothing", problems[0])

    def test_check_fails_on_stale_series(self):
        a = os.path.join(self.tmp, "a")
        self.upstream(a)
        self.kas_apply(a, "/b", ["0001-a.patch"])
        problems, _ = kp.check(self.patches, {"oe": a})
        self.assertEqual(len(problems), 1)

    def test_check_warns_on_local_edits_over_patches(self):
        a = os.path.join(self.tmp, "a")
        self.upstream(a)
        self.kas_apply(a, "/b", ["0001-a.patch", "0002-b.patch"])
        with open(os.path.join(a, "f"), "a") as f:
            f.write("hack\n")
        problems, warnings = kp.check(self.patches, {"oe": a})
        self.assertEqual(problems, [])
        self.assertEqual(len(warnings), 1)

    def kas_apply_product(self, where, name):
        """A product kas file's own patch on the same layer, from another repo."""
        with open(os.path.join(where, "f"), "a") as f:
            f.write(name + "\n")
        git(where, "commit", "-qam",
            "kas: product\n\npatch /build/product/kas/patches/%s applied by kas" % name,
            email=kp.KAS_EMAIL, name="kas", date="2026-02-01T00:00:00Z")

    def test_check_warns_on_local_commit_over_patches(self):
        a = os.path.join(self.tmp, "a")
        base = self.upstream(a)
        self.kas_apply(a, "/b", ["0001-a.patch", "0002-b.patch"])
        with open(os.path.join(a, "f"), "a") as f:
            f.write("dev\n")
        git(a, "commit", "-qam", "dev fix")
        problems, warnings = kp.check(self.patches, {"oe": a})
        self.assertEqual(problems, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("1 local commit", warnings[0])
        self.assertTrue(kp.revision(a, "x").startswith(base + "+avocado."))

    def test_check_fails_on_local_commit_without_patches(self):
        a = os.path.join(self.tmp, "a")
        self.upstream(a)
        with open(os.path.join(a, "f"), "a") as f:
            f.write("dev\n")
        git(a, "commit", "-qam", "dev fix")
        problems, _ = kp.check(self.patches, {"oe": a})
        self.assertEqual(len(problems), 1)
        self.assertIn("nothing", problems[0])

    def test_check_ignores_product_patches_on_the_same_layer(self):
        for where, before in (("before", True), ("after", False)):
            a = os.path.join(self.tmp, where)
            self.upstream(a)
            if before:
                self.kas_apply_product(a, "0001-product.patch")
            self.kas_apply(a, "/b", ["0001-a.patch", "0002-b.patch"])
            if not before:
                self.kas_apply_product(a, "0001-product.patch")
            self.assertEqual(kp.check(self.patches, {"oe": a}), ([], []), where)

    def test_check_fails_when_only_product_patches_applied(self):
        a = os.path.join(self.tmp, "a")
        self.upstream(a)
        self.kas_apply_product(a, "0001-a.patch")
        problems, _ = kp.check(self.patches, {"oe": a})
        self.assertEqual(len(problems), 1)

    def test_repo_not_in_build_is_ignored(self):
        self.assertEqual(kp.check(self.patches, {}), ([], []))

    def test_two_series_for_one_repo_is_an_error(self):
        os.makedirs(os.path.join(self.patches, "oe", "scarthgap"))
        open(os.path.join(self.patches, "oe", "scarthgap", "series"), "w").close()
        with self.assertRaises(ValueError):
            kp.series(self.patches)


class ApplyCheck(unittest.TestCase):
    """scripts/check-kas-patches: find the series and apply them the way kas does."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kas-apply-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.layer = os.path.join(self.tmp, "layer")
        self.sdir = os.path.join(self.layer, "kas", "patches", "x", "main")
        os.makedirs(self.sdir)
        self.checkout = os.path.join(self.tmp, "x")
        os.makedirs(self.checkout)
        git(self.checkout, "init", "-q")
        with open(os.path.join(self.checkout, "f"), "w") as f:
            f.write("one\n")
        git(self.checkout, "add", "f")
        git(self.checkout, "commit", "-qm", "base")

    def patch(self, name, old, new):
        """A patch from old to new contents of f, written into the series dir.

        Leaves f at old in both the index and the working tree.
        """
        f_path = os.path.join(self.checkout, "f")
        with open(f_path, "w") as f:
            f.write(old)
        git(self.checkout, "add", "f")
        with open(f_path, "w") as f:
            f.write(new)
        diff = git(self.checkout, "diff")
        with open(f_path, "w") as f:
            f.write(old)
        with open(os.path.join(self.sdir, name), "w") as f:
            f.write(diff + "\n")

    def write_series(self, names):
        with open(os.path.join(self.sdir, "series"), "w") as f:
            f.write("# c\n" + "".join(n + "\n" for n in names))

    def test_series_applies_in_order(self):
        self.patch("0001.patch", "one\n", "one\ntwo\n")
        self.patch("0002.patch", "one\ntwo\n", "one\ntwo\nthree\n")
        git(self.checkout, "reset", "-q", "--hard")
        self.write_series(["0001.patch", "0002.patch"])
        self.assertIsNone(kp.apply_check(self.checkout, self.layer, ["kas/patches/x/main"]))
        with open(os.path.join(self.checkout, "f")) as f:
            self.assertEqual(f.read(), "one\ntwo\nthree\n")

    def test_stale_patch_is_reported(self):
        self.patch("0001.patch", "one\n", "one\ntwo\n")
        self.write_series(["0001.patch"])
        with open(os.path.join(self.checkout, "f"), "w") as f:
            f.write("moved upstream\n")
        git(self.checkout, "commit", "-qam", "upstream moved")
        bad = kp.apply_check(self.checkout, self.layer, ["kas/patches/x/main"])
        self.assertIsNotNone(bad)
        self.assertTrue(bad[0].endswith("0001.patch"))

    def test_finds_patched_repos_in_kas_files(self):
        kas = os.path.join(self.layer, "kas", "vendor")
        os.makedirs(kas)
        with open(os.path.join(kas, "x.yml"), "w") as f:
            f.write("header:\n  version: 16\nrepos:\n"
                    "  x:\n    url: https://example.invalid/x\n    commit: abc\n"
                    "    patches:\n      zz:\n        repo: meta-avocado\n        path: kas/patches/x/b\n"
                    "      aa:\n        repo: meta-avocado\n        path: kas/patches/x/a\n"
                    "      other:\n        repo: product\n        path: p\n"
                    "  y:\n    url: https://example.invalid/y\n")
        found = list(kp.kas_patched_repos(os.path.join(self.layer, "kas")))
        self.assertEqual([r[1:] for r in found],
                         [("x", "https://example.invalid/x", "abc", ["kas/patches/x/a", "kas/patches/x/b"])])


class RepoSeries(unittest.TestCase):
    """Every patch under kas/patches is listed in its series, and every listed one exists."""

    ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "kas", "patches")

    def test_series_match_patch_files(self):
        if not os.path.isdir(self.ROOT):
            self.skipTest("no kas/patches")
        for repo, listed in kp.series(self.ROOT).items():
            rdir = os.path.join(self.ROOT, repo)
            sdir = next(os.path.join(rdir, s) for s in os.listdir(rdir)
                        if os.path.isfile(os.path.join(rdir, s, "series")))
            on_disk = sorted(f for f in os.listdir(sdir) if f.endswith(".patch"))
            self.assertEqual(sorted(listed), on_disk, "%s: series and patch files differ" % sdir)
            self.assertEqual(len(set(listed)), len(listed), "%s: a patch is listed twice" % sdir)


if __name__ == "__main__":
    unittest.main()
