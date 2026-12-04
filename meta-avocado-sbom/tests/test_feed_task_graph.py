#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0

"""What the feed tasks schedule, and the sysroot do_feed_scan gets from it.

OE-Core's extend_recipe_sysroot installs into a task's sysroot the
do_populate_sysroot of every task it reaches through tasks that are not sstate
tasks, as if each were a direct dependency. A feed task that waits for a feed
target's do_build therefore hands every task after it the sysroots of the
targets and of what their do_build waits for, and avocado-distro's
do_populate_sysroot is noexec, so there is no manifest to install and the task
fails. These tests build a small feed's task graph the way bitbake would from
this recipe's own task flags (recrdeptask and recideptask as runqueue.py
resolves them), then run OE-Core's own extend_recipe_sysroot and
setscene_depvalid for do_feed_scan, read from the pinned OE-Core named by
OE_CORE_LIB (its meta/lib).

  cd meta-avocado-sbom/tests && OE_CORE_LIB=<oe-core>/meta/lib \\
      PYTHONPATH=../lib python3 -m unittest test_feed_task_graph
"""

import os
import re
import tempfile
import textwrap
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECIPE = HERE.parent / "recipes-avocado" / "avocado-cve-report" / "avocado-cve-report.bb"
LAYERS = HERE.parent.parent
# The classes avocado-distro inherits that give its tasks mcdepends.
DISTRO_MC_CLASSES = [LAYERS / "meta-avocado-distro" / "classes" / "avocado-multikernel.bbclass",
                     LAYERS / "meta-avocado" / "classes" / "avocado-addon-feeds.bbclass"]
PN = "avocado-cve-report"
# scarthgap OE-Core has no recipe-level SPDX task, and every recipe's build is
# in its feed document; its recipe inherits this layer's avocado-nospdx.
LINE = ("scarthgap" if re.search(r"(?m)^inherit nopackages avocado-nospdx$", RECIPE.read_text())
        else "wrynose")
# The SPDX tasks OE-Core's image SBOM task asks for on each line.
IMAGE_SPDX_TASKS = {"wrynose": "do_create_recipe_spdx do_create_spdx do_create_package_spdx",
                    "scarthgap": "do_create_spdx do_create_package_spdx"}[LINE]

SSTATETASKS = "do_populate_sysroot do_package do_packagedata do_package_write_rpm " + \
    IMAGE_SPDX_TASKS
# Restored from sstate as well (deploy.bbclass, image.bbclass), but never
# staged into a sysroot.
DEPLOY_SSTATETASKS = ("do_deploy", "do_image_complete")
# The packages packagegroup-avocado-extra installs whose do_compile waits for
# an image's or a recipe's deploy.
IMAGE_PACKAGES = ("avocado-img-bootfiles", "avocado-img-rootfs", "avocado-img-initramfs",
                  "avocado-img-var")
# BASE_DEFAULT_DEPS: the cross compiler, its libraries and the libc, staged for
# every target recipe that does not set INHIBIT_DEFAULT_DEPS.
DEFAULT_DEPS = ("gcc-cross", "libgcc", "glibc")


class Fatal(Exception):
    pass


class SkipRecipe(Exception):
    pass


def oe_meta():
    lib = os.environ.get("OE_CORE_LIB")
    return Path(lib).parent if lib else None


# --- The recipe's own task flags --------------------------------------------

class Data:
    def __init__(self, **values):
        self.values = values
        self.flags = {}
        self.tasks = []

    def getVar(self, name, expand=True):
        return self.values.get(name)

    def getVarFlag(self, var, flag, expand=True):
        return self.values.get("%s[%s]" % (var, flag))

    def appendVarFlag(self, var, flag, value):
        self.flags[(var, flag)] = self.flags.get((var, flag), "") + value

    def setVarFlag(self, var, flag, value):
        self.flags[(var, flag)] = value


def anonymous_flags(path, **values):
    """The tasks and flags the anonymous python of a recipe or class sets."""
    m = re.search(r"^python \(\) \{\n(.*?)^\}", path.read_text(), re.M | re.S)
    d = Data(**values)

    def fatal(msg):
        raise Fatal(msg)
    bb = types.SimpleNamespace(
        fatal=fatal, warn=lambda msg: None, parse=types.SimpleNamespace(SkipRecipe=SkipRecipe),
        utils=types.SimpleNamespace(which=lambda path, name: ""),
        build=types.SimpleNamespace(
            addtask=lambda task, before, after, d: d.tasks.append((task, before, after)),
            deltask=lambda task, d: d.tasks.append(("deleted", task))))
    ns = {}
    exec("import re\ndef run(d, bb):\n"
         + textwrap.indent(textwrap.dedent(m.group(1)), "    "), ns)
    ns["run"](d, bb)
    return d


def recipe_flags(**values):
    """The tasks and flags the recipe's anonymous python sets."""
    return anonymous_flags(RECIPE, **values)


def recipe_default(name, path=RECIPE):
    """The value a recipe gives NAME with ?=, or None."""
    m = re.search(r'(?m)^%s \?= "([^"]*)"$' % name, path.read_text())
    return m.group(1) if m else None


def distro_mcdepends(values):
    """{avocado-distro task: mcdepends} as its classes set them for values."""
    found = {}
    for path in DISTRO_MC_CLASSES:
        for (task, flag), value in anonymous_flags(path, **values).flags.items():
            if flag == "mcdepends":
                found["avocado-distro:" + task] = value.split()
    return found


# The wiring that waited for a feed target's do_build, which failed in do_feed_scan.
def target_build_wiring(d):
    d.flags = {k: v for k, v in d.flags.items()
               if k[0] not in ("do_feed_sbom", "do_feed_builds", "do_feed_targets")}
    d.tasks = [t for t in d.tasks if t[0] not in ("do_feed_builds", "do_feed_targets")]
    d.flags[("do_feed_sbom", "depends")] = " avocado-distro:do_build"
    d.flags[("do_feed_sbom", "recrdeptask")] = " " + IMAGE_SPDX_TASKS
    if d.values.get("AVOCADO_MULTIKERNEL_MC_RECIPES"):
        d.flags[("do_feed_sbom", "depends")] += " avocado-distro:do_multikernel_merge"
    return d


# --- A small feed -----------------------------------------------------------

