DESCRIPTION = "Packagegroup for inclusion in extra Avocado tegra images"
LICENSE = "Apache-2.0"

PACKAGE_ARCH = "${MACHINE_ARCH}"
inherit packagegroup nospdx
PACKAGES = "${PN}"

RDEPENDS:${PN} = " \
  tegra-firmware \
  tegra-redundant-boot-base \
  tegra-binaries \
  tegra-nvsciipc \
  tegra-nvfancontrol \
  tegra-configs-udev \
  tegra-redundant-boot \
  nvidia-kernel-oot \
  tegra-cuda-utils \
  tegra-tools \
  tegra-libraries-camera \
  tegra-libraries-core \
  tegra-libraries-cuda \
  tegra-libraries-multimedia \
  tegra-libraries-multimedia-ds \
  tegra-libraries-multimedia-v4l \
  tegra-libraries-multimedia-utils \
  tegra-libraries-nvml \
  tegra-libraries-nvsci \
  tegra-libraries-pva \
  tegra-nvpower \
  tegra-mmapi \
  ${GSTREAMER_PACKAGES} \
  ${CONTAINER_PACKAGES} \
  ${TENSORRT_PACKAGES} \
  ${CUDA_MATH_PACKAGES} \
  ${PYTHON_AI_PACKAGES} \
  ${FRAMEWORK_PACKAGES} \
  ${VPI_HPC_PACKAGES} \
  ${DIAGNOSTIC_PACKAGES} \
  ${TEGRA_TEST_PACKAGES} \
  ${SECURITY_PACKAGES} \
  ${KVM_PACKAGES} \
  swupdate \
"

# KVM host userspace, feed-only: a project opts in by installing these in an
# extension. qemu-system-aarch64 is trimmed by kas/feature/kvm-host.yml. dtc
# builds a guest device tree on the device. kernel-module-avocado-shm is the
# inter-VM cacheable shared-memory driver (meta-avocado/recipes-kernel/
# avocado-shm); kas/feature/multi-kernel-jetson.yml builds it for every kernel.
# vhost_net and vfio-pci need nothing here: every kernel-module-* is in the feed.
KVM_PACKAGES = " \
  qemu-system-aarch64 \
  dtc \
  kernel-module-avocado-shm \
"
# kernel-module-avocado-shm resolves to the kernel's PACKAGES_DYNAMIC
# (kernel-module-*) when bitbake builds the task graph, so naming it above
# never builds the avocado-shm recipe: the alt-kernel mcs got the module (they
# name the recipe in AVOCADO_MULTIKERNEL_MC_RECIPES) and the default kernel did
# not. Name the recipe for the default mc too.
do_package_write_rpm[depends] += "avocado-shm:do_package_write_rpm"

# Encrypted-/var + fTPM userspace, published to the feed for the machines that
# declare the capability (avocado-jetson.inc), so a runtime can opt in with
# avocado.yaml var.encrypt. Same gate as the shared packagegroups: what
# AVOCADO_SECURITY_CAPABILITIES declares is built, and nothing here turns it on
# (docs/security-capabilities.md).
SECURITY_PACKAGES = " \
  ${@bb.utils.contains('AVOCADO_SECURITY_CAPABILITIES', 'encrypted-var', 'cryptsetup cryptsetup-var cryptsetup-var-udev libdevmapper', '', d)} \
  ${@bb.utils.contains('AVOCADO_SECURITY_CAPABILITIES', 'ftpm', 'optee-ftpm-init optee-client tpm2-tools', '', d)} \
"

GSTREAMER_PACKAGES = " \
  gstreamer1.0-plugins-nvarguscamerasrc \
  gstreamer1.0-plugins-nvcompositor \
  gstreamer1.0-plugins-nvdrmvideosink \
  gstreamer1.0-plugins-nveglgles \
  gstreamer1.0-plugins-nvipcpipeline \
  gstreamer1.0-plugins-nvjpeg \
  gstreamer1.0-plugins-nvtee \
  gstreamer1.0-plugins-nvunixfd \
  gstreamer1.0-plugins-nvv4l2camerasrc \
  gstreamer1.0-plugins-nvvidconv \
  gstreamer1.0-plugins-nvvideo4linux2 \
  gstreamer1.0-plugins-nvvideosinks \
  gstreamer1.0-plugins-tegra \
  nvgstapps \
"

