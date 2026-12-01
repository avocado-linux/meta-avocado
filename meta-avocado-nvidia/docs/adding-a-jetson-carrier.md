# Adding a new carrier to an existing Jetson SOM target

This guide walks through bringing up a new carrier board on top of an
existing SOM-targeted Yocto MACHINE in meta-avocado, without authoring a
new MACHINE config. The worked example is the Advantech ICAM-540 — an
Orin NX SOM in a custom Advantech carrier — running on top of the
generic `jetson-orin-nx` MACHINE.

## Why this pattern

Historically each Jetson product got its own Yocto MACHINE — one
per carrier-on-SOM combination (e.g. the now-retired
`avocado-jetson-agx-orin` and `avocado-icam-540`, each with
their own kas yml, stone manifest, and SDK-target hooks). That works,
but every new carrier required a fresh recipe set and customers
couldn't really add their own.

The new pattern splits the BSP at the SOM/carrier boundary:

- The Yocto MACHINE is **SOM-targeted** (e.g. `avocado-jetson-orin-nx`).
  It produces the comprehensive tegraflash BSP for every variant of
  the SOM family — meta-tegra ships every SKU's DTBs, BCT files, BPMP
  DTBs, SDRAM init dts, and pinmux dtsi in the same `tegraflash-bsp/`
  output. Selection is by reference, not by what's built.
- The **carrier** is a BSP extension under `bsp/<carrier>/`. It contributes:
  - a `stone/carrier-bsp/` overlay with carrier-specific files (DTB,
    BPMP DTB, BPMP firmware, etc.)
  - a `carrier.env` declaring which references in `flashvars` /
    `.env.initrd-flash` to retarget at provision time (DTB, pinmux,
    SDRAM BCT, ODMDATA, board ID/SKU, …)
  - regular extension content: kernel-module package list,
    `on_merge:` hooks, `modprobe:`, optional confext `overlay/etc/*`
    for hostname etc.

The same SOM MACHINE serves the reference DevKit (as one carrier
extension) and any number of custom carriers. Customers with their own
boards add `bsp/<my-carrier>/` and never touch the MACHINE config.

## Architecture

```
┌────────────────────────────────────────────────────────────┐
│ meta-avocado Yocto MACHINE: avocado-jetson-orin-nx         │
│   - require orin-nx.inc + devkit-wifi.inc                  │
│   - produces full P3768/P3767 tegraflash-bsp                │
│   - stone-jetson-orin-nx.json declares                      │
│     tegraflash_carrier_bsp: "carrier-bsp"                   │
└────────────────────────────────────────────────────────────┘
                            ▲
                            │ avocado.target = jetson-orin-nx
                            │
┌────────────────────────────────────────────────────────────┐
│ Carrier BSP extension: bsp/<carrier>/                       │
│   default_target: jetson-orin-nx                            │
│   stone_include_paths: [stone]                              │
│   stone/carrier-bsp/                                        │
│     ├── carrier.env  (CARRIER_FV_* / CARRIER_ENV_*)         │
│     ├── <custom DTB>.dtb                                    │
│     ├── <custom BPMP DTB>.dtb                               │
│     └── <custom BPMP firmware>.bin                          │
│   overlay/etc/hostname  (optional)                          │
│   packages: { kernel-module-*, … }                          │
└────────────────────────────────────────────────────────────┘
```

At avocado-cli build time, `stone create` walks `-i <input>` paths in
this order: extension first, runtime input dir, SDK stone dir last.
The carrier extension's `carrier-bsp/` wins over the empty stub the
Yocto build deploys (the stub exists only so the Yocto-time
`do_stone_validate` task passes — see
[recipes-bsp/tegraflash/tegraflash-bsp.bb](../recipes-bsp/tegraflash/tegraflash-bsp.bb)).

At provision time, the provisioning engine (`avocado_tegraflash`, see
[carrier.py](../stone/tegra/avocado_tegraflash/carrier.py)) overlays the
carrier-bsp/ files onto the staged tegraflash-bsp/ working directory (so
same-named files shadow MACHINE-baked defaults), reads `carrier.env`, and
applies the `CARRIER_FV_<NAME>` / `CARRIER_ENV_<NAME>` overrides to
`flashvars` and `.env.initrd-flash` before invoking `initrd-flash`.
[stone-provision-tegraflash.sh](../stone/tegra/stone-provision-tegraflash.sh)
is only the shim that starts the engine. Values are written literally, so
`&` and backslash sequences survive. A `carrier.env` should carry a
`CARRIER_LABEL` line: the engine prints it in the provision log when present.