class Graph:
    """tid -> set of tids it depends on, tid being "<pn>:<task>"."""

    def __init__(self):
        self.deps = {}
        self.noexec = set()
        self.nostamp = set()
        # tid -> (recrdeptask task names, recideptask tid or None)
        self.recursive = {}

    def add(self, tid, *deps):
        self.deps.setdefault(tid, set()).update(deps)
        for dep in deps:
            self.deps.setdefault(dep, set())

    def add_each(self, tid, pns, task):
        # deptask/rdeptask: an edge to each recipe's task, where it has one.
        # Recipes are added before the recipes that depend on them.
        self.add(tid, *[t for t in ("%s:%s" % (pn, task) for pn in pns) if t in self.deps])

    def packaging(self, pn, rdepends, write_depends):
        # package_rpm.bbclass: do_package_write_rpm[rdeptask] = "do_packagedata",
        # and [depends] on the do_populate_sysroot of PACKAGE_WRITE_DEPS.
        self.add(pn + ":do_packagedata", pn + ":do_package")
        self.add(pn + ":do_package_write_rpm", pn + ":do_packagedata",
                 *["%s:do_populate_sysroot" % dep for dep in write_depends])
        self.add_each(pn + ":do_package_write_rpm", rdepends, "do_packagedata")

    def target(self, pn, depends=(), compiled=False, rdepends=(), write_depends=(),
               default_deps=True):
        dep_sysroots = ["%s:do_populate_sysroot" % dep for dep in depends]
        self.add(pn + ":do_fetch")
        self.add(pn + ":do_unpack", pn + ":do_fetch")
        self.add(pn + ":do_patch", pn + ":do_unpack")
        self.add(pn + ":do_prepare_recipe_sysroot", pn + ":do_fetch",
                 *(default_sysroots() if default_deps else []), *dep_sysroots)
        self.add(pn + ":do_configure", pn + ":do_patch", pn + ":do_prepare_recipe_sysroot")
        self.add(pn + ":do_compile", pn + ":do_configure")
        self.add(pn + ":do_install", pn + ":do_compile")
        self.add(pn + ":do_populate_sysroot", pn + ":do_install")
        self.add(pn + ":do_package", pn + ":do_install")
        self.packaging(pn, rdepends, write_depends)
        self.spdx(pn, depends, package=True, rdepends=rdepends)
        self.add(pn + ":do_build", pn + ":do_populate_sysroot", pn + ":do_package_write_rpm",
                 pn + ":do_create_package_spdx")

    def packagegroup(self, pn, rdepends, spdx):
        # packagegroup.bbclass deletes the build tasks; nospdx the SPDX ones.
        self.add(pn + ":do_package")
        self.packaging(pn, rdepends, ())
        self.add(pn + ":do_build", pn + ":do_package_write_rpm")
        if spdx:
            if LINE == "wrynose":
                self.add(pn + ":do_create_recipe_spdx")
            self.add(pn + ":do_create_spdx", pn + ":do_package", pn + ":do_packagedata",
                     *([pn + ":do_create_recipe_spdx"] if LINE == "wrynose" else []))
            self.add(pn + ":do_create_package_spdx", pn + ":do_create_spdx")
            self.add_each(pn + ":do_create_package_spdx", rdepends, "do_create_spdx")
            self.add(pn + ":do_build", pn + ":do_create_package_spdx")

    def image(self, pn, installs, packages_only=True):
        # do_rootfs[recrdeptask] (image.bbclass, rootfs_rpm.bbclass) over what
        # it installs, and do_build[rdeptask]. An image's SPDX tasks follow
        # only its noexec fetch-to-install chain, never do_rootfs; left out.
        self.add(pn + ":do_rootfs")
        self.add_each(pn + ":do_rootfs", installs, "do_packagedata")
        self.add_each(pn + ":do_rootfs", installs, "do_package_write_rpm")
        self.recursive[pn + ":do_rootfs"] = (("do_packagedata", "do_package_write_rpm"), None)
        if packages_only:
            self.add(pn + ":do_image_complete", pn + ":do_rootfs")
        else:
            self.add(pn + ":do_image", pn + ":do_rootfs")
            self.add(pn + ":do_image_complete", pn + ":do_image")
        self.add(pn + ":do_build", pn + ":do_image_complete")
        self.add_each(pn + ":do_build", installs, "do_package_write_rpm")

    def native(self, pn, depends=(), fetch_depends=()):
        self.add(pn + ":do_fetch", *fetch_depends)
        self.add(pn + ":do_unpack", pn + ":do_fetch")
        self.add(pn + ":do_patch", pn + ":do_unpack")
        self.add(pn + ":do_prepare_recipe_sysroot", pn + ":do_fetch",
                 *["%s:do_populate_sysroot" % dep for dep in depends])
        self.add(pn + ":do_configure", pn + ":do_patch", pn + ":do_prepare_recipe_sysroot")
        self.add(pn + ":do_compile", pn + ":do_configure")
        self.add(pn + ":do_install", pn + ":do_compile")
        self.add(pn + ":do_populate_sysroot", pn + ":do_install")
        self.spdx(pn, depends, package=False)
        self.add(pn + ":do_build", pn + ":do_populate_sysroot", pn + ":do_create_spdx")

    def spdx(self, pn, depends, package, rdepends=()):
        # OE-Core's create-spdx-3.0: the recipe-level task (wrynose) has no
        # ordering but its build dependencies' own; the build task follows the
        # build; the package task waits for the runtime dependencies' build
        # task (do_create_package_spdx[rdeptask]).
        build = [pn + ":do_populate_sysroot", pn + ":do_patch"]
        if LINE == "wrynose":
            self.add(pn + ":do_create_recipe_spdx",
                     *["%s:do_create_recipe_spdx" % dep for dep in depends])
            build.append(pn + ":do_create_recipe_spdx")
        if package:
            build += [pn + ":do_package", pn + ":do_packagedata"]
        self.add(pn + ":do_create_spdx", *build,
                 *["%s:do_create_spdx" % dep for dep in depends])
        if package:
            self.add(pn + ":do_create_package_spdx", pn + ":do_create_spdx")
            self.add_each(pn + ":do_create_package_spdx", rdepends, "do_create_spdx")


def default_sysroots():
    return ["%s:do_populate_sysroot" % dep for dep in DEFAULT_DEPS]


def inhibits_default_deps(pn):
    """Whether this layer's meta-target recipe PN sets INHIBIT_DEFAULT_DEPS."""
    paths = list(LAYERS.glob("*/recipes-avocado/distro/%s.bb" % pn))
    assert len(paths) == 1, (pn, paths)
    return re.search(r'(?m)^INHIBIT_DEFAULT_DEPS = "1"$', paths[0].read_text()) is not None


def ships_no_spdx(pn):
    """Whether this layer's meta-target recipe PN inherits avocado-nospdx."""
    paths = list(LAYERS.glob("*/recipes-avocado/distro/%s.bb" % pn))
    assert len(paths) == 1, (pn, paths)
    return re.search(r"(?m)^inherit .*\bavocado-nospdx\b", paths[0].read_text()) is not None


def packagegroup_has_spdx(pn):
    """Whether this layer's packagegroup PN keeps its SPDX tasks: wrynose's
    inherit nospdx, scarthgap's (other than the SDK's) do not."""
    paths = list(LAYERS.glob("*/recipes-avocado/*/%s*.bb" % pn))
    assert len(paths) == 1, (pn, paths)
    return re.search(r"(?m)^inherit .*\b(avocado-)?nospdx\b", paths[0].read_text()) is None


def aggregator_spdx(g, pn):
    """A meta-target's own SPDX tasks, as create-spdx-3.0 adds them to any
    recipe that does not inherit nospdx: its build task follows the build."""
    if ships_no_spdx(pn):
        return
    build = [pn + ":do_populate_sysroot"]
    if LINE == "wrynose":
        g.add(pn + ":do_create_recipe_spdx")
        build.append(pn + ":do_create_recipe_spdx")
    g.add(pn + ":do_create_spdx", *build)
    g.add(pn + ":do_create_package_spdx", pn + ":do_create_spdx")


