# SPDX-License-Identifier: Apache-2.0
"""kas/ci/feed.yml: CI never loads it, so a renamed fragment would first show
up as a broken farm build. Every file it includes must exist.

Run with:
    python3 -m unittest discover -s meta-avocado/tests
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FEED = ROOT / "kas" / "ci" / "feed.yml"


class Feed(unittest.TestCase):
    def test_included_files_exist(self):
        files = re.findall(r"^\s*file:\s*(\S+)\s*$", FEED.read_text(), re.M)
        self.assertTrue(files, "kas/ci/feed.yml includes nothing")
        for file in files:
            self.assertTrue((ROOT / file).is_file(), f"kas/ci/feed.yml includes missing {file}")


if __name__ == "__main__":
    unittest.main()