## Step-by-step: adding a new carrier

The following walks through what was done for `bsp/icam-540/`.
Substitute your own carrier name and SOM-specific values.

### 1. Create the BSP extension directory

```
mkdir -p bsp/<my-carrier>/{stone/carrier-bsp,overlay/etc}
```

### 2. Author `bsp/<my-carrier>/avocado.yaml`

```yaml
default_target: jetson-orin-nx
supported_targets:
  - jetson-orin-nx

distro:
  release: 2024
  channel: edge

extensions:
  avocado-bsp-<my-carrier>:
    version: 0.1.0
    release: r0
    summary: Board support for <my-carrier> (carrier extension on jetson-orin-nx)
    license: <your license>
    url: <your repo URL>
    vendor: <your name>

    types:
      - sysext
      - confext

    # The carrier overlay files in stone/ are made available to stone
    # via stone_include_paths. Path is relative to this extension's
    # src_dir (= the root of your carrier repository).
    stone_include_paths:
      - stone

    # Optional confext overlay — anything here gets merged onto /
    # at runtime via systemd-confext. Use this for /etc/hostname,
    # /etc/udev/rules.d/, /etc/modules-load.d/, etc.
    overlay: overlay

    # Auto-load any kernel modules required at first boot.
    modprobe:
      - <module-1>

    # Shell commands run when the extension is merged at boot.
    on_merge:
      - udevadm control --reload
      - udevadm trigger --type=subsystems --action=add --settle
      - udevadm trigger --type=devices --action=add --settle
      - nvbootctrl verify

    # Carrier-specific kernel module packages. The shared Orin NX
    # base list lives in bsp/jetson-orin-nx/avocado.yaml — only add
    # what's *additional* for this carrier here.
    packages:
      kernel-module-<carrier-driver>: '*'
```

### 3. Create `bsp/<my-carrier>/stone/carrier-bsp/carrier.env`

This is the heart of the carrier override. Two generic knob shapes:

- `CARRIER_FV_<NAME>=value` — patches `<NAME>=value` in `flashvars`.
- `CARRIER_ENV_<NAME>=value` — patches `<NAME>=value` in `.env.initrd-flash`.
- `CARRIER_NVME_PCI=dddd:bb:dd.f` — pins the NVMe the `nvme` provision
  profile flashes, by PCIe address (for example `0005:01:00.0`). Without it
  the flash writes `nvme0n1`, whichever controller came up first, which on a
  carrier with two NVMe slots can be either disk. The engine hands it to
  `initrd-flash` as `ROOTFS_NVME_PCI`. `AVOCADO_PROVISION_NVME_PCI`
  overrides it for one run; a malformed value stops the provision.

Files referenced by name must exist in the merged BSP — either in the
MACHINE-baked `tegraflash-bsp/` (for variants meta-tegra already ships,
e.g. SKU-specific pinmux / sdram dtsi), or in this overlay alongside
`carrier.env` (for vendor-specific files not in upstream meta-tegra).

Worked example for the iCAM-540
([carrier.env](../../../bsp/icam-540/stone/carrier-bsp/carrier.env)):