def feed_graph():
    """A feed: avocado-distro builds avocado-core (one package recipe, foo, and
    the kernel), avocado-stone, whose bundle follows the kernel's deploy and
    the images, the rootfs and initramfs images (both installing foo), and the
    packages-only image avocado-pkg-extra; avocado-stone's and avocado-distro's
    do_populate_sysroot are noexec. The image installs
    packagegroup-avocado-extra, which installs systemd, whose packaging runs
    qemuwrapper-cross (PACKAGE_WRITE_DEPS), avocado-hitl, which installs
    nfs-utils, which installs rpcbind (both build against libtirpc), and the
    image packages, whose do_compile waits for an image or a deploy:
    avocado-img-rootfs and -initramfs for their image's do_image_complete,
    avocado-img-var for avocado-image-var's do_deploy (package-image.bbclass),
    and avocado-img-bootfiles for avocado-stone's and the kernel's do_deploy.
    avocado-core's do_compile waits for avocado-runtime's, which installs the
    rootfs, initramfs and bootfiles packages."""
    g = Graph()
    for pn in DEFAULT_DEPS:
        g.native(pn)
    g.native("git-native")
    g.native("bar-native")
    g.native("kmod-native")
    g.native("btrfs-tools-native")
    g.native("stone-native")
    g.native("python3-native")
    g.native("python3-sbom-cve-check-native", ["python3-native"])
    g.native("db-native", fetch_depends=["git-native:do_populate_sysroot"])
    g.target("foo", ["bar-native"])
    g.target("linux-yocto", ["kmod-native"])
    g.target("libtirpc")
    g.target("rpcbind", ["libtirpc"])
    g.target("nfs-utils", ["libtirpc"], rdepends=["rpcbind"])
    g.target("qemuwrapper-cross")
    g.target("systemd", write_depends=["qemuwrapper-cross"])
    g.add("linux-yocto:do_deploy", "linux-yocto:do_install")
    g.add("linux-yocto:do_build", "linux-yocto:do_deploy")
    for pn in ("avocado-image-rootfs", "avocado-image-initramfs"):
        g.add(pn + ":do_prepare_recipe_sysroot", *default_sysroots())
        g.add(pn + ":do_rootfs", pn + ":do_prepare_recipe_sysroot")
        g.image(pn, ["foo"], packages_only=False)
    g.target("avocado-image-var", ["btrfs-tools-native"])
    g.add("avocado-image-var:do_deploy", "avocado-image-var:do_compile")
    for pn, dep in (("avocado-img-rootfs", "avocado-image-rootfs:do_image_complete"),
                    ("avocado-img-initramfs", "avocado-image-initramfs:do_image_complete"),
                    ("avocado-img-var", "avocado-image-var:do_deploy")):
        g.target(pn)
        g.add(pn + ":do_compile", dep)
    g.target("avocado-img-bootfiles", default_deps=False)
    g.add("avocado-img-bootfiles:do_compile", "avocado-stone:do_deploy", "linux-yocto:do_deploy")
    g.add("avocado-img-bootfiles:do_collect_artifacts", "avocado-img-bootfiles:do_compile")
    g.add("avocado-img-bootfiles:do_install", "avocado-img-bootfiles:do_collect_artifacts")
    for pn, rdepends in (("avocado-hitl", ["nfs-utils"]),
                         ("packagegroup-avocado-extra",
                          ["avocado-hitl", "systemd"] + list(IMAGE_PACKAGES))):
        g.packagegroup(pn, rdepends, packagegroup_has_spdx(pn))
    g.image("avocado-pkg-extra", ["packagegroup-avocado-extra"])
    g.target("avocado-runtime",
             rdepends=["avocado-img-rootfs", "avocado-img-initramfs", "avocado-img-bootfiles"])
    g.add("avocado-core:do_prepare_recipe_sysroot", *default_sysroots())
    g.add("avocado-core:do_configure", "avocado-core:do_prepare_recipe_sysroot")
    g.add("avocado-core:do_compile", "avocado-core:do_configure", "avocado-runtime:do_compile")
    g.add("avocado-core:do_install", "avocado-core:do_compile")
    g.add("avocado-core:do_populate_sysroot", "avocado-core:do_install")
    g.add("avocado-core:do_package", "avocado-core:do_install")
    g.add("avocado-core:do_packagedata", "avocado-core:do_package")
    g.add("avocado-core:do_build", "avocado-core:do_populate_sysroot",
          "foo:do_package_write_rpm", "linux-yocto:do_package_write_rpm")
    g.add("avocado-stone:do_fetch")
    g.add("avocado-stone:do_unpack", "avocado-stone:do_fetch")
    g.add("avocado-stone:do_patch", "avocado-stone:do_unpack")
    g.add("avocado-stone:do_prepare_recipe_sysroot", "avocado-stone:do_fetch",
          *default_sysroots(), "stone-native:do_populate_sysroot",
          "avocado-img-var:do_populate_sysroot", "avocado-img-rootfs:do_populate_sysroot")
    g.add("avocado-stone:do_configure", "avocado-stone:do_patch",
          "avocado-stone:do_prepare_recipe_sysroot")
    g.add("avocado-stone:do_compile", "avocado-stone:do_configure", "avocado-core:do_compile",
          "avocado-image-initramfs:do_image_complete", "avocado-image-rootfs:do_image_complete",
          "avocado-image-var:do_deploy", "linux-yocto:do_deploy")
    g.add("avocado-stone:do_deploy", "avocado-stone:do_compile")
    g.add("avocado-stone:do_stone_validate", "avocado-stone:do_deploy",
          "stone-native:do_populate_sysroot")
    g.add("avocado-stone:do_stone_bundle", "avocado-stone:do_stone_validate",
          "stone-native:do_populate_sysroot")
    g.add("avocado-stone:do_populate_sysroot", "avocado-stone:do_compile")
    g.add("avocado-stone:do_build", "avocado-stone:do_populate_sysroot",
          "avocado-stone:do_deploy", "avocado-stone:do_stone_bundle")
    g.add("avocado-distro:do_prepare_recipe_sysroot",
          *([] if inhibits_default_deps("avocado-distro") else default_sysroots()))
    g.add("avocado-distro:do_configure", "avocado-distro:do_prepare_recipe_sysroot")
    g.add("avocado-distro:do_multikernel_merge", "avocado-distro:do_configure")
    g.add("avocado-distro:do_compile", "avocado-distro:do_configure",
          "avocado-distro:do_multikernel_merge", "avocado-core:do_build",
          "avocado-stone:do_build", "avocado-pkg-extra:do_build",
          "avocado-image-rootfs:do_build", "avocado-image-initramfs:do_build")
    g.add("avocado-distro:do_install", "avocado-distro:do_compile")
    g.add("avocado-distro:do_populate_sysroot", "avocado-distro:do_install")
    g.add("avocado-distro:do_build", "avocado-distro:do_compile",
          "avocado-distro:do_populate_sysroot")
    g.noexec |= {"avocado-distro:do_populate_sysroot", "avocado-stone:do_populate_sysroot"}
    g.nostamp |= {"avocado-stone:do_deploy", "avocado-stone:do_stone_validate",
                  "avocado-stone:do_stone_bundle", "avocado-core:do_build",
                  "avocado-distro:do_compile", "avocado-distro:do_build"}
    for pn in ("avocado-distro", "avocado-stone", "avocado-core"):
        aggregator_spdx(g, pn)
    return g


