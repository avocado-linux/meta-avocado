# ethnum 1.5.2 builds a std TryFromIntError with `mem::transmute(())`, which rustc 1.98
# and newer reject (E0512: the type is now 8 bits). ethnum 1.5.3 fixes it. The pinned
# vendor-meta-python-ai lists 1.5.2 in the runtime recipe's crate list, and the polars
# sources lock it in Cargo.lock, so move both to 1.5.3. The checksum below is the
# sha256 of ethnum-1.5.3.crate as published on crates.io, and the same value is in the
# patched Cargo.lock.
#
# With that crate fixed, the build reaches zstd-sys, whose build script then fails with
# "The pkg-config command could not be found": the cargo class exports
# ZSTD_SYS_USE_PKG_CONFIG so zstd-sys links the system libzstd, and these recipes neither
# inherit pkgconfig nor depend on zstd. The stone, uv and avocadoctl recipes in this layer
# do both for the same reason.
#
# devtool-debt: a hand-carried crate bump and build deps for the two polars runtime recipes.
# Ceiling: python3-polars-runtime-32 and -64 at 1.38.1.
# Upgrade trigger: the layer's polars runtime recipes list ethnum 1.5.3 or newer and
# inherit pkgconfig with zstd in DEPENDS, or polars moves past 1.38.1; then delete these
# bbappends and this file.
FILESEXTRAPATHS:prepend := "${THISDIR}:"

inherit pkgconfig
DEPENDS += "zstd"

SRC_URI:remove = "crate://crates.io/ethnum/1.5.2"
SRC_URI += " \
    crate://crates.io/ethnum/1.5.3 \
    file://ethnum-1.5.3-cargo-lock.patch \
"
SRC_URI[ethnum-1.5.3.sha256sum] = "40404c3f5f511ec4da6fe866ddf6a717c309fdbb69fbbad7b0f3edab8f2e835f"