```
CARRIER_LABEL="Advantech ICAM-540 (P3768-0000 + P3767-0001 Orin NX 8GB)"

# Kernel DTB — Advantech-specific (-nv suffix carries proper CSI/NVCSI
# for the ICAM500 camera). Shipped in this overlay (not in upstream
# meta-tegra), see step 4.
CARRIER_ENV_DTBFILE="tegra234-p3768-0000+p3767-0001-nv.dtb"

# BPMP DTB / firmware — Advantech variants. Shipped in this overlay.
CARRIER_FV_BPFDTB_FILE="tegra234-bpmp-3767-0001-3509-a02.dtb"
CARRIER_FV_BPF_FILE="bpmp_t234-TE980M-A1_prod.bin"

# Pinmux + pad-voltage dtsi — HDMI variants. Already in the
# MACHINE-baked tegraflash-bsp/, just retargeted here.
CARRIER_FV_PINMUX_CONFIG="tegra234-mb1-bct-pinmux-p3767-hdmi-a03.dtsi"
CARRIER_FV_PMC_CONFIG="tegra234-mb1-bct-padvoltage-p3767-hdmi-a03.dtsi"

# SDRAM init — SKU 0001. Default jetson-orin-nx is SKU 0000; without
# these the MB1 DRAM alias check fails with "Read/write mis-match".
CARRIER_FV_WB0SDRAM_BCT="tegra234-p3767-0001-wb0sdram-l4t.dts"
CARRIER_ENV_EMMC_BCTS="tegra234-p3767-0001-sdram-l4t.dts"

# EEPROM compare values — accept SKU 0001 SOM. Default MACHINE bakes
# 3767 / 0000; without these, signing aborts with "actual board SKU
# X does not match expected board SKU Y".
CARRIER_FV_CHECK_BOARDID="3767"
CARRIER_FV_CHECK_BOARDSKU="0001"
```

#### Common knobs reference

`flashvars` knobs (set via `CARRIER_FV_<NAME>`):

| Variable | Purpose |
|---|---|
| `CHECK_BOARDID`, `CHECK_BOARDSKU` | EEPROM compare values; mismatch aborts signing |
| `BPFDTB_FILE`, `BPF_FILE` | BPMP DTB and firmware; SOM-keyed |
| `PINMUX_CONFIG`, `PMC_CONFIG` | Pinmux + pad-voltage dtsi (often carrier-keyed for display variants) |
| `WB0SDRAM_BCT` | Warm-boot SDRAM init dts; SKU-specific |
| `MB2BCT_CFG`, `BR_CMD_CONFIG`, `DEV_PARAMS`, `DEV_PARAMS_B`, `DEVICEPROD_CONFIG`, `DEVICE_CONFIG`, `GPIOINT_CONFIG`, `MISC_CONFIG`, `PROD_CONFIG`, `SCR_CONFIG`, `PMIC_CONFIG`, `MINRATCHET_CONFIG`, `UPHY_CONFIG` | SOM/carrier-keyed BCT configs |
| `OVERLAY_DTB_FILE`, `PLUGIN_MANAGER_OVERLAYS`, `BOOTCONTROL_OVERLAYS` | Boot overlay lists: the DTBOs UEFI applies onto the flashed kernel tree at every boot. See "Boot overlays and device-tree overlay delivery" below |
| `RCM_UEFI_IMAGE`, `UEFI_IMAGE`, `TBCDTB_FILE` | Bootloader binaries / templates |

`.env.initrd-flash` knobs (set via `CARRIER_ENV_<NAME>`):

| Variable | Purpose |
|---|---|
| `DTBFILE` | Kernel DTB filename to flash |
| `EMMC_BCTS` | Primary SDRAM init dts (despite the name) |
| `ODMDATA` | UPHY lane / GBE config string |
| `BOOTDEV`, `LNXFILE`, `FLASH_HELPER` | Per-profile boot retargeting; the engine does not check these |
| `ROOTFS_IMAGE`, `DATAFILE` | Not retargetable under `avocado provision`: the engine refuses a `ROOTFS_IMAGE` other than the staged rootfs name and a `DATAFILE` other than the basename of the manifest `var` image |
| `ROOTFS_DEVICE`, `EXTERNAL_ROOTFS_DRIVE` | Set by the engine's boot-device step from the profile; the engine reads them back and refuses any value that differs, so do not set them in `carrier.env` |
| `NO_INTERNAL_STORAGE` | Not written by the engine. The BSP recipe or a carrier may set it; the engine only reads it, and it must be `0` or `1`. `1` keeps the flash off the internal eMMC. Unset or `0` makes the flash erase the eMMC, and the confirmation prompt then names `emmc` |

The engine reads `.env.initrd-flash` and `.presigning-vars` without executing them. A line that mentions `ROOTFS_IMAGE`, `ROOTFS_DEVICE`, `DATAFILE`, `EXTERNAL_ROOTFS_DRIVE`, `NO_INTERNAL_STORAGE` or `TOSIMGFILENAME` must stay a plain column-0 assignment (`KEY=value`) or a `$KEY` / `${KEY}` read; `export`, indentation, chains, `eval` and `source` forms are refused.