def add_recipe(g, d):
    """avocado-cve-report's tasks as bitbake builds them from the flags."""
    providers = {"virtual/kernel": "linux-yocto"}

    def tid(dep):
        pn, task = dep.rsplit(":", 1)
        return "%s:%s" % (providers.get(pn, pn), task)

    g.add(PN + ":do_cve_report")
    g.add(PN + ":do_rpm_manifest", PN + ":do_cve_report")
    g.add(PN + ":do_build", PN + ":do_cve_report", PN + ":do_rpm_manifest")
    for entry in d.tasks:
        if entry[0] == "deleted":
            continue
        task, before, after = entry
        g.add(PN + ":" + task, *([PN + ":" + after] if after else []))
        if before:
            g.add(PN + ":" + before, PN + ":" + task)
    for (task, flag), value in d.flags.items():
        if flag == "depends":
            g.add(PN + ":" + task, *[tid(dep) for dep in value.split()])
        if flag == "nostamp" and value == "1":
            g.nostamp.add(PN + ":" + task)
    # bitbake pools the mcdepends of every recipe in a multiconfig's task data
    # (taskdata.py add_mcdepends) and gives each task that has the flag the
    # whole pool (runqueue.py add_mc_dependencies), before any recursion.
    # avocado-distro is in the pool through do_feed_targets. Another
    # multiconfig's task is a node "mc:<mc>:<pn>:<task>" with no edges of its
    # own, left out of BB_TASKDEPDATA as runqueue.py filtermcdeps does.
    holders = distro_mcdepends(d.values)
    holders.update((PN + ":" + task, value.split())
                   for (task, flag), value in d.flags.items() if flag == "mcdepends")
    pool = {"mc:%s:%s:%s" % tuple(dep.split(":")[2:]) for deps in holders.values()
            for dep in deps}
    for holder in holders:
        g.add(holder, *pool)
    # Each of those recipes has SPDX tasks of its own there, which a recursive
    # flag reaching it would ask for: runqueue.py does not filter recursion by
    # multiconfig.
    for tid in pool:
        for task in IMAGE_SPDX_TASKS.split():
            g.add(tid.rsplit(":", 1)[0] + ":" + task)

    # OE-Core's base.bbclass gives every do_build a recrdeptask, unless the
    # recipe replaces it.
    flags = {("do_build", "recrdeptask"): " do_deploy"}
    flags.update(d.flags)
    for (task, flag), value in flags.items():
        if flag == "recrdeptask" and value.split():
            idep = flags.get((task, "recideptask"))
            g.recursive[PN + ":" + task] = (value.split(), PN + ":" + idep if idep else None)
    resolve_recursive(g)
    return g


def resolve_recursive(g):
    """recrdeptask and recideptask as runqueue.py resolves them (Part B): a
    recursive task gets the named tasks of every recipe that its dependencies,
    its recideptask task and that task's dependencies reach in the graph as it
    stood before any recursion (cumulativedeps), repeated until nothing is
    added, and the named tasks a recursive dependency of it was given."""
    static = {tid: set(deps) for tid, deps in g.deps.items()}
    cumulative = {}

    def recipes_reached(tid):
        if tid not in cumulative:
            seen, todo = set(), [tid]
            while todo:
                for dep in static[todo.pop()]:
                    if dep not in seen:
                        seen.add(dep)
                        todo.append(dep)
            cumulative[tid] = {t.rsplit(":", 1)[0] for t in seen}
        return cumulative[tid]

    changed = True
    while changed:
        changed = False
        for me, (names, idep) in g.recursive.items():
            total = set(g.deps[me])
            if idep:
                total |= {idep} | g.deps[idep]
            pns = set().union(*[recipes_reached(t) for t in total])
            new = {"%s:%s" % (pn, name) for pn in pns for name in names}
            for dep in g.deps[me] & set(g.recursive):
                new |= {t for t in g.deps[dep] if t.rsplit(":", 1)[1] in names}
            new = {t for t in new if t != me and t in g.deps} - g.deps[me]
            if new:
                g.deps[me] |= new
                changed = True


def scheduled(g, avoiding=()):
    """The tasks 'bitbake avocado-cve-report' keeps: what its do_build reaches
    (without passing through any task in AVOIDING)."""
    keep = {PN + ":do_build"}
    todo = [PN + ":do_build"]
    while todo:
        for dep in g.deps[todo.pop()]:
            if dep not in keep and dep not in avoiding:
                keep.add(dep)
                todo.append(dep)
    return keep


def warm_run(g):
    """The tasks the report run executes on a tree whose sstate holds every
    earlier result, without hash equivalence: bitbake restores an sstate task
    whose hash it finds, and then needs none of its dependencies. A nostamp
    task's hash carries a new taint on every run (siggen.py), and so does the
    hash of every task that depends on it, so none of them is ever found."""
    tainted = {}

    def is_tainted(tid):
        if tid not in tainted:
            tainted[tid] = False
            tainted[tid] = tid in g.nostamp or any(is_tainted(dep) for dep in g.deps[tid])
        return tainted[tid]

    restorable = set(SSTATETASKS.split()) | set(DEPLOY_SSTATETASKS)
    run, todo = set(), [PN + ":do_build"]
    while todo:
        tid = todo.pop()
        if tid in run:
            continue
        run.add(tid)
        todo.extend(dep for dep in g.deps[tid]
                    if not (dep.rsplit(":", 1)[1] in restorable and not is_tainted(dep)))
    return run


def taskdepdata(g, task):
    """BB_TASKDEPDATA for a task: every task it reaches, as bitbake lists them."""
    out = {}
    todo = [task]
    while todo:
        tid = todo.pop()
        if tid in out:
            continue
        pn, name = tid.rsplit(":", 1)
        deps = {t for t in g.deps[tid] if not t.startswith("mc:")}
        out[tid] = [pn, name, "/layers/%s.bb" % pn, deps, [pn],
                    "h-" + tid, "h-" + tid, "/layers/%s.bb" % pn]
        todo.extend(deps)
    return out


# --- OE-Core's own code -----------------------------------------------------

def oe_function(path, pattern):
    m = re.search(pattern, path.read_text(), re.M | re.S)
    assert m, "%s not found in %s" % (pattern, path)
    return m.group(1)


