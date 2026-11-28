# SPDX-License-Identifier: Apache-2.0
"""kas/ci/feed.yml: the one file the build farm appends to build a feed.

CI never loads it (the parse job builds only the SDK container config), so a
renamed or removed fragment would first fail as a broken farm build. This
keeps its include list pointing at files that exist.

Run with:
    python3 -m unittest discover -s meta-avocado/tests
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FEED = ROOT / "kas" / "ci" / "feed.yml"


def includes(path):
    """(repo, file) for each `- repo: ... file: ...` include, in order."""
    return re.findall(r"^\s*-\s*repo:\s*(\S+)\s*\n\s*file:\s*(\S+)\s*$", path.read_text(), re.M)


class Feed(unittest.TestCase):
    def test_feed_builds_complete_sbom_and_mirrors(self):
        self.assertEqual(
            includes(FEED),
            [
                ("meta-avocado", "kas/feature/complete.yml"),
                ("meta-avocado", "kas/feature/sbom.yml"),
                ("meta-avocado", "kas/ci/mirrors.yml"),
            ],
        )

    def test_included_files_exist(self):
        for _, file in includes(FEED):
            self.assertTrue((ROOT / file).is_file(), f"kas/ci/feed.yml includes missing {file}")


if __name__ == "__main__":
    unittest.main()
