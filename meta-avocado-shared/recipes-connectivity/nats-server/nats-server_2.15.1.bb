SUMMARY = "NATS messaging server with JetStream"
DESCRIPTION = "High-performance message broker. JetStream adds persistent streams and key-value buckets."
HOMEPAGE = "https://github.com/nats-io/nats-server"
SECTION = "net"

LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://src/${GO_IMPORT}/LICENSE;md5=86d3f3a95c324c9479bd8986968f4327"
require ${BPN}-licenses.inc

SRC_URI = "git://github.com/nats-io/nats-server.git;protocol=https;branch=release/v${PV};destsuffix=${GO_SRCURI_DESTSUFFIX}"
SRCREV = "b2fd3efc7456b11b06a54877ad6f6ccfb911edb4"
require ${BPN}-go-mods.inc

GO_IMPORT = "github.com/nats-io/nats-server/v2"
GO_INSTALL = "${GO_IMPORT}"
GO_LINKSHARED = ""

# go.mod names toolchain go1.26.8 while the tree builds with go 1.26.5. Left to
# itself, go downloads the newer toolchain into the module cache, which fails
# in do_compile (no network) and breaks do_update_modules, whose package list
# then carries no module data. The "go" line (1.26.0) is what the code needs.
export GOTOOLCHAIN = "local"

inherit go-mod go-mod-update-modules

# go install extracts into the module cache only the modules the build imports,
# and that set depends on the target: on arm64 and amd64 a dependency pulls in
# golang.org/x/sys, on riscv64 nothing does. ${BPN}-licenses.inc checksums the
# LICENSE of every module in go.mod, so do_populate_lic failed on riscv64.
# Extract every module the recipe fetched (${BPN}-go-mods.inc) from the cache
# do_fetch filled. A module zip carries its <path>@<version>/ prefix, so
# extracting it into GOMODCACHE is what go does; go itself won't here (offline it
# refuses the cache, which holds no .info files, and a bare `go mod download`
# also wants go.mod entries the recipe never fetches).
python do_extract_all_gomods() {
    import glob, os, zipfile
    cache = d.getVar('GOMODCACHE')
    dl = os.path.join(cache, 'cache', 'download')
    for zpath in glob.glob(os.path.join(dl, '**', '@v', '*.zip'), recursive=True):
        mod = os.path.relpath(os.path.dirname(os.path.dirname(zpath)), dl)
        ver = os.path.basename(zpath)[:-len('.zip')]
        if os.path.isdir(os.path.join(cache, '%s@%s' % (mod, ver))):
            continue  # go install already extracted it
        with zipfile.ZipFile(zpath) as z:
            z.extractall(cache)
}
addtask extract_all_gomods after do_compile before do_populate_lic

# The unit and the configuration belong to whatever runs the broker, so this
# package ships the binary only. go.bbclass installs into ${bindir}; the
# server is a daemon, so it goes in ${sbindir}.
do_install() {
    install -d ${D}${sbindir}
    install -m 0755 ${B}/${GO_BUILD_BINDIR}/nats-server ${D}${sbindir}/nats-server
}

# Go sources land here and QA flags the scripts they carry.
FILES:${PN}-src += "${libdir}/go/src"
