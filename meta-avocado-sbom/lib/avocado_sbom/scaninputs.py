# SPDX-License-Identifier: Apache-2.0

"""What a scan read and what it could not see, recorded beside the report
without changing it.

revisions() reads the commit each CVE database checkout is at. The database
recipes follow AUTOREV, so the same SBOM scanned a day later can give other
verdicts; the commits are what tie a report to the data behind it. They are
read when the report is written, from the checkouts its task depends on, which
are at the revision the scan's task hash was computed from, whether the scan
ran or came from sstate. A checkout that is not there is recorded as unknown,
with the reason, never guessed.

uncovered_boot_chain() names the AVOCADO_CVE_BOOT_CHAIN recipes that are not in
the scanned manifests. At image scope the SBOM is the rootfs's, and a boot
chain recipe reaches the device as deploy files, so it is not in it.
"""

import json
import os
import subprocess

# The sbom-cve-check-update-*-native recipes' SBOM_CVE_CHECK_DB_NAME.
DATABASES = ("nvd-fkie", "cvelist")


def revisions(db_dir, names=DATABASES):
    """{name: commit} for each database under db_dir. A database with no
    commit to read maps to None, and "unknown" then maps it to the reason."""
    revs = {}
    unknown = {}
    for name in names:
        path = os.path.join(db_dir or "", name)
        rev = None
        if not db_dir or not os.path.isdir(path):
            unknown[name] = "no checkout at %s" % path
        else:
            try:
                out = subprocess.run(
                    ["git", "-C", path, "rev-parse", "--verify", "HEAD"],
                    check=True, capture_output=True, text=True)
                rev = out.stdout.strip() or None
                if not rev:
                    unknown[name] = "git rev-parse printed nothing in %s" % path
            except OSError as e:
                unknown[name] = "cannot run git: %s" % e
            except subprocess.CalledProcessError as e:
                unknown[name] = "%s is not a git checkout: %s" % (
                    path, (e.stderr or "").strip() or "git rev-parse failed")
        revs[name] = rev
    if unknown:
        revs["unknown"] = unknown
    return revs


def manifest_recipes(manifests):
    """Recipe names the manifests carry an entry for, skipping what
    report.read_cve_data skips: a manifest that does not parse or whose
    "package" is not a list of objects, and an entry without a non-empty
    string name, a string version and an "issue" list of objects with a
    non-empty string id. The report counts those already."""
    names = set()
    for path in manifests:
        try:
            with open(path) as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        entries = doc.get("package") if isinstance(doc, dict) else None
        if not isinstance(entries, list) or not all(
                isinstance(e, dict) for e in entries):
            continue
        for entry in entries:
            name = entry.get("name")
            issues = entry.get("issue")
            if (isinstance(name, str) and name
                    and isinstance(entry.get("version", ""), str)
                    and isinstance(issues, list)
                    and all(isinstance(i, dict) and isinstance(i.get("id"), str)
                            and i["id"] for i in issues)):
                names.add(name)
    return names


def uncovered_boot_chain(manifests, boot_chain):
    """The boot_chain recipes, in order and once each, that no manifest
    scanned."""
    scanned = manifest_recipes(manifests)
    seen = set()
    out = []
    for name in boot_chain:
        if name not in scanned and name not in seen:
            seen.add(name)
            out.append(name)
    return out