# ---------------------------------------------------------------------------
# NVIDIA "extra goodies" from the upstream meta-tegra / meta-tegra-community
# additions. All entries below are COMPATIBLE_MACHINE-compatible with BOTH
# tegra234 (Orin) and tegra264 (Thor) via the shared (tegra)/(cuda) overrides,
# so they are added unconditionally. If you ever add a SoC-specific recipe,
# scope it with RDEPENDS:${PN}:append:tegra264 / :tegra234 (this group has
# PACKAGE_ARCH = ${MACHINE_ARCH}, so it is rebuilt per machine).
#
# DELIBERATELY EXCLUDED:
#   * libcudla -- no recipe present in the wrynose fork.
#   * vkcube -- REQUIRED_DISTRO_FEATURES = "vulkan", which the nvidia vendor
#     config does not set (kas/vendor/nvidia.yml sets only opengl wayland
#     seccomp virtualization efi; synaptics/rubikpi/renesas are the vendors
#     that add vulkan). features_check would SKIP the recipe, and a skipped
#     recipe named here is a hard "Nothing RPROVIDES" failure, not a silent
#     omission. Add ` vulkan` to DISTRO_FEATURES_EXTRA first if wanted.
#   * rendercheck -- DEPENDS on virtual/libx11 libxrender libxext. This is a
#     Wayland image with no x11 DISTRO_FEATURE; it would drag X11 in.
#   * tegra-libraries-vulkan-sc{,-core} / tegra-vulkan-sc-samples -- Vulkan
#     SAFETY CRITICAL, a separate certified driver stack from regular Vulkan.
#     Only relevant to a safety-certified target, and -core is
#     (tegra234|tegra264)-only so it would need the SoC scoping described above.
#   * holoscan-sensor-bridge -- BYOS-over-Ethernet sensor ingest. Plausible
#     (COMPATIBLE_MACHINE "(tegra)", and we already ship gxf-core) but a heavy,
#     narrow dependency set for a use case nobody has asked for yet.
#   * opentelemetry-cpp-1230, yaml-cpp-080-static -- pulled in automatically as
#     RDEPENDS of deepstream-9.1 / holoscan-sdk, both left out below.
#   * holohub-apps -- Holoscan SAMPLE apps (demo medical-imaging clips), not the
#     framework. Its claraviz volume_renderer links libnvjpeg_static.a, which
#     isn't staged into the sysroot (CUDA static lib in a non-standard
#     /usr/local/cuda path). Upstream is deprecating it: the newest OE4T branch
#     (whinlatter) dropped holohub-apps entirely and JP7.2 (wip-l4t-r39.2.0)
#     pins the older 3.9.0. holoscan-sdk itself is also left out, see below.
# ---------------------------------------------------------------------------

# NVIDIA container runtime for Tegra: upstream docker + the `nvidia` runtime
# (JetPack 7 / meta-tegra CSV-passthrough model, NOT x86 CDI). nvidia-container-
# toolkit provides nvidia-ctk + nvidia-container-runtime + the
# nvidia-container-setup.service, and pulls libnvidia-container-tools +
# tegra-configs-container-csv + tegra-container-passthrough. Enables
# `docker run --runtime nvidia <l4t-image>`. (docker-moby itself already comes
# via the virtualization DISTRO feature.) Consumed by the jetson-trt reference's
# docker runtime.
CONTAINER_PACKAGES = " \
  nvidia-container-toolkit \
  libnvidia-container \
"

# TensorRT runtime + Python bindings + trtexec + samples. python3-tensorrt
# pulls tensorrt (libnvinfer); the prebuilt trtexec gives a working
# binary without the long samples source build (tensorrt-trtexec, dropped to
# avoid a duplicate-trtexec file conflict -- add it back for scarthgap parity).
TENSORRT_PACKAGES = " \
  tensorrt \
  python3-tensorrt \
  tensorrt-plugins-prebuilt \
  tensorrt-trtexec-prebuilt \
  tensorrt-samples \
"

# CUDA-X math libraries + cuDNN (prebuilt binaries; light build cost).
CUDA_MATH_PACKAGES = " \
  cudnn \
  libcublas \
  libcufft \
  libcurand \
  libcusolver \
  libcusparse \
  libnpp \
  libnvjpeg \
"