def run_extend_recipe_sysroot(g, task, noexec):
    """Run OE-Core's extend_recipe_sysroot for TASK of this recipe; returns the
    recipes whose do_populate_sysroot manifest it asked for, in order. A
    noexec do_populate_sysroot has no manifest, which fails as in OE-Core."""
    meta = oe_meta()
    staging = meta / "classes-global" / "staging.bbclass"
    sstate = meta / "classes-global" / "sstate.bbclass"
    asked = []

    def fatal(msg):
        raise Fatal(msg)

    def find_sstate_manifest(pn, fn, taskname, d, multilibs):
        asked.append(pn)
        if "%s:do_%s" % (pn, taskname) in noexec:
            raise Fatal("The sstate manifest for task '%s:%s' (multilib variant '') "
                        "could not be found." % (pn, taskname))
        return None, d

    class Lock:
        pass

    bb = types.SimpleNamespace(
        fatal=fatal, note=lambda *a: None, warn=lambda *a: None,
        debug=lambda *a: None, plain=lambda *a: None,
        utils=types.SimpleNamespace(
            lockfile=lambda path: Lock(), unlockfile=lambda lock: None,
            mkdirhier=lambda path: os.makedirs(path, exist_ok=True)),
        build=types.SimpleNamespace(clean_stamp=lambda *a: None))
    oe = types.SimpleNamespace(sstatesig=types.SimpleNamespace(
        find_sstate_manifest=find_sstate_manifest))
    ns = {"bb": bb, "oe": oe, "os": os}
    exec(oe_function(sstate, r"^(def setscene_depvalid\(.*?)(?=^\S)"), ns)
    body = oe_function(staging, r"^python extend_recipe_sysroot\(\) \{\n(.*?)^\}")
    exec("def extend_recipe_sysroot(d):\n" + body, ns)

    with tempfile.TemporaryDirectory() as tmp:
        values = {
            "BB_TASKDEPDATA": taskdepdata(g, PN + ":" + task),
            "BB_RUNTASK": task, "PN": PN, "WORKDIR": tmp,
            "STAGING_DIR": tmp + "/sysroots-components",
            "COMPONENTS_DIR": tmp + "/sysroots-components",
            "RECIPE_SYSROOT": tmp + "/recipe-sysroot",
            "RECIPE_SYSROOT_NATIVE": tmp + "/recipe-sysroot-native",
            "SSTATETASKS": SSTATETASKS, "SSTATE_EXCLUDEDEPS_SYSROOT": "",
        }

        class D:
            def getVar(self, name, expand=True):
                return values.get(name)

            def setVar(self, name, value):
                values[name] = value
        ns["extend_recipe_sysroot"](D())
    return asked


def gets_a_sysroot(d, task):
    # staging_taskhandler: a task whose depends name a do_populate_sysroot
    # runs extend_recipe_sysroot first.
    return "populate_sysroot" in (d.flags.get((task, "depends")) or "")


# An add-on feed beside the base feed (docs/addon-feeds.md).
ADDON = {"BBMULTICONFIG": "robotics", "AVOCADO_ADDON_FEEDS": "robotics",
         "AVOCADO_ADDON_RECIPES[robotics]": "ros-core"}
FEEDS = {
    "single kernel": {},
    "alternate kernels": {"AVOCADO_MULTIKERNEL_MC_RECIPES":
                          "jetson-rt:linux-yocto-rt jetson-rt:nvidia-kernel-oot"},
    # Raspberry Pi 5: the alternate kernel lists its compiled sources.
    "alternate kernel with compiled sources and an add-on": dict(
        ADDON, AVOCADO_MULTIKERNEL_MC_RECIPES="raspberrypi-6_6:linux-yocto"),
}


def feed_values(**extra):
    values = {"AVOCADO_CVE_SCOPE": "feed",
              "AVOCADO_FEED_SBOM_TARGETS": recipe_default("AVOCADO_FEED_SBOM_TARGETS"),
              "SBOM_CVE_CHECK_UPDATE_DB_DEPENDENCIES": " db-native:do_patch",
              "PREFERRED_PROVIDER_virtual/kernel": "linux-yocto",
              "SPDX_INCLUDE_COMPILED_SOURCES:pn-linux-yocto": "1"}
    values.update(extra)
    return values


class FeedFlagsTests(unittest.TestCase):
    """From the flags alone: no task a feed run schedules waits for another
    recipe's do_build, and only do_feed_scan, for the scanner and its
    databases, for a do_populate_sysroot."""

    SCHEDULED = ("do_feed_builds", "do_feed_sbom", "do_feed_scan", "do_cve_report",
                 "do_rpm_manifest")

    def test_report_tasks_wait_for_no_other_recipe_build_or_sysroot(self):
        for name, extra in FEEDS.items():
            with self.subTest(feed=name):
                d = recipe_flags(**feed_values(**extra))
                for task in self.SCHEDULED:
                    for flag in ("depends", "mcdepends"):
                        deps = (d.flags.get((task, flag)) or "").split()
                        self.assertFalse([dep for dep in deps if dep.endswith(":do_build")],
                                         (task, flag))
                        if task != "do_feed_scan":
                            self.assertFalse(
                                [dep for dep in deps if dep.endswith(":do_populate_sysroot")],
                                (task, flag))
                # bitbake gives a task with mcdepends every mcdepends of its
                # multiconfig, so none may carry any.
                self.assertFalse([k for k in d.flags if k[1] == "mcdepends"])
                self.assertEqual(
                    [dep for dep in d.flags[("do_feed_scan", "depends")].split()
                     if dep.endswith(":do_populate_sysroot")],
                    ["python3-sbom-cve-check-native:do_populate_sysroot"])

    def test_the_report_build_follows_no_recipe_recursively(self):
        # OE-Core's do_build[recrdeptask] would reach every feed recipe's
        # do_deploy through the SPDX tasks.
        for name, extra in FEEDS.items():
            with self.subTest(feed=name):
                d = recipe_flags(**feed_values(**extra))
                self.assertEqual(d.flags[("do_build", "recrdeptask")], "")

    def test_the_targets_build_is_only_read_never_scheduled(self):
        d = recipe_flags(**feed_values())
        holders = [k for k, v in d.flags.items()
                   if k[1] in ("depends", "mcdepends") and ":do_build" in v]
        self.assertEqual(holders, [("do_feed_targets", "depends")])
        # No task is ordered before or after it, so nothing reaches it.
        self.assertIn(("do_feed_targets", None, None), d.tasks)
        self.assertFalse([t for t in d.tasks if "do_feed_targets" in t[1:]])
        self.assertEqual(d.flags[("do_feed_sbom", "recideptask")], "do_feed_targets")
        # Its own recursion follows every runtime dependency, as an image's
        # do_rootfs does, for do_feed_sbom to read.
        self.assertEqual(d.flags[("do_feed_targets", "recrdeptask")], "do_package_write_rpm")


