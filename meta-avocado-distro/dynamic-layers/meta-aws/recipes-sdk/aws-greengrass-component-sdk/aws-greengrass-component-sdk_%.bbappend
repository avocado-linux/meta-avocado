# Rust 1.88 and later deny dangerous_implicit_autorefs by default. The crate's
# raw slice len() calls in src/object.rs (lines 179 and 211 after the recipe's
# patches) trip it, so do_compile stops with "could not compile gg-sdk" on
# Rust 1.100.1. The calls are the crate's own, so allow the lint here instead
# of patching vendored source.
RUSTFLAGS:append = " -A dangerous_implicit_autorefs"
