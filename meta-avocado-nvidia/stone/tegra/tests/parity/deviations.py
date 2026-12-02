"""Registry of intended differences between the oracle and the engine.

Every normalizer rule in compare.py that is not a pure environmental
difference (sandbox path, generated PARTUUIDs, wrapper temp dir) must name one
of these deviations. Adding a rule that hides a difference not listed here
widens the comparator and is forbidden.
"""

import re

DEVIATIONS = {
    "root-check-first": "the engine checks for root before any USB action; the frozen oracle has no root check",
    "absolute-cpp-wrapper": "the engine's cpp wrapper execs an absolute path; the oracle's execs a bare cpp",
    "unknown-profile-refused": "the engine refuses an unknown profile name and lists the five accepted names; the oracle takes its default branch and flashes NVMe",
    "one-board-only": "the engine pins exactly one board and refuses several; lsusb calls are not compared",
    "carrier-values-literal": "the engine writes carrier values literally; the oracle writes them through a sed substitution where & and backslash sequences are special, so such values are corrupted",
    "boardctl-single-arguments": "the engine passes the boardctl target and serial as exactly one argument each; the oracle uses an unquoted expansion, so a value with whitespace splits into several arguments",
    "prepare-only": "the engine can stop after preparing the work directory; the oracle always flashes",
    "symlink-destination-replaced": "the engine replaces a symlink at a copy destination, and copies a staged boot.img link before the boot image helper rewrites it; the oracle's plain cp and the helper write through the link (cp refuses a dangling one)",
    "env-key-missing-refused": "the engine refuses when BOOTDEV, ROOTFS_DEVICE or EXTERNAL_ROOTFS_DRIVE has no line in .env.initrd-flash; the oracle's sed passes silently and flashes with the wrong boot device",
    "carrier-label-optional": "the engine proceeds when carrier.env has no CARRIER_LABEL line; the oracle aborts there (grep fails under set -e and pipefail)",
    "mkbootimg-missing-refused": "the engine refuses, naming the tool and the tools directory the manifest names, when avocado-tegra-bootimg or mkbootimg is missing or not executable there, where the oracle starts the boot image helper with an empty argument; a failing helper is likewise named by the engine and exits silently in the oracle",
    "tos-name-bare-filename": "the engine refuses a TOSIMGFILENAME that is empty, not a bare file name of A-Z a-z 0-9 . _ + - (. and .. included), set in any form but a plain column-0 assignment, or equal to the name another image is staged under, naming the file and value; the oracle uses the value as a path, so .. escapes the work directory and a collision replaces an image",
    "layout-placeholder-unique": "the engine refuses a layout where APPUUID or APPUUID_b occurs other than exactly once; the oracle's sed fills every occurrence, giving two partitions one GUID",
    "carrier-value-shell-safe": "the engine refuses a carrier key that is not a shell identifier and a carrier value containing a double quote, dollar sign, backtick, backslash or newline, naming the key and the file; the oracle writes them into files bash sources as root",
    "build-dir-locked": "the engine refuses to run while another provisioning run holds the lock on the same build directory; the oracle has no lock, so two runs restage one tree under each other",
    "env-file-missing-status": "a BSP without .env.initrd-flash makes the engine exit 1 with an error naming the file; the oracle exits 2",
    "recovery-pids-widened": "the engine counts the Thor and newer product ids 7819, 7919, 7026, 7226 and 7326 as recovery devices, so a board with one of them and no APX text is found; the oracle's check_rcm lists only ten ids",
    "cmdline-control-chars-refused": "the engine refuses a control character or newline in AVOCADO_KERNEL_CMDLINE or AVOCADO_KERNEL_CMDLINE_EXTRA, naming the variable; the oracle passes them to the root-run boot image helper",
    "required-image-refused": "the engine refuses, naming each file, when a manifest image it must flash (rootfs, var, initramfs, tegraflash_initramfs, tegraflash_esp, tegraflash_tos) has an absent key (tegraflash_tos included, all six are mandatory), is absent, not a regular file or empty (one refusal lists every absent key and every unusable file), has a value whose last path component is empty, . or .., or stages under the same name as another image (including the fixed esp.img and initrd-flash.img destinations); the oracle warns and flashes anyway",
    "partition-fit-refused": "the engine refuses, naming the image and the partition, when the rootfs or ESP image is larger than its partition in the layout the flash applies, or the staged ROOTFS_IMAGE, the APP and APP_b layout filenames or the esp filename name a file the engine did not measure, or a layout filename or staged image matches the flash's own <rootfs stem>.img rename pattern (read as a sed basic regex), or a partition other than APP and APP_b has a filename containing APPFILE, or a partition other than DATAPART_EXPAND one containing DATAFILE, or a non-kernel-dtb partition one containing DTB_FILE, or the layout has oem_sign set to true; the check reads the staged external-flash.xml.in and the flash may rewrite same-named partition filenames from the signed layouts; also checked under --prepare-only with no board; the oracle flashes it anyway",
    "recovery-id-pinned": "the engine refuses a recovery device whose USB id is not in the manifest's rcm_ids, naming both ids; the oracle flashes whichever board it finds",
    "env-append-newline": "when the NVMe pin has to be appended to a .env.initrd-flash whose last line has no newline, the engine starts a new line for ROOTFS_NVME_PCI; the oracle's echo >> glues it onto that line",
    "device-confirmation": "the engine asks the operator to retype the recovery device before an erasing flash, per the AVOCADO_PROVISION_FORCE decision table (1 skips; 0 retypes on a terminal, refuses without one; unset or empty retypes on a terminal, proceeds with a logged note without one; any other value is refused), naming the device node, and emmc whenever the staged env makes the flash erase it, and refusing when the staged ROOTFS_DEVICE or EXTERNAL_ROOTFS_DRIVE is not the profile's; the oracle flashes without asking",
    "path-filter": "the engine keeps only absolute PATH components, once, before any tool lookup, logs the dropped ones by name, and falls back to the system path when none is absolute; the oracle resolves tools through the PATH as given, so a relative or empty component can stand in for a tool",
    "unpinned-kernel-refused": "the engine refuses, naming AVOCADO_PROVISION_KERNEL_IMAGE and AVOCADO_PROVISION_ALLOW_UNPINNED_KERNEL, when no kernel image is pinned and the opt-out is not exactly 1, before staging or board contact; the oracle flashes the prebuilt boot.img",
    "unidentified-board-refused": "the engine refuses, naming AVOCADO_PROVISION_RCM_ID, before waiting for a board when the manifest declares no recovery ids and nothing else identifies the board (the force policy retypes the device on a terminal, otherwise refuses); the oracle flashes whichever board it finds",
    "rcm-id-override": "AVOCADO_PROVISION_RCM_ID, a lowercase vid:pid of four hex digits each, replaces the manifest's recovery id list at the wait and the recheck, and a malformed value is refused before anything is staged; the oracle has no such override",
    "dry-run-env-prepare-only": "AVOCADO_PROVISION_DRY_RUN=1 behaves as --prepare-only (no root check, no board contact, no prompt) and any other non-empty value is refused naming the variable and value; the oracle has no dry run",
    "fwup-task-refused": "the engine refuses, naming AVOCADO_PROVISION_FWUP_TASK and its value, when it is set to anything but complete, before staging; the oracle has no firmware update task and flashes a full image",
    "boot-tools-from-tools-dir": "the engine starts avocado-tegra-bootimg and mkbootimg by absolute path from the tools directory the manifest names and never consults PATH, so a same-named program earlier on PATH cannot stand in for them; the oracle looks them up through PATH",
    "force-policy-table": "AVOCADO_PROVISION_FORCE follows one decision table shared with the shell library's confirm-vectors.tsv: 1 skips the prompt, 0 retypes on a terminal and refuses without one, unset or empty retypes on a terminal and proceeds with a logged note without one, any other value is refused naming the variable and value; the oracle has no confirmation",
    "erase-flags-boolean": "ERASE_NVME, ERASE_EMMC and ERASE_ONLY accept 1 or true as on and unset, empty, 0 or false as off, with true and false in any case, and any other value is refused before staging with an error that gives the variable and the value; the oracle treats only exactly 1 as on and every other value as off",
    "carrier-unflashed-tree-refused": "the engine refuses, naming the files and CARRIER_ENV_DTBFILE, when the carrier slot ships a P3701 kernel tree other than the selected DTBFILE without shipping the selected one, or pins CHECK_BOARDSKU to a SKU other than the selected tree's without redirecting DTBFILE; the oracle copies the tree and flashes the selected one, so the carrier's tree is silently skipped",
    "boot-overlay-list-unreadable-refused": "the engine refuses, naming the file, line and variable, a BOOTCONTROL_OVERLAYS, PLUGIN_MANAGER_OVERLAYS or OVERLAY_DTB_FILE assignment in flashvars that it cannot read exactly, before any board contact; the oracle never reads these assignments",
    "devkit-camera-fragments-stripped": "with a carrier device tree in use, no carrier PLUGIN_MANAGER_OVERLAYS and no dynamic overlay of the carrier's own (one whose bytes differ from the BSP's copy; a byte-identical copy is still stripped), the engine removes the devkit camera fragments from the work directory's dynamic overlay and drops the camera-module overlays from the list, and warns that integrator-set properties are reset; the oracle flashes them unchanged",
    "modified-boot-overlay-refused": "the engine refuses when the dynamic overlay it stripped fails to apply in the device-tree replay, or when a kept fragment references a node inside a removed camera fragment; the oracle has no replay and flashes whatever the overlay holds",
}

# Wrapper text rule for deviation absolute-cpp-wrapper: the two wrappers must
# be identical once the target of the final `exec` line is masked.
_EXEC_LINE = re.compile(r'^exec \S+ "\$@"$', re.MULTILINE)


def normalize_cpp_wrapper(text: str) -> str:
    """Mask the exec target of a cpp wrapper (deviation absolute-cpp-wrapper)."""
    return _EXEC_LINE.sub('exec <CPP> "$@"', text)


def cpp_wrapper_equivalent(oracle_text: str, engine_text: str) -> bool:
    """True when the wrappers differ at most in the exec target.

    Requires the exec line to be present in both so a wrapper with no exec
    line cannot compare equal by accident.
    """
    return (
        _EXEC_LINE.search(oracle_text) is not None
        and _EXEC_LINE.search(engine_text) is not None
        and normalize_cpp_wrapper(oracle_text) == normalize_cpp_wrapper(engine_text)
    )
