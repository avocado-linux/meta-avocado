DESCRIPTION = "Feed-only extras for qcom targets — built and published to the \
package feed, NOT installed in the base rootfs. The BSP extension \
(bsp/<machine>/avocado.yaml) cherry-picks what to install on-device."
LICENSE = "Apache-2.0"

# Per-machine packaging so MACHINE-conditional overrides take effect and the
# resulting RPM doesn't get deduped across machines with different RDEPENDS.
PACKAGE_ARCH = "${MACHINE_ARCH}"

inherit packagegroup
PROVIDES = "${PACKAGES}"
PACKAGES = "${PN}"

# kernel-modules pulls every kernel-module-* into the feed so BSP extensions
# can install individual drivers on demand. MACHINE_EXTRA_RRECOMMENDS expands
# per-machine for board-specific module/firmware bundles.
RDEPENDS:${PN} = " \
    kernel-modules \
    ${MACHINE_EXTRA_RRECOMMENDS} \
"

# Qualcomm SoC firmware + GPU/display/video/graphics/multimedia stack — heavy
# graphics packages staged in the feed; the BSP extension installs them when
# the user actually wants display, video accelerator, etc.
# QCS6490 SoC firmware and userspace on the upstream BSP: linux-firmware's
# per-block qcm6490 packages (meta-lts-mixins 20260810), mesa/freedreno GPU,
# mainline venus video and APR/QDSP6 audio (apr + q6core/q6afe/q6asm/q6adm --
# not audioreach, which is for the gpr-based SoCs). The meta-qcom-hwe packagegroups
# this listed before (packagegroup-firmware-qcm6490, -qcom-display/-graphics/
# -video) were the proprietary adreno/PAL stack and are gone with that layer.
# qemu-system-aarch64 (pulls qemu-common) is the aarch64 KVM accelerator's
# userspace. CONFIG_KVM is =y in linux-qcom's qcom.config, and the machine now
# flashes the KVM XBL config (see avocado-rubikpi3.conf), so /dev/kvm is usable
# -- but nothing in the feed could open it. Feed-only like everything else here;
# the BSP extension or a user extension installs it. Trimmed to one target arch
# and a headless PACKAGECONFIG in kas/vendor/qcom.yml.
# avocado-bls is feed-only like everything else here; it is what clears
# systemd-boot's boot-assessment counter after a good boot, from the stone
# manifest's update.commit actions, and every board on this SoC boots the same
# way. Named here rather than in MACHINE_ESSENTIAL_EXTRA_RDEPENDS because that
# variable feeds packagegroup-core-boot, a *Yocto image* concept: avocado's
# runtime rootfs is assembled by avocado-cli from its own package list, so a
# recipe named only there is never built into the feed and never installed.
#
# GPU userspace for the Adreno 643 (mainline drm/msm + Mesa Freedreno/Turnip):
# mesa-vulkan-drivers is the Turnip Vulkan ICD, plus GLES/EGL/GBM and the
# Gallium DRI driver -- `mesa` (base) alone does not pull the runtime drivers.
# vulkan-loader ships libvulkan.so.1, the loader every Vulkan app links against;
# without it the Turnip ICD manifest is never read and vulkaninfo sees 0 ICDs.
# vulkan-tools carries vulkaninfo, the bring-up check for "Turnip loaded".
RDEPENDS:${PN}:append:qcm6490 = " \
    avocado-bls \
    linux-firmware-qcom-adreno-a660 \
    linux-firmware-qcom-qcm6490-adreno \
    linux-firmware-qcom-qcm6490-audio \
    linux-firmware-qcom-qcm6490-compute \
    linux-firmware-qcom-qcm6490-ipa \
    linux-firmware-qcom-qcm6490-qupv3fw \
    linux-firmware-qcom-qcm6490-wifi \
    linux-firmware-qcom-vpu \
    packagegroup-qcom-boot-essential \
    packagegroup-qcom-boot-additional \
    mesa \
    mesa-vulkan-drivers \
    vulkan-loader \
    vulkan-tools \
    mesa-megadriver \
    libgles2-mesa \
    libegl-mesa \
    libgbm \
    gstreamer1.0 \
    gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad \
    gstreamer1.0-rtsp-server \
    v4l-utils \
    qemu-system-aarch64 \
"
# wireless-regdb-static is here for the same reason the other machine-extra
# packagegroups carry it (compulab, variscite, stm): it comes from
# packagegroup-avocado-feature-networking, which the per-machine feed build does
# not pull, so the package never reaches the feed and the BSP extension's
# `ext install` fails with "No match for argument: wireless-regdb-static" even
# though a local avocado-complete build produces it. brcmfmac needs the
# regulatory database; see the note in firmware-rubikpi3_1.0.bb.
# systemd-rubikpi3-masks masks units that do not apply on this board
# (boot.mount/boot.automount, systemd-boot-*, proc-fs-nfsd.mount) and disables
# OE's getty@ preset, without which the board boots degraded on
# getty@getty.service. It was in the qcm6490 block, which is wrong now that a
# second qcm6490 board exists: the name is rubikpi3's and so are the masks.
RDEPENDS:${PN}:append:rubikpi3 = " \
    systemd-rubikpi3-masks \
    firmware-rubikpi3 \
    linux-firmware-qcom-qcs6490-thundercomm-rubikpi3-audio \
    rubikpi-bt-staticdev \
    rubikpi-wifi \
    rubikpi3-init-services-bt \
    rubikpi3-init-services-wifi \
    rubikpi3-thermal \
    wireless-regdb-static \
    wiringrp \
    wiringrp-gpio \
    wiringrp-python \
"

