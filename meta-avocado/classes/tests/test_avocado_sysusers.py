"""Tests for the sysusers.d lines that avocado-sysusers.bbclass generates.

The class turns a recipe's USERADD_PARAM and GROUPADD_PARAM into
/usr/lib/sysusers.d/<pkg>.conf. These tests run the real sysusers_emit()
function, extracted from the class file, against stubs for bb and the
datastore, and check the lines it writes.

Run with: python3 -m unittest meta-avocado/classes/tests/test_avocado_sysusers.py
"""

import os
import re
import tempfile
import unittest

CLASS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "avocado-sysusers.bbclass"
)


class _Bb:
    class utils:
        @staticmethod
        def mkdirhier(path):
            os.makedirs(path, exist_ok=True)

    @staticmethod
    def note(msg):
        pass

    @staticmethod
    def warn(msg):
        raise AssertionError("bb.warn: %s" % msg)


class _Datastore:
    def __init__(self, values):
        self.values = dict(values)

    def getVar(self, name):
        return self.values.get(name)

    def appendVar(self, name, extra):
        self.values[name] = (self.values.get(name) or "") + extra


def _load_sysusers_emit():
    with open(CLASS_FILE, encoding="utf-8") as f:
        text = f.read()
    match = re.search(r"^python sysusers_emit\(\) \{\n(.*?)^\}\n", text, re.M | re.S)
    assert match, "python sysusers_emit() block not found in the class"
    source = "def sysusers_emit(d):\n" + match.group(1)
    namespace = {"bb": _Bb}
    exec(compile(source, CLASS_FILE, "exec"), namespace)
    return namespace["sysusers_emit"]


def generate(useradd=None, groupadd=None):
    """Run sysusers_emit() for one package and return its non-comment lines as field lists."""
    values = {
        "DISTRO_FEATURES": "systemd",
        "USERADD_PACKAGES": "pkg",
        "libdir": "/usr/lib",
    }
    if useradd is not None:
        values["USERADD_PARAM:pkg"] = useradd
    if groupadd is not None:
        values["GROUPADD_PARAM:pkg"] = groupadd
    with tempfile.TemporaryDirectory() as destroot:
        values["D"] = destroot
        _load_sysusers_emit()(_Datastore(values))
        out = os.path.join(destroot, "usr/lib/sysusers.d/pkg.conf")
        if not os.path.exists(out):
            return []
        with open(out, encoding="utf-8") as f:
            return [
                line.split()
                for line in f.read().splitlines()
                if line and not line.startswith("#")
            ]


class UseraddFlags(unittest.TestCase):
    def test_rpcbind_param_keeps_home_shell_and_system(self):
        # USERADD_PARAM of oe-core's rpcbind recipe, which uses long flags.
        lines = generate(
            useradd="--system --no-create-home --home-dir / "
            "--shell /bin/false --user-group rpc"
        )
        self.assertEqual(lines, [["u!", "rpc", "-", "-", "/", "/bin/false"]])

    def test_short_flags_are_unchanged(self):
        lines = generate(useradd="-r -u 450 -d /var/x -s /bin/false foo")
        self.assertEqual(lines, [["u!", "foo", "450", "-", "/var/x", "/bin/false"]])

    def test_long_uid_is_kept_not_replaced_by_a_random_one(self):
        lines = generate(useradd="--uid 500 foo")
        self.assertEqual(lines, [["u", "foo", "500", "-", "-", "-"]])

    def test_long_flag_with_equals_sign(self):
        lines = generate(useradd="--uid=501 --home=/srv/foo --shell=/sbin/nologin foo")
        self.assertEqual(lines, [["u", "foo", "501", "-", "/srv/foo", "/sbin/nologin"]])

    def test_long_supplementary_groups(self):
        lines = generate(useradd="--system --groups video,input foo")
        self.assertEqual(
            lines,
            [
                ["u!", "foo", "-", "-", "-", "-"],
                ["m", "foo", "video"],
                ["m", "foo", "input"],
            ],
        )


class GroupaddFlags(unittest.TestCase):
    def test_group_without_id(self):
        # GROUPADD_PARAM of the Tegra BSP's tegra-configs-udev.
        self.assertEqual(generate(groupadd="--system debug"), [["g", "debug", "-", "-"]])

    def test_long_gid_is_kept(self):
        self.assertEqual(
            generate(groupadd="--system --gid 985 debug"), [["g", "debug", "985", "-"]]
        )

    def test_short_gid_is_unchanged(self):
        self.assertEqual(generate(groupadd="-g 985 debug"), [["g", "debug", "985", "-"]])


if __name__ == "__main__":
    unittest.main()
