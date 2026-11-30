"""Carrier-BSP overlay (oracle lines 160-247)."""

import os
import re
from typing import Callable

from . import EngineError
from .files import merge_tree, read_text_preserving, write_text_replacing_link

_FV = "CARRIER_FV_"
_ENV = "CARRIER_ENV_"
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_UNSAFE = '"$`\\\n'
_P3701_TREE = re.compile(r"tegra234-p3737-0000\+p3701-[0-9]{4}-nv\.dtb")
_P3701_SKU = re.compile(r"p3701-([0-9]{4})-nv\.dtb")


def _strip_quotes(val: str, quotes: tuple[str, ...] = ('"', "'")) -> str:
    """Strip a leading and trailing double quote, then single quote, as the oracle does."""
    for quote in quotes:
        if val.startswith(quote):
            val = val[1:]
        if val.endswith(quote):
            val = val[:-1]
    return val


def _require_shell_safe(key: str, name: str, val: str, target: str) -> None:
    """Deviation carrier-value-shell-safe: both targets are sourced by bash as root.

    The value lands between double quotes, where a quote, `$`, a backtick or a
    backslash lets it run commands or end the string early.
    """
    if not _NAME.fullmatch(name):
        raise EngineError(f"carrier key {key} is not a shell variable name; refusing to write it into {target}")
    bad = next((c for c in val if c in _UNSAFE), None)
    if bad is not None:
        raise EngineError(
            f"carrier value of {key} contains {bad!r}, which the shell would act on; "
            f"refusing to write it into {target}"
        )


def _rewrite(path: str, name: str, val: str) -> bool:
    """Replace every `<name>=` line with `<name>="<val>"`; False when nothing matches.

    Plain string operations only: the oracle's sed template made `&` and
    backslash sequences in a value special, which is the listed deviation.
    """
    if not os.path.isfile(path):
        return False
    lines = read_text_preserving(path).split("\n")
    prefix = name + "="
    hit = False
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            lines[i] = f'{name}="{val}"'
            hit = True
    if hit:
        write_text_replacing_link(path, "\n".join(lines), encoding="utf-8", errors="surrogateescape", newline="")
    return hit


def apply_carrier(
    data_dir: str,
    carrier_name: str,
    work_dir: str,
    log: Callable[[str], None] = print,
) -> None:
    source = f"{data_dir}/{carrier_name}"
    if not os.path.isdir(source):
        log(f"Carrier-BSP source not found: {source} (skipping overlay)")
        return
    count = sum(
        1
        for entry in os.scandir(source)
        if entry.is_file(follow_symlinks=False) and entry.name != ".placeholder"
    )
    if count == 0:
        log("Carrier-BSP slot empty (no overrides; using MACHINE-baked defaults)")
        return
    log(f"Carrier-BSP overlay: {source} ({count} file(s))")
    merge_tree(source, work_dir)
    _apply_env(work_dir, log)
    _refuse_unflashed_trees(source, work_dir)


def _staged_value(work_dir: str, filename: str, name: str) -> str:
    """The value of `<name>=` in a staged flash variable file; "" when the file or the line is absent."""
    path = os.path.join(work_dir, filename)
    if not os.path.isfile(path):
        return ""
    for line in read_text_preserving(path).split("\n"):
        if line.startswith(name + "="):
            return _strip_quotes(line[len(name) + 1 :])
    return ""


def _selected_tree(work_dir: str) -> str:
    """The DTBFILE the flash will write, from the staged environment file; "" when absent.

    The one reader of the selected tree: the refusal below and the boot overlay stages
    all ask the staged file, which holds the stock value with the carrier's patches applied.
    """
    return _staged_value(work_dir, ".env.initrd-flash", "DTBFILE")


def _refuse_unflashed_trees(source: str, work_dir: str) -> None:
    """Deviation carrier-unflashed-tree-refused: refuse a carrier whose kernel tree the flash would skip.

    The flash writes the one tree DTBFILE names, and the helper no longer rewrites that
    name to the module's SKU. Two carrier shapes leave the carrier's intent unflashed with
    nothing else to say so, and both end here:

      * the carrier ships a P3701 tree under a name other than the selected one, and does
        not ship the selected one (typically a merged tree still under the old SKU 0000
        stock name);
      * the carrier pins CHECK_BOARDSKU to a SKU other than the selected tree's, without
        redirecting DTBFILE to that SKU's tree.
    """
    selected = os.path.basename(_selected_tree(work_dir))
    if not selected:
        return
    shipped = sorted(
        e.name for e in os.scandir(source) if e.is_file(follow_symlinks=False) or e.is_symlink()
    )
    stray = [n for n in shipped if n != selected and _P3701_TREE.fullmatch(n)]
    if stray and selected not in shipped:
        raise EngineError(
            f"carrier BSP ships {', '.join(stray)}, but the flash selects {selected}, which the carrier "
            f"does not ship, so {stray[0]} would not be flashed; shadow {selected} with the tree "
            f"(shipping both names works for every BSP), or set CARRIER_ENV_DTBFILE to {stray[0]} "
            "for a module of another SKU"
        )
    tree_sku = _P3701_SKU.search(selected)
    pin = _staged_value(work_dir, "flashvars", "CHECK_BOARDSKU")
    if tree_sku and pin and pin != tree_sku.group(1):
        raise EngineError(
            f"carrier BSP pins CHECK_BOARDSKU={pin}, but the flash selects {selected}, the tree for SKU "
            f"{tree_sku.group(1)}, and nothing rewrites the tree name to the module's SKU; set "
            f"CARRIER_ENV_DTBFILE to the tree for SKU {pin} (shipped in the carrier slot), or drop the pin"
        )


def carrier_label(env_text: str) -> str | None:
    """The first `CARRIER_LABEL=` value with double quotes stripped; None when no line matches."""
    for line in env_text.split("\n"):
        if line.startswith("CARRIER_LABEL="):
            return _strip_quotes(line[len("CARRIER_LABEL=") :], ('"',))
    return None


def carrier_patches(env_text: str, validate: bool = True) -> list[tuple[str, str, str]]:
    """`(target_file, name, value)` for each CARRIER_FV_/CARRIER_ENV_ line, in file order.

    A repeated name stays in the list so a caller applying in order gets last-wins.
    `validate=False` lets apply_carrier run the shell-safety refusal per entry as it
    applies it, so the lines before an unsafe one are still logged and rewritten.
    """
    patches = []
    for line in env_text.split("\n"):
        if line.startswith(_FV):
            target, prefix = "flashvars", _FV
        elif line.startswith(_ENV):
            target, prefix = ".env.initrd-flash", _ENV
        else:
            continue
        key, sep, rest = line.partition("=")
        val = _strip_quotes(rest if sep else line)
        name = key[len(prefix) :]
        if validate:
            _require_shell_safe(prefix + name, name, val, target)
        patches.append((target, name, val))
    return patches


def _apply_env(work_dir: str, log: Callable[[str], None]) -> None:
    carrier_env = os.path.join(work_dir, "carrier.env")
    if not os.path.isfile(carrier_env):
        return
    with open(carrier_env, encoding="utf-8", errors="surrogateescape") as fh:
        env_text = fh.read()

    label = carrier_label(env_text)
    if label:
        log(f"  Carrier: {label}")

    for target, name, val in carrier_patches(env_text, validate=False):
        key = (_FV if target == "flashvars" else _ENV) + name
        _require_shell_safe(key, name, val, target)
        if _rewrite(os.path.join(work_dir, target), name, val):
            log(f"  {target}: {name}={val}")
        else:
            log(f"  WARNING: {key} target not found in {target}; skipped")