The list isn't exhaustive — anything in either file can be patched
with `CARRIER_FV_*` / `CARRIER_ENV_*`. Unknown keys log a warning and
get skipped.

### 4. Add carrier-specific binary files to `stone/carrier-bsp/`

If your carrier needs files that aren't in upstream meta-tegra (custom
DTB, custom BPMP firmware, etc.), drop them into
`bsp/<my-carrier>/stone/carrier-bsp/` next to `carrier.env`. They're
copied as part of the overlay step and shadow any same-named MACHINE
file.

The AGX Orin target flashes `tegra234-p3737-0000+p3701-0005-nv.dtb`. A
carrier that overrides the tree by shipping a file under the stock name
must use that name, because a file still named for p3701-0000 is no
longer flashed. A carrier that redirects the tree to its own file name
with `CARRIER_ENV_DTBFILE` is unaffected. A carrier that re-pins
`CARRIER_FV_CHECK_BOARDSKU` to another P3701 SKU must also redirect the
tree with `CARRIER_ENV_DTBFILE`: the default tree is the 0005 one, and
the flash helper's rewrite of `p3701-0000` to the module's SKU no longer
matches the default name. Device-tree overlay delivery merges into the
carrier's tree in both shapes (see "Boot overlays and device-tree overlay
delivery" below) and refuses a carrier that does both at once. The
provisioning engine refuses, naming the files, when a carrier ships a
P3701 tree under a name the flash does not select and does not ship the
selected one (a merged tree still named for p3701-0000, say), and when a
carrier pins `CARRIER_FV_CHECK_BOARDSKU` to another SKU without
redirecting the tree. The fix is to
shadow the 0005 name; a carrier that ships both names works with every BSP.

For the iCAM-540, these are six files (~2.5 MB total):

- `tegra234-p3768-0000+p3767-0001-nv.dtb` — kernel DTB
- `tegra234-bpmp-3767-0001-3509-a02.dtb` — BPMP DTB
- `bpmp_t234-TE950M-A1_prod.bin`, `bpmp_t234-TE980M-A1_prod.bin` — BPMP firmware
- `tegra234-dcb-p3767-0000-hdmi.dtbo`, `tegra234-p3768-0000+p3767-0000-dynamic.dtbo` — runtime DTBOs

If the canonical bytes are already deployed somewhere else in the
distro (e.g. `recipes-kernel/nvidia-kernel-oot/files/<board>/` or
`recipes-bsp/tegra-binaries/tegra-bootfiles/<board>/`), commit the
files to your BSP extension as a copy — **don't symlink across
directories**. The BSP extension is bind-mounted into the SDK
container at `/opt/_avocado/<target>/includes/<ext-name>/`, and any
relative symlink that escapes the bind mount will silently break stone
copy at provision time.

### 5. (Optional) ship `/etc/hostname` and other confext content

Drop files under `bsp/<my-carrier>/overlay/etc/` to have them merged
onto `/etc/` at boot via systemd-confext. Most common use:

```
echo "<my-carrier>" > bsp/<my-carrier>/overlay/etc/hostname
```