@unittest.skipUnless(oe_meta(), "OE_CORE_LIB not set")
class FeedSysrootTests(unittest.TestCase):
    """OE-Core's extend_recipe_sysroot over the modelled feed graph."""

    def sysroot(self, d):
        g = add_recipe(feed_graph(), d)
        self.assertTrue(gets_a_sysroot(d, "do_feed_scan"))
        return run_extend_recipe_sysroot(g, "do_feed_scan", feed_graph().noexec)

    def test_waiting_for_the_targets_build_fails_as_it_did(self):
        # Waiting for the target's do_build: avocado-distro's do_build behind do_feed_sbom
        # hands do_feed_scan the targets' sysroots, and avocado-distro's has no
        # manifest.
        for name, extra in FEEDS.items():
            with self.subTest(feed=name):
                d = target_build_wiring(recipe_flags(**feed_values(**extra)))
                with self.assertRaises(Fatal) as cm:
                    self.sysroot(d)
                self.assertIn("'avocado-distro:populate_sysroot'", str(cm.exception))

    def test_the_scan_gets_the_sysroot_it_had_before(self):
        # Before the SPDX dependencies, without the merge. Waiting for the merge
        # would stage avocado-distro's own sysroot dependencies into the scan;
        # it sets INHIBIT_DEFAULT_DEPS, so there are none.
        for name, extra in FEEDS.items():
            with self.subTest(feed=name):
                before = recipe_flags(**feed_values(**extra))
                before.flags = {k: v for k, v in before.flags.items()
                                if k[0] not in ("do_feed_sbom", "do_feed_builds",
                                                "do_feed_targets")}
                before.tasks = [t for t in before.tasks
                                if t[0] not in ("do_feed_builds", "do_feed_targets")]
                d = recipe_flags(**feed_values(**extra))
                self.assertEqual(sorted(self.sysroot(d)), sorted(self.sysroot(before)))
                if extra:
                    with_merge = merge_wiring(recipe_flags(**feed_values(**extra)))
                    self.assertFalse(set(DEFAULT_DEPS) & set(self.sysroot(with_merge)))
                self.assertIn("python3-sbom-cve-check-native", self.sysroot(d))
                self.assertIn("python3-native", self.sysroot(d))
                # Nor the cross toolchain and libc a recipe's default
                # dependencies stage.
                self.assertFalse({"avocado-distro", "avocado-core", "avocado-stone", "foo",
                                  "linux-yocto", "avocado-image-var", "avocado-runtime",
                                  *IMAGE_PACKAGES, *DEFAULT_DEPS} & set(self.sysroot(d)))


def merge_wiring(d):
    """The report run waiting for the multikernel merge, as it did."""
    d.appendVarFlag("do_feed_sbom", "depends", " avocado-distro:do_multikernel_merge")
    return d


def alt_document_wiring(d):
    """do_feed_sbom asking for the alternate kernels' build SPDX tasks through
    mcdepends, as it did."""
    for pair in d.values["AVOCADO_MULTIKERNEL_MC_RECIPES"].split():
        mc, recipe = pair.split(":")
        for task in ("do_create_spdx", "do_create_package_spdx"):
            d.appendVarFlag("do_feed_sbom", "mcdepends", " mc::%s:%s:%s" % (mc, recipe, task))
    return d


class FeedMulticonfigTests(unittest.TestCase):
    """The report run schedules no task of another multiconfig: an add-on
    feed's build or an alternate kernel's rebuild is the feed build's."""

    WITH_ADDON = "alternate kernel with compiled sources and an add-on"

    def kept(self, d):
        return scheduled(add_recipe(feed_graph(), d))

    def test_no_task_of_another_multiconfig_is_scheduled(self):
        for name, extra in FEEDS.items():
            with self.subTest(feed=name):
                kept = self.kept(recipe_flags(**feed_values(**extra)))
                self.assertFalse([t for t in kept if t.startswith("mc:")])

    def test_the_merge_or_one_mcdepends_would_bring_the_add_on_build(self):
        values = feed_values(**FEEDS[self.WITH_ADDON])
        for wiring in (merge_wiring, alt_document_wiring):
            with self.subTest(wiring=wiring.__name__):
                kept = self.kept(wiring(recipe_flags(**values)))
                self.assertIn("mc:robotics:ros-core:do_build", kept)
                self.assertIn("mc:raspberrypi-6_6:linux-yocto:do_build", kept)

    def test_the_targets_are_what_avocado_distro_waits_for(self):
        # avocado-distro's own tasks hold the mcdepends, so the targets are the
        # recipes its do_compile waits for, and must stay those.
        distro = (LAYERS / "meta-avocado-distro" / "recipes-avocado" / "distro"
                  / "avocado-distro.bb").read_text()
        self.assertRegex(distro, r'(?m)^do_compile\[depends\] \+= "\$\{AVOCADO_DISTRO_FEED_TASKS\}"$')
        tasks = re.search(r'(?ms)^AVOCADO_DISTRO_FEED_TASKS = "(.*?)"$', distro).group(1)
        waits = [t[:-len(":do_build")] for t in tasks.replace("\\\n", " ").split()]
        self.assertTrue(waits)
        self.assertTrue(all(t.endswith(":do_build") for t in tasks.replace("\\\n", " ").split()))
        self.assertEqual(recipe_default("AVOCADO_FEED_SBOM_TARGETS").split(), waits)

    def test_avocado_distro_as_a_target_would_bring_the_other_multiconfigs(self):
        values = feed_values(**FEEDS[self.WITH_ADDON])
        values["AVOCADO_FEED_SBOM_TARGETS"] = "avocado-distro"
        kept = self.kept(recipe_flags(**values))
        self.assertIn("mc:robotics:ros-core:do_create_recipe_spdx"
                      if LINE == "wrynose" else "mc:robotics:ros-core:do_create_spdx", kept)
        self.assertNotIn("mc:robotics:ros-core:do_build", kept)

    def test_the_model_reads_the_classes_mcdepends(self):
        self.assertEqual(distro_mcdepends(feed_values(**FEEDS[self.WITH_ADDON])), {
            "avocado-distro:do_multikernel_merge": ["mc::raspberrypi-6_6:linux-yocto:do_build"],
            "avocado-distro:do_compile": ["mc::robotics:ros-core:do_build"],
        })

    def test_an_alternate_kernel_with_compiled_sources_still_brings_the_build_graph(self):
        # Its build links resolve in this tree, through the default kernel's.
        d = recipe_flags(**feed_values(**FEEDS[self.WITH_ADDON]))
        self.assertIn(("do_feed_builds", "do_feed_sbom", None), d.tasks)
        kept = self.kept(d)
        self.assertIn("linux-yocto:do_create_spdx", kept)
        self.assertIn("kmod-native:do_create_spdx", kept)


