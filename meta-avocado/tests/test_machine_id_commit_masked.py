# SPDX-License-Identifier: Apache-2.0
"""systemd-machine-id-commit.service is masked on Avocado.

Avocado's root filesystem is read-only, so systemd bind-mounts a transient
/etc/machine-id from /run at boot. Once avocadoctl merges the configuration
extensions, /etc is an overlay with a throwaway (ephemeral) upper layer, so
the unit's ConditionPathIsReadWrite=/etc holds. If the unit then runs, it
writes the ID into that upper layer and drops the bind mount. The next
`avocadoctl refresh` discards the upper layer, and /etc/machine-id reads
empty until reboot: journalctl finds no journal, and networkd cannot make a
DHCPv6 DUID.

Nothing on Avocado can persist the ID through /etc, so the unit is masked
next to the systemd-sysext/confext units that avocadoctl replaces.

Run with:
    python3 -m unittest discover -s meta-avocado/tests
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BBAPPEND = ROOT / "meta-avocado-distro" / "recipes-core" / "systemd" / "systemd_%.bbappend"


def masked_units(text):
    return set(re.findall(
        r"^\s*ln -sf /dev/null \$\{D\}\$\{sysconfdir\}/systemd/system/(\S+)\s*$",
        text, re.M))


class MachineIdCommitMasked(unittest.TestCase):
    def test_machine_id_commit_is_masked(self):
        self.assertIn("systemd-machine-id-commit.service", masked_units(BBAPPEND.read_text()))

    def test_mask_runs_after_the_systemd_install(self):
        # The mask must be a do_install:append, or it lands nowhere.
        text = BBAPPEND.read_text()
        block = re.search(r"^do_install:append\s*\(\)\s*\{(.*?)^\}", text, re.S | re.M)
        self.assertIsNotNone(block, "no do_install:append in the systemd bbappend")
        self.assertIn("systemd-machine-id-commit.service", masked_units(block.group(1)))


if __name__ == "__main__":
    unittest.main()
