"""The engine's view of the environment the oracle reads (stone provision hook)."""

import platform
import re
from dataclasses import dataclass
from typing import Mapping

from . import EngineError
from .toolchain import DEFAULT_PYTHONWARNINGS

_REQUIRED = (
    "AVOCADO_STONE_MANIFEST",
    "AVOCADO_STONE_BUILD_DIR",
    "AVOCADO_STONE_DATA_DIR",
)

_RCM_ID = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")

_CMDLINE_VARS = ("AVOCADO_KERNEL_CMDLINE", "AVOCADO_KERNEL_CMDLINE_EXTRA")


def dry_run_requested(environ: Mapping[str, str]) -> bool:
    """AVOCADO_PROVISION_DRY_RUN: exactly 1 means --prepare-only; unset or empty is a normal run.

    Any other value is refused, so a "0" or "true" cannot be read as either answer.
    """
    raw = environ.get("AVOCADO_PROVISION_DRY_RUN", "")
    if raw not in ("", "1"):
        raise EngineError(f"AVOCADO_PROVISION_DRY_RUN must be 1 or unset, not {raw!r}")
    return raw == "1"


_FLAG_TRUE = ("1", "true")
_FLAG_FALSE = ("", "0", "false")


def _flag(environ: Mapping[str, str], name: str) -> bool:
    """A boolean manifest field: 1 or true is on; unset, empty, 0 or false is off.

    true and false match in any case, as the manifests declare these fields
    boolean and the Desktop sends them as true or false. Any other value is
    refused, so a typo cannot quietly skip an erase.
    """
    raw = environ.get(name, "")
    if raw.lower() in _FLAG_TRUE:
        return True
    if raw.lower() in _FLAG_FALSE:
        return False
    raise EngineError(f"{name} must be 1, true, 0, false or unset (true and false in any case), not {raw!r}")


@dataclass(frozen=True)
class Config:
    manifest: str
    build_dir: str
    data_dir: str
    sdk_prefix: str
    sdk_arch: str
    cc: str
    profile: str
    sd_device: str
    kernel_image: str
    kernel_version: str
    kernel_cmdline: str
    kernel_cmdline_extra: str
    boardctl_target: str
    boardctl_serial: str
    pythonwarnings: str
    home: str
    erase_nvme: bool
    erase_emmc: bool
    erase_only: bool
    # None: AVOCADO_PROVISION_FORCE unset; True: 1; False: 0.
    force: bool | None = None
    # AVOCADO_PROVISION_NVME_PCI; empty when unset. Validated where it is used.
    nvme_pci: str = ""
    # AVOCADO_PROVISION_RCM_ID, already validated; empty when unset. Replaces the manifest's rcm_ids.
    rcm_id: str = ""


def from_environ(environ: Mapping[str, str]) -> Config:
    """Build a Config; the default SDK arch is the host's `platform.machine()`.

    Defaults follow the shell's `${VAR:-default}`, so an empty optional
    variable counts as unset. Required variables are checked before anything
    else so a refusal never follows partial work.
    """
    for name in _REQUIRED:
        if not environ.get(name):
            raise EngineError(f"{name} is not set")

    # Both values reach the root-run boot image helper, which replaces or
    # appends the kernel command line, so a control character or newline
    # would be read as more than arguments.
    for name in _CMDLINE_VARS:
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in environ.get(name, "")):
            raise EngineError(f"{name} contains a control character or a newline")

    force_raw = environ.get("AVOCADO_PROVISION_FORCE", "")
    if force_raw not in ("", "0", "1"):
        raise EngineError(f"AVOCADO_PROVISION_FORCE must be 1, 0 or unset, not {force_raw!r}")
    force = None if force_raw == "" else force_raw == "1"

    # An override that does not parse must stop the run: it names the one board that may be
    # flashed, so a typo that quietly matched nothing would read as no restriction.
    rcm_id = environ.get("AVOCADO_PROVISION_RCM_ID", "")
    if rcm_id and not _RCM_ID.fullmatch(rcm_id):
        raise EngineError(
            f"AVOCADO_PROVISION_RCM_ID must be a lowercase vendor:product pair such as 0955:7523, not {rcm_id!r}"
        )

    # The Jetson engine flashes the complete image only; staging for another task would flash the wrong thing.
    task = environ.get("AVOCADO_PROVISION_FWUP_TASK", "")
    if task not in ("", "complete"):
        raise EngineError(
            f"AVOCADO_PROVISION_FWUP_TASK must be complete or unset, not {task!r}: this engine supports only a complete flash"
        )

    dry_run_requested(environ)

    erase_nvme = _flag(environ, "ERASE_NVME")
    erase_emmc = _flag(environ, "ERASE_EMMC")
    erase_only = _flag(environ, "ERASE_ONLY")

    def opt(name: str, default: str = "") -> str:
        return environ.get(name) or default

    return Config(
        manifest=environ["AVOCADO_STONE_MANIFEST"],
        build_dir=environ["AVOCADO_STONE_BUILD_DIR"],
        data_dir=environ["AVOCADO_STONE_DATA_DIR"],
        sdk_prefix=opt("AVOCADO_SDK_PREFIX"),
        sdk_arch=opt("AVOCADO_SDK_ARCH", platform.machine()),
        cc=opt("CC"),
        profile=opt("AVOCADO_PROVISION_PROFILE", "tegraflash"),
        sd_device=opt("AVOCADO_PROVISION_SD_DEVICE"),
        kernel_image=opt("AVOCADO_PROVISION_KERNEL_IMAGE"),
        kernel_version=opt("AVOCADO_PROVISION_KERNEL_VERSION", "?"),
        kernel_cmdline=opt("AVOCADO_KERNEL_CMDLINE"),
        kernel_cmdline_extra=opt("AVOCADO_KERNEL_CMDLINE_EXTRA"),
        boardctl_target=opt("BOARDCTL_TARGET"),
        boardctl_serial=opt("BOARDCTL_SERIAL"),
        pythonwarnings=opt("PYTHONWARNINGS", DEFAULT_PYTHONWARNINGS),
        home=opt("HOME", "/root"),
        erase_nvme=erase_nvme,
        erase_emmc=erase_emmc,
        erase_only=erase_only,
        force=force,
        nvme_pci=opt("AVOCADO_PROVISION_NVME_PCI"),
        rcm_id=rcm_id or "",
    )
