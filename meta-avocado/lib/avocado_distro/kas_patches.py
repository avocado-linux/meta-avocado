# SPDX-License-Identifier: Apache-2.0
"""Layers that kas patches: name their revision, and prove the patches are on.

meta-avocado pins vendored layers (bitbake, openembedded-core, ...) to plain
upstream commits and carries Avocado's changes as patch series under
kas/patches/<repo>/<series>/. kas applies each patch as one commit by
"kas <kas@example.com>" whose message names the patch file's absolute path.

Two consequences this module handles:

* The patched HEAD's hash depends on the build directory, so oe-core's
  METADATA_REVISION (its HEAD, which is in task signatures) would differ
  between a local build and the farm and name a commit that exists nowhere.
  `revision()` names the upstream base plus the patched tree instead: both are
  the same wherever the build runs, and the tree hash is exactly the content
  bitbake parses.
* kas skips patching, with only a warning, when the layer checkout is dirty.
  `check()` compares the kas commits on HEAD with the series meta-avocado
  carries, so a build without its patches stops at parse instead.

Nothing here is maintained by hand: the series files are the only input.
"""

import os
import re

from avocado_distro import _git

KAS_EMAIL = "kas@example.com"
_APPLIED = re.compile(r"^patch (\S+) applied by kas$", re.M)


def _kas_commits(repo):
    """(upstream base sha, [patch file basenames applied by kas, oldest first]).

    None when repo is not a git checkout.
    """
    out = _git(repo, "log", "--format=%H%x00%ae%x00%B%x01", "-n", "500", "HEAD")
    if out is None:
        return None
    applied = []
    for entry in out.split("\x01"):
        entry = entry.strip("\n")
        if not entry:
            continue
        sha, email, body = entry.split("\x00", 2)
        if email != KAS_EMAIL:
            return sha, list(reversed(applied))
        m = _APPLIED.search(body)
        applied.append(os.path.basename(m.group(1)) if m else "?")
    return None


def revision(repo, fallback):
    """`<upstream base>+avocado.<tree>` for a kas-patched repo, else fallback."""
    found = _kas_commits(repo)
    if not found or not found[1]:
        return fallback
    tree = (_git(repo, "rev-parse", "HEAD^{tree}") or "").strip()
    return "%s+avocado.%s" % (found[0], tree[:12]) if tree else fallback


def series(patch_root):
    """{repo name: [patch basenames in order]} from kas/patches/<repo>/<series>/series.

    A repo carries at most one series per release branch; more than one is an error.
    """
    result = {}
    if not os.path.isdir(patch_root):
        return result
    for repo in sorted(os.listdir(patch_root)):
        rdir = os.path.join(patch_root, repo)
        found = [s for s in sorted(os.listdir(rdir)) if os.path.isfile(os.path.join(rdir, s, "series"))] \
            if os.path.isdir(rdir) else []
        if len(found) > 1:
            raise ValueError("%s: more than one patch series (%s)" % (rdir, ", ".join(found)))
        if found:
            with open(os.path.join(rdir, found[0], "series")) as f:
                result[repo] = [l.split(" #")[0].strip() for l in f
                                if l.strip() and not l.startswith("#")]
    return result


def check(patch_root, repo_dirs):
    """Problems (list of str) and warnings (list of str) for the patched repos.

    repo_dirs maps a repo name (the kas repo id, e.g. "openembedded-core") to
    its checkout. A series whose repo is not in the build is ignored.
    """
    problems, warnings = [], []
    for name, want in series(patch_root).items():
        path = repo_dirs.get(name)
        if not path:
            continue
        found = _kas_commits(path)
        have = found[1] if found else []
        if have != want:
            problems.append(
                "%s: kas applied %s, meta-avocado carries %s. kas skips patching when the "
                "checkout is dirty; commit or drop the local changes in %s and rerun kas "
                "(or kas checkout --force-checkout)." % (name, have or "nothing", want, path))
        elif (_git(path, "status", "--porcelain", "--untracked-files=no") or "").strip():
            warnings.append("%s: local changes on top of the kas patches in %s" % (name, path))
    return problems, warnings