without this the device identifies as the SOM target name (e.g.
`avocado-jetson-orin-nx login:`). The `overlay:` field in the BSP yaml
must point at this directory (relative to the extension's src_dir).

### 6. Use it from a project

Customer / test project `avocado.yaml`:

```yaml
default_target: jetson-orin-nx
supported_targets:
  - jetson-orin-nx

runtimes:
  dev:
    extensions:
      - avocado-ext-dev
      - avocado-ext-sshd-dev
      - avocado-bsp-<my-carrier>
      - app
    packages:
      avocado-runtime: "*"

extensions:
  avocado-bsp-<my-carrier>:
    source:
      type: path
      path: /path/to/<my-carrier>
  # ... avocado-ext-dev, etc.

sdk:
  image: docker.io/avocadolinux/sdk:2024-edge
```

Then:

```
avocado build
avocado provision dev
```

Watch for these lines in the provision output to confirm the carrier
overlay took effect:

```
Carrier-BSP overlay: /opt/_avocado/<target>/.../carrier-bsp (<N> file(s))
  Carrier: <label from CARRIER_LABEL>
  flashvars: <NAME>=<value>
  .env.initrd-flash: <NAME>=<value>
  ...
```

If you see `Carrier-BSP slot empty (no overrides; using MACHINE-baked
defaults)`, the extension's `stone/carrier-bsp/` didn't reach the
bundle — typically because the consumer project's `extensions:` array
doesn't include your BSP extension, or because the avocado-cli binary
is older than the version that emits absolute container paths for
remote-extension include paths.

If you see `WARNING: CARRIER_FV_<NAME> target not found in flashvars;
skipped`, the carrier.env declared a knob whose target variable isn't
present in the MACHINE-baked `flashvars` (or `.env.initrd-flash`).
The parser refuses to append new lines defensively — silently adding
unknown vars can break the flash flow. Either remove the unused knob
from carrier.env, or fix the variable name (a typo is the most common
cause).

## Boot overlays and device-tree overlay delivery

`OVERLAY_DTB_FILE`, `BOOTCONTROL_OVERLAYS` and `PLUGIN_MANAGER_OVERLAYS`
are not inert. The flash helper composes them into the bootloader at
flash-time signing, and UEFI applies the named DTBOs onto the flashed
kernel tree at every boot. The merged tree that device-tree overlay
delivery publishes is therefore not the last word on what the kernel sees.

**Order.** UEFI applies `BOOTCONTROL_OVERLAYS` first, then
`PLUGIN_MANAGER_OVERLAYS`, then `OVERLAY_DTB_FILE`.

**Report lines.** The engine's boot-overlay stage runs on the staged work
directory before any board contact, and `avocado build` runs the same stage
through `avocado_tegraflash.buildcheck`. Both print the lists:

```text
UEFI applies these boot overlays at every boot, in this order:
  BOOTCONTROL_OVERLAYS: <list or <unset>>
  PLUGIN_MANAGER_OVERLAYS: <list or <unset>>
  OVERLAY_DTB_FILE: <list or <unset>>
```

The stage then prints the camera policy lines (below), a replay result, and
a one-line summary starting `Boot overlays at flash:` that gives the count
per list, whether the camera policy modified anything, and the replay
outcome. A tree merged from declared overlays exists only at provision, so
the build-time run says it cannot see it.

**Camera strip.** When a carrier device tree is in use (Shape A or Shape B
below), the carrier does not set its own `PLUGIN_MANAGER_OVERLAYS` and the
carrier slot ships no dynamic overlay of its own, the stage strips the devkit
camera fragments from the work directory's copy of
the dynamic overlay and drops the camera-module overlays from the list. Each
change is reported with a `devkit camera fragments: ` prefix, for example
`removed fragment-camera... from <overlay> (carrier device tree in use)` and
`dropped <overlay> from PLUGIN_MANAGER_OVERLAYS (carrier device tree in use)`.
The reason: the devkit camera fragments point at the devkit tree's nodes and
reset a carrier's own camera setup. To keep the stock list and overlay, set
your own list with `CARRIER_FV_PLUGIN_MANAGER_OVERLAYS`; the stage then
reports `the carrier sets its own PLUGIN_MANAGER_OVERLAYS; its list and the
stock dynamic overlay are used unchanged`. Without a carrier tree it prints
`no carrier device tree in use; left unchanged`. A dynamic overlay in the
carrier slot turns the strip off, because it carries the carrier's own camera
setup: the stage leaves the list and the overlay unchanged and reports `the
carrier ships its own <overlay>, which carries its camera setup; left
unchanged`. "Its own" means the carrier's copy differs byte for byte from the
BSP's; a copy identical to the BSP's is still stripped. The engine refuses, before
any board contact, a strip that would leave a kept fragment pointing into a
removed one, and a list or assignment it cannot read exactly (it names file,
line and name).

**Replay warnings.** The stage replays the overlay chain onto the flashed tree
with `fdtoverlay` in a scratch directory. It prints
`WARNING: integrator-set property <prop> of <path> changed by <overlay>: <before> -> <after>`
when an overlay changes a property your carrier tree set differently from the
stock tree, and `WARNING: boot overlay <overlay> failed to apply in the
replay` when one fails. These are warnings: UEFI applies the same overlays at
boot, so read them. A failure in an overlay the camera policy rewrote is a
refusal. When the flashed tree equals the stock tree there is nothing
integrator-set to compare, and the replay says so.

**Declared overlays merge into a carrier tree.** Device-tree overlay
delivery merges the overlays your project declares into the tree the flash
writes, in two shapes:

- Shape A: the carrier slot ships a tree under the BSP's own tree name and
  does not redirect. The overlays merge into the carrier's copy, published
  under the base name.
- Shape B: `CARRIER_ENV_DTBFILE` names another tree. The overlays merge into
  that tree, found in the carrier slot first and the stock BSP second, and
  it is published under the redirected name.

The hook refuses a carrier that ships the base tree and also redirects to a
different one (two trees would be selected), a redirect value that is not a
plain file name, and a redirect target found in neither place.

**Changing any of this needs a reflash.** The overlay lists live in the
bootloader on QSPI, written at flash-time signing. Editing a list, the
camera opt-in on a provisioned board has no effect until you reflash it. A
carrier tree can also reach the board by OS update, see the next section.

### Updating the device tree over the air

The Orin Nano and AGX Orin stone manifests
(`stone-jetson-orin-nano.json`, `stone-jetson-agx-orin.json`) declare
`images.kernel_dtb_ota` (the file `kernel-dtb-ota.dtb`) and an
`os_artifacts` entry `dtb` that writes it to the `A_kernel-dtb` and
`B_kernel-dtb` partitions. An OS update therefore writes the kernel device
tree to the inactive slot's kernel-dtb partition, the same way it writes the
kernel to `A_kernel` or `B_kernel`.

**Where the tree comes from.**

- With overlays declared, the delivery hook publishes its merged tree as
  `kernel-dtb-ota.dtb` in the overlay staging directory, which stone searches
  first.
- Otherwise `avocado_tegraflash.buildcheck` (run by `avocado build`) writes the
  tree provisioning would flash, carrier tree or stock tree, to
  `kernel-dtb-ota.dtb` in the runtime input directory. It only does so when the
  manifest declares `images.kernel_dtb_ota`.

**Checks before the tree is published.** The hook and the build check refuse a
tree that is not a flattened device tree (the hook reports `is not a
flattened device tree`, with the bad magic) or that is larger than the
`A_kernel-dtb` partition. The hook also refuses an implausible header
`totalsize`. The partition size is read from the BSP flash layouts; the
hook refuses when a layout is missing or unreadable, and the build check
refuses when the two layouts disagree on the size. The build check ends with a
note that the OS update replaces the kernel device tree only.

**What stays flash-time.** An OS update does not change any of these; each
needs a reflash:

- The `CARRIER_FV_*` knobs.
- Carrier files that shadow BSP files outside the kernel tree.
- The boot overlay lists (`BOOTCONTROL_OVERLAYS`,
  `PLUGIN_MANAGER_OVERLAYS`, `OVERLAY_DTB_FILE`), which live in the
  bootloader on QSPI. The update does not touch the bootloader.
- The devkit camera strip. It rewrites the dynamic overlay that the flash
  embeds in the bootloader, so a board flashed before a carrier tree existed
  keeps the devkit camera fragments and resets the carrier's camera nodes at
  every boot until you reflash it.

**Scope.** These manifests do not support fused boards, and nothing in the
build, the delivery hook or the update refuses one. An OS update on a fused
board still writes the unsigned tree to the inactive `kernel-dtb` slot. What
the board does with that tree at the next boot is not tested.

**When an updated tree fails to boot: unverified.** No hardware result has
been recorded for either board, so this guide does not state what happens.
In particular it does not claim that the board falls back to the previous
slot. The two boards are tracked separately:

- Orin Nano: unverified, no hardware result recorded yet.
- AGX Orin: unverified, no hardware result recorded yet. An Orin Nano result
  will not stand in for AGX Orin, because the AGX Orin has its own UEFI slot
  selection.

## Module SKU auto-detection (T264 / Thor)

On Thor a carrier does **not** pin its module SKU. `initrd-flash.sh`
reads the module EEPROM before it prepares any binaries
(`get_board_info_t264`) and then retargets every module-specific flash
file at the SKU it found (`retarget_module_sku_t264`), so one carrier
extension covers both the T5000 (P3834-0008) and the T4000
(P3834-0000). The substitution is over the `3834-<sku>` token, which
appears in all seven of them:

```
flashvars:          BCTFILE BPFDTB_FILE BPMP_MEM_CONFIG DTB_FILE
                    MISC_CONFIG PMIC_CONFIG WB0SDRAM_BCT
.env.initrd-flash:  DTBFILE EMC_BCT
```

`CHIP_SKU`, `RAMCODE` and `BPF_FILE` are already derived from the
detected chip by meta-tegra's `tegra-flash-helper.sh`, and the
`p3834-xxxx` BCTs (pinmux, GPIO, prod, …) are SOM-SKU independent, so
none of those need a knob either.

What this asks of a carrier extension:

- **Do not set `CARRIER_FV_CHECK_BOARDSKU`.** Set it and the flash
  aborts on the module you did not pin. `CARRIER_FV_CHECK_BOARDID`
  (`3834`) is the gate you do want — it rejects a module from another
  family. An SKU with no files to move to is refused outright rather
  than guessed at.
- **Ship every SKU's copy of any carrier file you rename.** A carrier
  BPMP DTB named `tegra264-bpmp-3834-0008-4071-xxxx-adv.dtb` is
  retargeted to `…-3834-0000-…-adv.dtb` on a T4000, so both have to be
  in `stone/carrier-bsp/`. Stock files are already in the
  MACHINE-baked `tegraflash-bsp/` for every SKU.

The Orin equivalent is per-SKU: meta-tegra's `tegra-flash-helper.sh`
does its own `3701-0000` → `3701-$BOARDSKU` rewrite for the P3701
family's SDRAM, PMIC and BPMP files.
It no longer applies to the AGX Orin kernel tree, which the machine
names from `TEGRA_BOARDSKU` (see step 4). The Orin NX/Nano parts still
pin `CHECK_BOARDSKU` as the ICAM-540 example above does.

Regression test:
[tests/test-module-sku-retarget.sh](../recipes-bsp/tegra-binaries/tests/test-module-sku-retarget.sh).

## Recovery ids

A carrier extension adds no recovery id. The USB `vendor:product` id the module
shows in recovery mode belongs to the SOM, and it lives only in the SOM's stone
manifest, under `storage_devices.rootdisk.tegraflash`:

```json
"rcm_ids": ["0955:7523"],
"rcm_evidence": {
  "0955:7523": "lsusb on the bench Orin Nano showed 0955:7523 NVIDIA Corp. APX"
}
```

There is no Python board table to edit for an id. Record an id only after
someone has seen the module in recovery mode, and put what was seen (the
`lsusb` line) in `rcm_evidence`; the manifest tests
(`scripts/tests/launch/test_boards_manifests.py` and the engine's manifest
tests) refuse an id without evidence, evidence for an undeclared id, and an id
that is not a lowercase `0955:xxxx` pair. `python3 scripts/avocado-flash boards`
lists each Jetson manifest with its ids, or `none recorded`.

A SOM manifest with no `rcm_ids` is refused on an unattended run. If your carrier
uses a SOM whose id nobody has recorded, set
`AVOCADO_PROVISION_RCM_ID=<vendor:product>` for that run, or add the id and its
evidence to the SOM manifest once seen. See
[adding-a-flash-board.md](../../docs/adding-a-flash-board.md).

## Caveats

- **SD boot needs the card's device name declared per board.** The
  `tegraflash-sd` profile has to tell the target which block device to
  export, and that name depends on the module, not on the carrier: a
  module without eMMC instantiates only the SD controller, so the card
  is `mmcblk0`; a module carrying eMMC puts eMMC on `mmc0` and the
  card on `mmc1`. The BSP's `generic/cfg/flash_t234_qspi_sd*.xml` say
  `mmcblk1p1` because they are written for the latter. Declare it in
  the board's stone manifest:

  ```json
  "storage_devices": {
    "rootdisk": {
      "tegraflash": { "sd_device": "mmcblk0" }
    }
  }
  ```

  `AVOCADO_PROVISION_SD_DEVICE` overrides the manifest for a one-off
  run (a board revision that enumerates differently). Both accept a
  bare `mmcblkN` name - a `/dev/...` path is rejected. Provisioning
  with the SD profile and neither set is an error rather than a guess,
  since guessing wrong writes at the module's internal storage. In
  tree today, and how far each value is trusted:

  | Board | `sd_device` | Basis |
  |---|---|---|
  | `jetson-orin-nano` | `mmcblk0` | Confirmed on a P3767-0005 |
  | `recomputer-j301x` | `mmcblk0` | Same Orin Nano module (its machine conf requires `orin-nano.inc`, whose upstream `TNSPEC_BOOTDEV_DEFAULT` is `mmcblk0p1`); not yet flashed |
  | `jetson-agx-orin` | `mmcblk1` | The value the tree used before this was declarable; not yet flashed |
  | `jetson-orin-nx` | `mmcblk1` | Same |
  | `recomputer-j401x` | `mmcblk1` | Same |

  Check yours against the target's own console
  (`mmcblkN: mmcN:0001 USD 29.8 GiB`) the first time you flash it, and
  correct the manifest if it disagrees.
- **EEPROM SKU mismatch aborts signing.** If the actual SOM SKU
  doesn't match `CHECK_BOARDSKU` in flashvars, tegraflash refuses to
  sign with `actual board SKU X does not match expected board SKU Y`.
  On Orin, set `CARRIER_FV_CHECK_BOARDSKU` to the SOM SKU you expect
  on the carrier. AGX Orin then also needs `CARRIER_ENV_DTBFILE` for
  that SKU's tree, and the engine refuses without it; see step 4. On
  Thor, leave it unset and let the module be
  detected — see *Module SKU auto-detection* above.
- **Wrong SDRAM dts bricks DRAM init.** SKU 0000 vs 0001 SDRAM params
  are not compatible. Without `CARRIER_FV_WB0SDRAM_BCT` and
  `CARRIER_ENV_EMMC_BCTS`, MB1 reports `SDRAM initialized!` then fails
  the alias check with `Read/write mis-match`.
- **Wrong BCT pinmux can brick a SOM.** Pinmux dtsi is part of the
  bootloader BCT and is flashed to QSPI. Picking a dtsi that drives
  the wrong pin function on a power-related GPIO can leave the SOM
  unrecoverable. Test pinmux changes carefully and have a known-good
  recovery path.
- **Carrier files via symlinks across directories don't work.** The
  extension's working tree is bind-mounted into the SDK container, so
  a symlink whose target is outside the extension dir resolves to a
  non-existent path inside the container. Stone's copy step then
  silently skips the file (or worse, errors mid-copy and leaves an
  empty target dir). Commit copies, not links.

## Future work

- **First-class `hostname:` field** on the extension config (mirrors
  the existing `users:` schema) — would replace the manual
  `overlay/etc/hostname` step.
- **Common Tegra BSP SDK package** — factor the bulk of the
  meta-tegra `tegraflash-bsp/` into a `nativesdk-tegra-bsp-common`
  package available to all Jetson targets via SDK. BSP extensions
  would then ship only their per-carrier delta.
- AGX Orin derives its kernel device tree from TEGRA_BOARDSKU at build
  time; flash-time SKU detection is needed only when a target drops the
  SKU pin.

## See also

- [bsp/icam-540/avocado.yaml](../../../bsp/icam-540/avocado.yaml) — full worked example
- [bsp/icam-540/stone/carrier-bsp/carrier.env](../../../bsp/icam-540/stone/carrier-bsp/carrier.env) — carrier override values
- [stone-jetson-orin-nx.json](../stone/stone-jetson-orin-nx.json) — SOM stone manifest with `tegraflash_carrier_bsp` slot
- [carrier.py](../stone/tegra/avocado_tegraflash/carrier.py) — carrier overlay + flashvars/env patching at provision time, in the engine the [stone-provision-tegraflash.sh](../stone/tegra/stone-provision-tegraflash.sh) shim starts
- [tegraflash-bsp.bb](../recipes-bsp/tegraflash/tegraflash-bsp.bb) — Yocto-time empty `carrier-bsp/` stub for `do_stone_validate`
- avocado-cli `get_stone_include_paths_for_runtime` — composes runtime + per-extension paths, scoped to extension location for remote sources