# RB3 Gen 2 peripherals that are not SoC-level.
#
# qps615-dlkm is the board's ETHERNET. The RB3 Gen 2 puts its NIC behind a
# QPS615 PCIe switch, driven by an out-of-tree module (a Qualcomm fork of
# Toshiba's TC956x driver) plus a firmware blob the bridge loads at probe. Both
# are public. Named here because a board that boots without a NIC is the exact
# failure this layer already paid for once on rubikpi3: with the module absent
# nothing about the build fails, and the device simply comes up with no network.
#
# The module inherits `module`, so it builds against virtual/kernel and is
# produced once per multiconfig -- one build for the stock kernel and one for
# PREEMPT_RT, renamed per KERNEL_VERSION by avocado-multikernel.bbclass, the
# same way kernel-modules already are.
#
# Wifi and Bluetooth are WCN6750 on this board, not the part the qcm6490 block's
# firmware covers.
#
# hexagon-dsp-binaries-thundercomm-rb3gen2-cdsp is the CDSP's FastRPC shell
# (fastrpc_shell_3 and its unsigned twin) plus the conf.d entry that maps this
# board's DT model to it. The CDSP boots without it, but every FastRPC session
# fails (0x80000600), so nothing can run on the NPU. It pins
# linux-firmware-qcom-qcm6490-compute to its own version, which keeps the shell
# matched to the cdsp.mbn it runs on.
#
# The QAIRT SDK and the camera path are in their own rb3gen2 append at the end
# of this file; camxfirmware-kodiak is not, since the mezzanine camera runs on
# mainline CAMSS + libcamera rather than CamX.
# The RubikPi needs the same shared-memory driver as the RB3 Gen 2: `vmm` is
# one extension shared by every target of the inter-VM reference, and it names
# kernel-module-avocado-shm unconditionally. Without this the RubikPi fails
# `avocado install` the same way -- "No match for argument".
#
# It is not a regression: the reference measured its RubikPi numbers over
# ivshmem, before the cacheable-mapping driver existed. This is what the
# current shape of that project needs.
RDEPENDS:${PN}:append:rubikpi3 = " kernel-module-avocado-shm"

# kernel-module-avocado-shm is the inter-VM shared-memory driver
# (meta-avocado/recipes-kernel/avocado-shm, from meta-avocado-innodisk). The
# demo's `vmm` extension installs it by name, and without it in the feed
# `avocado install` fails with "No match for argument:
# kernel-module-avocado-shm". Feed-only here, like everything else in this
# file -- the extension decides what lands on the device. exmp-q911 gets the
# same package through its own bbappend.
RDEPENDS:${PN}:append:rb3gen2 = " \
    hexagon-dsp-binaries-thundercomm-rb3gen2-cdsp \
    qps615-dlkm \
    qps615-firmware \
    kernel-module-avocado-shm \
    linux-firmware-ath11k-wcn6750 \
    linux-firmware-qca-wcn6750 \
    linux-firmware-lt9611uxc \
    linux-firmware-qcom-qcs6490-modem \
"

# avocado-dtc-overlay-deliver is the per-BSP device-tree overlay hook. The CLI
# installs it BY NAME into the target sysroot the moment a runtime declares
# `device_tree_overlays`, so it has to exist in the feed even though no image
# RDEPENDS on it -- otherwise that declaration fails at `avocado install` with
# "No match for argument". Named for every qcom machine because the capability
# is the flow's, not one board's.
RDEPENDS:${PN} += "avocado-dtc-overlay-deliver"

# The SDK half (nativesdk-avocado-dtc-overlay) is NOT here: this is a target
# packagegroup, and it ships with the SDK via avocado-sdk-target instead.

# Camera -> NPU -> display on the RB3 Gen 2 Vision Kit, feed-only like the rest:
# qairt-sdk (QAIRT HTP backend for the Hexagon NPU), the Qualcomm IM SDK
# GStreamer plugins (qtimlqnn, qtimlvconverter, qtimlpostprocess, overlay),
# and libcamerasrc for the mezzanine's IMX577 on mainline CAMSS (libcamera's
# simple pipeline + soft ISP; no CamX). Plugin feature sets are trimmed in
# kas/machine/rb3gen2.yml. qairt-sdk only RRECOMMENDS its Hexagon skel
# packages, so the QCM6490's v68 skel is named here: without it the HTP backend
# fails at runtime when weak dependencies are off.
RDEPENDS:${PN}:append:rb3gen2 = " \
    qairt-sdk \
    qairt-sdk-hexagon-v68 \
    gst-plugins-imsdk-oss \
    gst-plugins-imsdk-prop \
    libcamera-gst \
"
