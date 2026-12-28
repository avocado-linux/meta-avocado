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
    """(upstream base sha, [patch paths kas applied, oldest first], local commits on top).

    kas commits each patch as "kas <kas@example.com>". Commits a developer made
    on top of them (e.g. in `kas shell`) are skipped and counted, not mistaken
    for the upstream base. A checkout with no kas commit at all is unpatched:
    (HEAD, [], 0). None when repo is not a git checkout.
    """
    out = _git(repo, "log", "--format=%H%x00%ae%x00%B%x01", "-n", "500", "HEAD")
    if out is None:
        return None
    entries = []
    for entry in out.split("\x01"):
        entry = entry.strip("\n")
        if entry:
            entries.append(entry.split("\x00", 2))
    if not entries:
        return None
    first = next((i for i, (_, email, _) in enumerate(entries) if email == KAS_EMAIL), None)
    if first is None:
        return entries[0][0], [], 0
    applied = []
    for sha, email, body in entries[first:]:
        if email != KAS_EMAIL:
            return sha, list(reversed(applied)), first
        m = _APPLIED.search(body)
        applied.append(m.group(1) if m else "?")
    return None


def revision(repo, fallback):
    """`<upstream base>+avocado.<tree>` for a kas-patched repo, else fallback."""
    found = _kas_commits(repo)
    if not found or not found[1]:
        return fallback
    tree = (_git(repo, "rev-parse", "HEAD^{tree}") or "").strip()
    return "%s+avocado.%s" % (found[0], tree[:12]) if tree else fallback


def _series_dirs(patch_root):
    """{repo name: (series dir name, [patch basenames in order])}."""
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
                result[repo] = (found[0], [l.split(" #")[0].strip() for l in f
                                           if l.strip() and not l.startswith("#")])
    return result


def series(patch_root):
    """{repo name: [patch basenames in order]} from kas/patches/<repo>/<series>/series.

    A repo carries at most one series per release branch; more than one is an error.
    """
    return {repo: names for repo, (_, names) in _series_dirs(patch_root).items()}


def _ours(path, repo, sdir):
    """True when a kas-applied patch path is from meta-avocado's series for repo.

    Matched on the trailing kas/patches/<repo>/<series>/ components rather than
    the absolute path, which depends on where kas put the checkout. Patches a
    product kas file adds to the same layer live elsewhere and are not ours.
    """
    parts = os.path.normpath(path).split(os.sep)
    return parts[-5:-1] == ["kas", "patches", repo, sdir]


def check(patch_root, repo_dirs):
    """Problems (list of str) and warnings (list of str) for the patched repos.

    repo_dirs maps a repo name (the kas repo id, e.g. "openembedded-core") to
    its checkout. A series whose repo is not in the build is ignored. Only the
    kas commits from meta-avocado's series are compared: a product's own kas
    patches on the same layer, and commits made on top of the kas patches, are
    allowed (the latter with a warning).
    """
    problems, warnings = [], []
    for name, (sdir, want) in _series_dirs(patch_root).items():
        path = repo_dirs.get(name)
        if not path:
            continue
        found = _kas_commits(path)
        applied, local = (found[1], found[2]) if found else ([], 0)
        have = [os.path.basename(p) for p in applied if _ours(p, name, sdir)]
        if have != want:
            problems.append(
                "%s: kas applied %s, meta-avocado carries %s. kas skips patching when the "
                "checkout has uncommitted changes; drop them (or kas checkout "
                "--force-checkout) and rerun kas in %s." % (name, have or "nothing", want, path))
            continue
        if local:
            warnings.append("%s: %d local commit(s) on top of the kas patches in %s" % (name, local, path))
        if (_git(path, "status", "--porcelain", "--untracked-files=no") or "").strip():
            warnings.append("%s: local changes on top of the kas patches in %s" % (name, path))
    return problems, warnings


def kas_patched_repos(kas_root, layer_repo="meta-avocado"):
    """Every repo entry under kas_root that carries `patches:` from layer_repo.

    Yields (kas file, repo key, url, commit, [patch paths relative to the layer
    repo, in the order kas applies them]). kas applies the entries of `patches:`
    sorted by id, and a series directory in the order of its `series` file.
    """
    import yaml

    for dirpath, dirnames, filenames in os.walk(kas_root):
        dirnames.sort()
        for fn in sorted(filenames):
            if not fn.endswith(".yml"):
                continue
            kas_file = os.path.join(dirpath, fn)
            with open(kas_file) as f:
                conf = yaml.safe_load(f) or {}
            for key, repo in sorted((conf.get("repos") or {}).items()):
                if not isinstance(repo, dict) or not repo.get("patches"):
                    continue
                paths = []
                for pid in sorted(repo["patches"]):
                    entry = repo["patches"][pid]
                    if entry.get("repo") != layer_repo:
                        continue
                    paths.append(entry["path"])
                if paths:
                    yield kas_file, key, repo.get("url"), repo.get("commit"), paths


def _patch_files(layer_root, rel):
    """The patch files kas reads for one `patches:` path (a file or a series dir)."""
    path = os.path.join(layer_root, rel)
    if os.path.isfile(path):
        return [path]
    with open(os.path.join(path, "series")) as f:
        return [os.path.join(path, l.split(" #")[0].rstrip()) for l in f
                if not l.startswith("#") and l.strip()]


def apply_check(checkout, layer_root, rels):
    """Apply the patches as kas does (`git apply`, in order) to a clean checkout.

    Returns None when every patch applies, else (patch file, git's stderr) for
    the first one that does not. Leaves the checkout's working tree patched.
    """
    import subprocess

    for rel in rels:
        for patch in _patch_files(layer_root, rel):
            r = subprocess.run(["git", "apply", "--whitespace=nowarn", patch],
                               cwd=checkout, capture_output=True, text=True)
            if r.returncode:
                return patch, r.stderr.strip()
    return None