class FeedScheduleTests(unittest.TestCase):
    """What the report run schedules from the modelled feed graph."""

    RECIPES = ("foo", "bar-native", "linux-yocto", "kmod-native", "gcc-cross")
    # nfs-utils is installed by a packagegroup that a packagegroup the image
    # installs installs, rpcbind by nfs-utils, libtirpc only builds the two,
    # and qemuwrapper-cross only runs in systemd's packaging.
    RUNTIME_ONLY = ("nfs-utils", "rpcbind", "libtirpc", "qemuwrapper-cross")
    DOCUMENT_TASK = {"wrynose": "do_create_recipe_spdx", "scarthgap": "do_create_spdx"}[LINE]
    BUILT_FOR_IMAGE_PACKAGES = {
        "scarthgap": {"avocado-image-rootfs:do_image_complete",
                      "avocado-image-initramfs:do_image_complete",
                      "avocado-image-var:do_deploy", "avocado-stone:do_deploy",
                      "linux-yocto:do_deploy"},
        "wrynose": set()}[LINE]
    IMAGE_TASKS = ("do_rootfs", "do_image", "do_image_complete", "do_deploy")

    def setUp(self):
        self.d = recipe_flags(**feed_values())
        self.g = add_recipe(feed_graph(), self.d)
        self.kept = scheduled(self.g)

    def test_a_recipe_the_feed_reaches_only_at_run_time_has_its_document_asked_for(self):
        sbom = self.g.deps[PN + ":do_feed_sbom"]
        for pn in self.RUNTIME_ONLY + ("systemd",):
            self.assertIn("%s:%s" % (pn, self.DOCUMENT_TASK), sbom)

    def test_without_following_run_time_dependencies_they_are_left_out(self):
        # bitbake reads do_feed_targets' graph as it stood before any
        # recursion, where only the image's direct install reaches packaging.
        d = recipe_flags(**feed_values())
        del d.flags[("do_feed_targets", "recrdeptask")]
        sbom = add_recipe(feed_graph(), d).deps[PN + ":do_feed_sbom"]
        self.assertIn("systemd:" + self.DOCUMENT_TASK, sbom)
        # scarthgap's packagegroups keep their SPDX tasks, whose recursion
        # follows the packages they install; nothing follows a packaging tool.
        left_out = (self.RUNTIME_ONLY if LINE == "wrynose" else ("qemuwrapper-cross",))
        for pn in self.RUNTIME_ONLY:
            self.assertEqual("%s:%s" % (pn, self.DOCUMENT_TASK) in sbom, pn not in left_out, pn)

    def test_every_document_the_feed_links_to_is_a_direct_dependency(self):
        # Restored from sstate only for a task that runs, so each one is.
        sbom = self.g.deps[PN + ":do_feed_sbom"]
        if LINE == "wrynose":
            for pn in self.RECIPES:
                self.assertIn(pn + ":do_create_recipe_spdx", sbom)
            for tid in ("linux-yocto:do_create_spdx", "linux-yocto:do_create_package_spdx",
                        "kmod-native:do_create_spdx"):
                self.assertIn(tid, self.g.deps[PN + ":do_feed_builds"])
        else:
            for pn in self.RECIPES:
                self.assertIn(pn + ":do_create_spdx", sbom)
            for pn in ("foo", "linux-yocto"):
                self.assertIn(pn + ":do_create_package_spdx", sbom)
        # The scanner is no part of the feed.
        self.assertFalse({t for t in self.kept if t.startswith("python3-native:do_create")})

    def test_only_the_kernel_brings_its_build_on_wrynose(self):
        # wrynose's feed document carries the builds of compiled-source
        # kernels only; scarthgap's carries every recipe's build.
        if LINE == "wrynose":
            self.assertNotIn("foo:do_create_spdx", self.kept)
            self.assertNotIn("bar-native:do_create_spdx", self.kept)
            self.assertEqual({t for t in self.kept if t.startswith("foo:")},
                             {"foo:do_create_recipe_spdx"})
        else:
            self.assertFalse([t for t in self.d.tasks if t[0] == "do_feed_builds"])
            self.assertIn("foo:do_compile", self.kept)

    def test_the_targets_own_tasks_are_not_scheduled(self):
        # No task of a feed target but wrynose's recipe-level SPDX task, which
        # follows no build, no recipe's do_build, and none of the stone tasks,
        # which bundle the images.
        targets = feed_values()["AVOCADO_FEED_SBOM_TARGETS"].split()
        # The model gives the images (avocado-pkg-*) no recipe-level task.
        modelled = {pn + ":do_create_recipe_spdx" for pn in targets
                    if pn + ":do_create_recipe_spdx" in self.g.deps}
        self.assertEqual({t for t in self.kept if t.rsplit(":", 1)[0] in targets},
                         modelled if LINE == "wrynose" else set())
        self.assertTrue(modelled or LINE == "scarthgap")
        self.assertEqual({t for t in self.kept if t.endswith(":do_build")}, {PN + ":do_build"})
        for tid in ("avocado-stone:do_stone_validate", "avocado-stone:do_stone_bundle",
                    "avocado-stone:do_populate_sysroot", "avocado-stone:do_create_spdx",
                    "avocado-pkg-extra:do_rootfs", PN + ":do_feed_targets"):
            self.assertNotIn(tid, self.kept)
        # scarthgap's build SPDX task follows each recipe's build.
        if LINE == "wrynose":
            self.assertNotIn("qemuwrapper-cross:do_populate_sysroot", self.kept)
        # Following run-time dependencies packages nothing: a package is
        # written only for an image's do_rootfs, which an image package's
        # build waits for (below).
        rootfs = {t for t in self.kept if t.endswith(":do_rootfs")}
        packaged = {t for t in self.kept if t.endswith(":do_package_write_rpm")}
        self.assertEqual(bool(packaged), LINE == "scarthgap")
        self.assertFalse(packaged & scheduled(self.g, avoiding=rootfs))

    def test_image_and_deploy_tasks_come_only_from_an_image_packages_build(self):
        # On scarthgap the feed asks for each image package's do_create_spdx,
        # which follows its build, whose do_compile waits for an image's
        # do_image_complete or a do_deploy: avocado-stone's among them.
        # wrynose asks for their recipe-level task only.
        reached = {t for t in self.kept if t.rsplit(":", 1)[1] in DEPLOY_SSTATETASKS}
        self.assertEqual(reached, self.BUILT_FOR_IMAGE_PACKAGES)
        compiles = {pn + ":do_compile" for pn in IMAGE_PACKAGES}
        if LINE == "scarthgap":
            self.assertLessEqual(compiles, self.kept)
        else:
            self.assertFalse(compiles & self.kept)
        # Through nothing else.
        self.assertFalse({t for t in scheduled(self.g, avoiding=compiles)
                          if t.rsplit(":", 1)[1] in self.IMAGE_TASKS})

    def test_a_warm_tree_restores_them_all_but_avocado_stones_deploy(self):
        # Each is an sstate task (OeCoreTaskOrderTests) and restores on a tree
        # whose sstate holds the feed build. avocado-stone's do_deploy is
        # nostamp, so it runs in every report run, as in every feed build, and
        # with it the tasks between it and the feed task waiting for
        # avocado-img-bootfiles' documents: that build, and the package SPDX
        # task of each recipe installing it. In a new build directory its
        # do_compile and that task's own build chain (avocado-core's and
        # avocado-runtime's do_compile, all empty) run too. Hash equivalence
        # restores avocado-img-bootfiles' tasks once the deploy's output
        # matches the last run's. db-native's fetch is the scanner database's.
        run = warm_run(self.g)
        image = {t for t in run if t.rsplit(":", 1)[1] in self.IMAGE_TASKS + (
            "do_package_write_rpm", "do_build", "do_stone_validate", "do_stone_bundle")}
        self.assertEqual(image - {PN + ":do_build"},
                         {"avocado-stone:do_deploy"} if LINE == "scarthgap" else set())
        self.assertEqual({t.rsplit(":", 1)[0] for t in run} - {PN, "db-native"},
                         {"avocado-stone", "avocado-core", "avocado-runtime",
                          "avocado-img-bootfiles", "packagegroup-avocado-extra"}
                         if LINE == "scarthgap" else set())
        self.assertEqual({t for t in run if t.rsplit(":", 1)[1] in IMAGE_SPDX_TASKS.split()},
                         {"avocado-img-bootfiles:do_create_spdx",
                          "avocado-img-bootfiles:do_create_package_spdx",
                          "avocado-runtime:do_create_package_spdx",
                          "packagegroup-avocado-extra:do_create_package_spdx"}
                         if LINE == "scarthgap" else set())

    def test_a_meta_target_with_a_build_spdx_task_ships_no_spdx_on_scarthgap(self):
        # On scarthgap the feed asks for every recipe's build SPDX task, and a
        # meta-target's follows its do_compile through the feed and images.
        for pn in ("avocado-distro", "avocado-stone"):
            self.assertEqual(ships_no_spdx(pn), LINE == "scarthgap", pn)

    def test_far_fewer_tasks_than_waiting_for_the_targets_build(self):
        wide = scheduled(add_recipe(feed_graph(), target_build_wiring(
            recipe_flags(**feed_values()))))
        self.assertLess(len(self.kept), len(wide))
        # Its SPDX recursion read the same graph, so it too missed the run-time
        # dependencies' documents; everything else kept is part of it.
        missed = {t.rsplit(":", 1)[0] for t in self.kept - {PN + ":do_feed_builds"} - wide}
        self.assertEqual(missed, set(self.RUNTIME_ONLY) if LINE == "wrynose"
                         else {"qemuwrapper-cross"})


