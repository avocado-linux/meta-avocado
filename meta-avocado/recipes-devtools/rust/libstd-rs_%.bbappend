# do_install is the recipe's own: since cargo 1.100 the new build-dir layout is
# always on and its install copies from build/*/*/out/. The override this file
# used to carry copied from deps/, which that layout no longer creates.

# Include rmeta subdirectories added in Rust 1.90.0
FILES:${PN} += "${rustlibdir}/*"