# Python CUDA/inference stack: CUDA Python bindings + ONNX + ONNX Runtime.
PYTHON_AI_PACKAGES = " \
  python3-cuda \
  python3-pycuda \
  python3-cupy \
  python3-onnx \
  python3-onnxruntime \
"

# Heavy frameworks (large source builds -- hours each). PyTorch/torchvision,
# Triton Inference Server + its TensorRT/ONNXRuntime/Python backends, and the
# Holoscan sensor-processing SDK.
#
# Use the meta-tegra-community (CUDA) builds, NOT the generic meta-python-ai
# ones: python3-torch is the CUDA pytorch_2.11 (meta-python-ai's python3-pytorch
# pulls virtual/libopencl1, which needs the opencl DISTRO feature we don't set),
# and `torchvision` is the CUDA cmake build (meta-python-ai's python3-torchvision
# hard-depends on python3-pytorch -> opencl). See PREFERRED_RPROVIDER for onnx.
#
# triton-tensorrt-backend is not listed: it does not compile against TensorRT 11
# (see recipes-devtools/triton/triton-server_%.bbappend).
#
# holoscan-sdk is not listed: its TensorRT code uses BuilderFlag values that
# TensorRT 11 removed (kFP16, kPREFER_PRECISION_CONSTRAINTS).
# devtool-debt: the extra group ships without the Holoscan SDK.
# Ceiling: valid while the community pin's holoscan-sdk does not build against
# TensorRT 11.
# Upgrade trigger: the community pin moves to a holoscan-sdk that does; that
# release also needs a layer Avocado does not carry.
FRAMEWORK_PACKAGES = " \
  python3-torch \
  torchvision \
  triton-server \
  triton-core \
  triton-onnxruntime-backend \
  triton-python-backend \
  gxf-core \
"

# DeepStream 9.1 (deepstream-9.1, deepstream-9.1-pyds, deepstream-tests) is not
# installed: the meta-tegra-community pin ships it built against TensorRT 10 and
# the 39.2.2 BSP provides TensorRT 11, so deepstream-9.1 fails do_package_qa
# (file-rdeps: libnvinfer.so.10, libnvinfer_plugin.so.10, libnvonnxparser.so.10
# have no provider).
#
# devtool-debt: leaves DeepStream out of the extra group on the 39.2.2 BSP.
# Ceiling: valid while the community pin's deepstream-9.1 links TensorRT 10.
# Upgrade trigger: the community pin moves to a deepstream built against
# TensorRT 11 (its newer Holoscan also needs a layer Avocado does not carry).

# VPI (Vision Programming Interface) + multi-GPU/HPC building blocks.
# nvcomp: GPU lossless compression/decompression, COMPATIBLE_MACHINE "(cuda)".
VPI_HPC_PACKAGES = " \
  libnvvpi4 \
  vpi4-samples \
  nccl \
  cutlass \
  matx \
  rmm \
  ucx \
  ucxx \
  nvcomp \
"

# On-device diagnostics / profiling / debug tooling.
# stream (memory bandwidth) and schbench (scheduler latency) are new upstream
# benchmarks -- tiny, no dependencies, no COMPATIBLE_MACHINE restriction.
DIAGNOSTIC_PACKAGES = " \
  python3-jetson-stats \
  nsight-systems \
  cuda-samples \
  cuda-gdb \
  stream \
  schbench \
"

# Tegra self-tests. deepstream-tests is left out with DeepStream, see above.
TEGRA_TEST_PACKAGES = " \
  tensorrt-tests \
  vpi-tests \
  tegra-mmapi-tests \
  gstreamer-tests \
"

# nvidia-drm with modeset=1 fbdev=1, autoloaded (modprobe.d + modules-load.d).
# Wrynose had no consumer; scarthgap only got it through its weston bbappend,
# so the DRM device and console framebuffer depended on the compositor.
# Orin only for now: Thor's display stack (tegra-drm, openrm) is not yet
# validated with it.
RDEPENDS:${PN}:append:tegra234 = " nvidia-drm-loadconf"

# avocado-dtc-overlay-deliver is the per-BSP device-tree overlay hook. The CLI
# installs it BY NAME into the target sysroot the moment a runtime declares
# `device_tree_overlays`, so it has to exist in the feed even though no image
# RDEPENDS on it; without it that declaration fails at `avocado install` with
# "No match for argument". Orin only: the recipe says why Thor is left out.
RDEPENDS:${PN}:append:tegra234 = " avocado-dtc-overlay-deliver"