def layer_file(pattern):
    paths = list(LAYERS.glob(pattern))
    assert len(paths) == 1, (pattern, paths)
    return paths[0].read_text()


class FixtureRecipeTests(unittest.TestCase):
    """The image packages and avocado-stone in the fixture, as their recipes
    declare them."""

    def test_the_image_packages_are_in_the_feed_and_wait_for_images_and_deploys(self):
        extra = layer_file("*/recipes-avocado/packagegroups/packagegroup-avocado-extra.bb")
        for pn in IMAGE_PACKAGES:
            self.assertRegex(extra, r"(?m)^  %s \\$" % pn)
        bootfiles = layer_file("*/recipes-avocado/packages/avocado-img-bootfiles.bb")
        for dep in ("avocado-stone:do_deploy", "virtual/kernel:do_deploy"):
            self.assertRegex(bootfiles, r'(?m)^do_compile\[depends\] \+= "%s"$' % dep)
        self.assertRegex(bootfiles, r"(?m)^addtask collect_artifacts after do_compile "
                                    r"before do_install$")
        self.assertRegex(bootfiles, r'(?m)^INHIBIT_DEFAULT_DEPS = "1"$')
        cls = layer_file("*/classes/package-image.bbclass")
        self.assertRegex(cls, r'(?m)^AVOCADO_PKG_IMG_DEPTASK \?= "do_image_complete"$')
        self.assertIn("d.setVarFlag('do_compile', 'depends', d.getVar('AVOCADO_PKG_IMG_RECIPE') "
                      "+ \":\" + d.getVar('AVOCADO_PKG_IMG_DEPTASK'))", cls)
        for pn, image, deptask in (("avocado-img-rootfs", "avocado-image-rootfs", None),
                                   ("avocado-img-initramfs", "avocado-image-initramfs", None),
                                   ("avocado-img-var", "avocado-image-var", "do_deploy")):
            text = layer_file("*/recipes-avocado/packages/%s.bb" % pn)
            self.assertRegex(text, r'(?m)^AVOCADO_PKG_IMG_RECIPE = "%s"$' % image)
            self.assertRegex(text, r"(?m)^inherit package-image$")
            if deptask:
                self.assertRegex(text, r'(?m)^AVOCADO_PKG_IMG_DEPTASK = "%s"$' % deptask)
            else:
                self.assertNotIn("AVOCADO_PKG_IMG_DEPTASK", text)

    def test_avocado_stones_deploy_waits_for_the_images_and_is_nostamp(self):
        stone = layer_file("*/recipes-avocado/distro/avocado-stone.bb")
        for dep in ("avocado-core:do_compile", "avocado-image-initramfs:do_image_complete",
                    "avocado-image-rootfs:do_image_complete", "avocado-image-var:do_deploy",
                    "virtual/kernel:do_deploy"):
            self.assertRegex(stone, r'(?m)^do_compile\[depends\] \+= "%s"$' % dep)
        self.assertRegex(stone, r"(?m)^addtask deploy after do_compile before do_build$")
        for task in ("do_deploy", "do_stone_validate", "do_stone_bundle"):
            self.assertRegex(stone, r'(?m)^%s\[nostamp\] = "1"$' % task)
        core = layer_file("*/recipes-avocado/distro/avocado-core.bb")
        self.assertRegex(core, r'(?m)^do_compile\[depends\] \+= "avocado-runtime:do_compile"$')


@unittest.skipUnless(oe_meta(), "OE_CORE_LIB not set")
class OeCoreTaskOrderTests(unittest.TestCase):
    """The parts of OE-Core the schedule above relies on."""

    def test_the_recipe_level_spdx_task_waits_only_for_its_own_kind(self):
        text = (oe_meta() / "classes" / "create-spdx-3.0.bbclass").read_text()
        if LINE == "scarthgap":
            self.assertNotIn("do_create_recipe_spdx", text)
            return
        self.assertRegex(text, r"(?m)^addtask do_create_recipe_spdx$")
        self.assertRegex(text,
                         r'(?m)^do_create_recipe_spdx\[deptask\] \+= "do_create_recipe_spdx"$')
        self.assertNotRegex(text, r"(?m)^do_create_recipe_spdx\[(depends|rdeptask)\]")

    def test_the_spdx_tasks_are_sstate_tasks_and_stop_the_sysroot_walk(self):
        text = (oe_meta() / "classes" / "create-spdx-3.0.bbclass").read_text()
        for task in IMAGE_SPDX_TASKS.split():
            self.assertRegex(text, r'(?m)^SSTATETASKS \+= "%s"$' % task)

    def test_deploy_and_image_completion_are_sstate_tasks(self):
        for path, task in (("deploy.bbclass", "do_deploy"), ("image.bbclass", "do_image_complete")):
            text = (oe_meta() / "classes-recipe" / path).read_text()
            self.assertRegex(text, r'(?m)^SSTATETASKS \+= "%s"$' % task)

    def test_a_task_with_a_sysroot_dependency_runs_extend_recipe_sysroot(self):
        text = (oe_meta() / "classes-global" / "staging.bbclass").read_text()
        self.assertIn('if task == "do_configure" or (deps and "populate_sysroot" in deps):',
                      text)


if __name__ == "__main__":
    unittest.main()
