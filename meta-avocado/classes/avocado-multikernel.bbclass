# Cross-mc kernel-feed assembly on the avocado-distro meta-target.
#
# Inherited directly by avocado-distro.bb (`inherit avocado-multikernel`).
# Feature ymls (kas/feature/multi-kernel-<family>.yml) set
# AVOCADO_MULTIKERNEL_MC_RECIPES to a space-separated list of
# "<mc>:<recipe>" pairs identifying the alternate-kernel recipes that should
# be built and merged into the unified feed.
#
# Inheriting only in avocado-distro.bb (not via global INHERIT) keeps this
# class out of every other recipe's basehash, avoiding a full sstate miss
# when the class or AVOCADO_MULTIKERNEL_MC_RECIPES changes.
#
# Two effects on avocado-distro:
#   1. do_multikernel_merge[mcdepends] is synthesized from the variable,
#      so `bitbake avocado-distro` transitively builds each alt-mc recipe
#      (no caller-side --target mc:... flags needed).
#   2. do_multikernel_merge runs after do_configure and before do_compile
#      (which calls avocado-repo-map's do_create_repo_map). From each alt-mc
#      deploy dir it merges into ${DEPLOY_DIR}: from rpm/ only the alt kernel's
#      version-tagged RPMs (the genuinely-unique ones — shared MACHINE_ARCH
#      NEVRAs the default mc owns are skipped, else they collide with the
#      default mc's own do_package_write_rpm), plus pulp-uploads/ additively.
#      It lists the RPMs it published in
#      ${DEPLOY_DIR}/avocado-multikernel/<mc>-rpms.txt, which avocado-cve-report's
#      RPM manifest reads so it names exactly what the feed serves.
#   3. Each alt-mc recipe's SPDX documents go into a <mc>/ subdirectory of
#      DEPLOY_DIR_SPDX. The subdirectory preserves both documents when the
#      mcs write the same filename and keeps the copies clear of
#      do_create_spdx's "files already exist" shared-area guard.
#      avocado-cve-report does not read these copies: at feed scope it reads
#      the alt mc's documents and package data in tmp-<mc>, and reports each
#      alternate build as its own "<mc>:<recipe>" entry (the Pi's
#      raspberrypi-6_6:linux-raspberrypi, Jetson's jetson-l4t:linux-jammy-nvidia-tegra).

python () {
    pairs = (d.getVar('AVOCADO_MULTIKERNEL_MC_RECIPES') or '').split()
    mcdeps = []
    for pair in pairs:
        mc, _, recipe = pair.partition(':')
        if not recipe:
            bb.warn("avocado-multikernel: malformed entry '%s' "
                    "(want '<mc>:<recipe>')" % pair)
            continue
        mcdeps.append("mc::%s:%s:do_build" % (mc, recipe))
    if mcdeps:
        d.appendVarFlag('do_multikernel_merge', 'mcdepends', ' ' + ' '.join(mcdeps))
}

do_multikernel_merge[nostamp] = "1"
do_multikernel_merge() {
    [ -n "${AVOCADO_MULTIKERNEL_MC_RECIPES}" ] || return 0

    # Each multiconfig's RPM list (see below), invalidated before anything is
    # copied and published only after every entry for its multiconfig, so a
    # merge that fails or is interrupted leaves no list rather than a
    # partial or stale one. avocado_sbom.rpms reads it at this path.
    for pair in ${AVOCADO_MULTIKERNEL_MC_RECIPES}; do
        merged_list="${DEPLOY_DIR}/avocado-multikernel/${pair%%:*}-rpms.txt"
        rm -f "${merged_list}" "${merged_list}.tmp"
    done
    # An interrupted merge still needs to adopt RPMs beyond its partial record.
    mkdir -p "${DEPLOY_DIR}/avocado-multikernel"
    unrecorded_mcs=""
    for pair in ${AVOCADO_MULTIKERNEL_MC_RECIPES}; do
        mk="${DEPLOY_DIR}/avocado-multikernel/${pair%%:*}"
        if [ ! -e "${mk}-copied.txt" ] || [ -e "${mk}-adopting" ]; then
            touch "${mk}-adopting"
            unrecorded_mcs="${unrecorded_mcs} ${pair%%:*}"
        fi
    done

    # A default recipe under a different name can own an identical RPM path.
    default_rpms="${DEPLOY_DIR}/avocado-multikernel/default-package-write-rpm.txt"
    find "${SSTATE_MANIFESTS}" -maxdepth 1 -name 'manifest-*.package_write_rpm' \
        -exec cat {} + > "${default_rpms}"

    for pair in ${AVOCADO_MULTIKERNEL_MC_RECIPES}; do
        mc="${pair%%:*}"
        base="${TOPDIR}/tmp-${mc}/deploy"

        # The SPDX tree is under ${DEPLOY_DIR}, and the alt mc's copy is the
        # same path with its own tmp tree in front, so the source is derived by
        # swapping that prefix. Unset or outside ${DEPLOY_DIR} - no
        # create-spdx, a relocated tree - is skipped.
        #
        # What to copy is decided from the alt mc's own output alone, like the
        # RPM filter below, since the default tree may have SPDX documents
        # for its own kernel only.
        #
        # Read into shell variables first: bitbake expands a bare ${VAR} in a
        # shell function, but leaves ${VAR#...} alone - its expansion regexp
        # rejects the '#' - and emits neither name into the run script, so
        # stripping the prefix off the bitbake form yields "" every time.
        recipe="${pair#*:}"
        deploy_dir="${DEPLOY_DIR}"
        spdx_dir="${DEPLOY_DIR_SPDX}"

        spdx_rel="${spdx_dir#$deploy_dir/}"
        spdx_src="${base}/${spdx_rel}"
        if [ -n "${spdx_dir}" ] && \
           [ "${spdx_rel}" != "${spdx_dir}" ] && [ -d "${spdx_src}" ]; then
            # Selected on the document namespace, spdxdocs/<PN>-<uuid>, rather
            # than on the filename: that names the unversioned alias packages
            # too - package-kernel.spdx.json, -dbg, -dev, -vmlinux - whose RPMs
            # ship in the merged feed while their names carry no version. The
            # uuid is part of the pattern, or a recipe whose name prefixes
            # another's would claim its documents.
            #
            # grep -r does not follow symlinks met while recursing, which keeps
            # the by-hash/, by-namespace/ and by-spdxid-hash/ mirrors out.
            bbnote "avocado-multikernel: merging alt-mc ${mc} ${recipe} SPDX documents into ${spdx_dir}/${mc}"
            ( cd "${spdx_src}" && grep -rl --include='*.spdx.json' \
                  "spdxdocs/${recipe}-[0-9a-f]\{8\}-" . ) | while read -r f; do
                dest="${spdx_dir}/${mc}/${f}"
                mkdir -p "$(dirname "${dest}")"
                cp -a "${spdx_src}/${f}" "${dest}"
            done
        fi

        # The RPMs this merge put in the feed, one path under rpm/ per line,
        # for avocado-cve-report's do_rpm_manifest: the alt tree also holds
        # RPMs the filter below leaves out, and the manifest lists only what
        # the feed serves.
        merged_list="${DEPLOY_DIR}/avocado-multikernel/${mc}-rpms.txt"

        # The alt mc's UNIQUE contribution is everything built against its
        # kernel version. Every other RPM it emits (base-files, systemd-conf,
        # shadow-securetty, the unversioned packagegroup-avocado-* ...) is a
        # shared MACHINE_ARCH build dep the default mc also owns as a
        # byte-identical NEVRA. Merging those lands sstate-unmanaged files in
        # the shared deploy/rpm and trips the "trying to install files into a
        # shared area when those files already exist / not matched to any task"
        # guard the next time the default mc runs do_package_write_rpm for that
        # recipe.
        #
        # A skip-if-exists check is NOT sufficient: bitbake's stale-sstate prune
        # (sstate_eventhandler_stalesstate, the "Removing N stale sstate objects"
        # pass) routinely empties exactly these common RPMs from the default
        # deploy/rpm on a kernel re-sign, so at merge time the destination is
        # momentarily absent and skip-if-exists wrongly copies the alt's copy in.
        #
        # So filter rpm/ to ONLY the alt kernel's version-tagged RPMs. This
        # depends solely on the alt mc's own output — never on the prunable
        # default deploy state — so it is immune to prune/ordering races. The
        # version is derived from the alt mc's kernel packages (kernel-6.6.63-v8-...
        # on the Pi, kernel-5.15.199-l4t-r36.5-... on Jetson -> the leading x.y.z);
        # it tags every kernel RPM (PV 6.6.63+git..., KERNEL_VERSION 6.6.63-v8)
        # and none of the common NEVRAs (base-files 3.0.14, packagegroup 1.0,
        # shadow-securetty 4.6, ...). Match any kernel-<digit> package, not one
        # localversion's shape. A miss is fatal: every mc listed here builds a
        # kernel, and skipping published a feed without it that only the CVE
        # scan's digest gate noticed.
        altkver="$(ls "${base}/rpm/"*/kernel-[0-9]*.rpm 2>/dev/null \
                   | sed -nE 's#.*/kernel-([0-9]+\.[0-9]+\.[0-9]+)[-+].*#\1#p' \
                   | sort -u | head -1)"
        if [ -z "${altkver}" ]; then
            bbfatal "avocado-multikernel: could not derive a kernel version for mc '${mc}' from ${base}/rpm; refusing to publish a feed without its kernel"
        fi

        # The filter below can't tell which recipe an RPM came from, so check
        # that each one named here built RPMs it will take. The alt mc's sstate
        # manifest for the recipe's do_package_write_rpm lists them.
        manifest="$(ls "${TOPDIR}/tmp-${mc}/sstate-control/manifest-"*"-${recipe}.package_write_rpm" 2>/dev/null | head -1)"
        if [ -z "${manifest}" ]; then
            bbfatal "avocado-multikernel: no package_write_rpm manifest for '${recipe}' under ${TOPDIR}/tmp-${mc}/sstate-control, so the feed would be missing every RPM multiconfig ${mc} built from it. Check that AVOCADO_MULTIKERNEL_MC_RECIPES gives the recipe's PN and that ${mc} sets TMPDIR to ${TOPDIR}/tmp-${mc}."
        fi
        built=""
        while read -r src; do
            case "$(basename "${src}")" in
                *"${altkver}"*.rpm) if [ -f "${src}" ]; then built=1; break; fi ;;
            esac
        done < "${manifest}"
        if [ -z "${built}" ]; then
            bbfatal "avocado-multikernel: '${recipe}' has no RPM for kernel ${altkver} in ${base}/rpm (its manifest is ${manifest}), so the feed would be missing it. Rebuild it with 'bitbake -c package_write_rpm -f mc:${mc}:${recipe}'."
        fi

        mkdir -p "$(dirname "${merged_list}")"
        touch "${merged_list}.tmp"
        # Every path this multiconfig's merges copied, appended as copied and
        # never cleared: this task is nostamp and its copies outlive it, so a
        # later merge needs it to tell its own earlier copy (refreshed when the
        # build rewrote the file under the same name) from another build's.
        copied="${DEPLOY_DIR}/avocado-multikernel/${mc}-copied.txt"
        # Adopt unclaimed RPMs from a merge that left no copy record.
        adopt=""
        case " ${unrecorded_mcs} " in
            *" ${mc} "*) adopt=1 ;;
        esac
        for subdir in rpm pulp-uploads; do
            src="${base}/${subdir}"
            if [ -d "${src}" ]; then
                bbnote "avocado-multikernel: merging alt-mc ${mc} kernel-${altkver} deploy/${subdir} into ${DEPLOY_DIR}/${subdir}"
                # Finish the walk before copying so a find error prevents publication.
                files="$(cd "${src}" && find . -type f -o -type l)"
                [ -n "${files}" ] || continue
                printf '%s\n' "${files}" | while IFS= read -r f; do
                    # rpm/: only the alt kernel's own version-tagged RPMs are
                    # genuinely unique; skip every shared NEVRA the default mc
                    # owns. pulp-uploads/ is a separate, non-sstate deploy area
                    # that does not hit the shared-area guard, so it keeps the
                    # plain additive copy.
                    if [ "${subdir}" = "rpm" ]; then
                        case "$(basename "${f}")" in
                            *"${altkver}"*) : ;;
                            *) continue ;;
                        esac
                        # Already present is still published, but only as
                        # the same file: two builds of one name-version-release
                        # that differ (two alternate kernels of one x.y.z
                        # without one PR server) would serve one kernel's
                        # packages for the other's.
                        printf '%s\n' "${f#./}" >> "${merged_list}.tmp"
                    fi
                    key="${subdir}/${f#./}"
                    dest="${DEPLOY_DIR}/${key}"
                    if [ -e "${dest}" ] || [ -L "${dest}" ]; then
                        # Claimed by another multiconfig's record.
                        claimed=""
                        for other in "${DEPLOY_DIR}/avocado-multikernel/"*-copied.txt; do
                            [ "${other}" = "${copied}" ] && continue
                            if grep -qxF "${key}" "${other}" 2>/dev/null; then claimed=1; fi
                        done
                        default_owned=""
                        if [ "${subdir}" = "rpm" ] && grep -qxF "${dest}" "${default_rpms}"; then
                            default_owned=1
                        fi
                        if [ -n "${adopt}" ] && [ "${subdir}" = "rpm" ] && \
                           [ -z "${claimed}${default_owned}" ] && \
                           ! grep -qxF "${key}" "${copied}" 2>/dev/null; then
                            if ! cmp -s "${src}/${f}" "${dest}"; then
                                bbnote "avocado-multikernel: refresh ${key}: adopting an RPM unclaimed by the default build or another multiconfig"
                                rm -f "${dest}"
                                cp -a "${src}/${f}" "${dest}"
                            fi
                            printf '%s\n' "${key}" >> "${copied}"
                            continue
                        fi
                        if cmp -s "${src}/${f}" "${dest}"; then
                            # Another multiconfig's merge copied these same
                            # bytes: they are published for this one too, so
                            # neither may refresh them alone. After the first
                            # merge, a file no merge copied (the default
                            # build's) is never claimed.
                            if [ -n "${claimed}" ] && ! grep -qxF "${key}" "${copied}" 2>/dev/null; then
                                printf '%s\n' "${key}" >> "${copied}"
                            fi
                            bbnote "avocado-multikernel: skip (already present) ${subdir}/${f}"
                            continue
                        fi
                        if [ -z "${claimed}${default_owned}" ] && grep -qxF "${key}" "${copied}" 2>/dev/null; then
                            bbnote "avocado-multikernel: refresh ${subdir}/${f}: an earlier merge of ${mc} copied it and ${mc} has rebuilt it"
                            rm -f "${dest}"
                            cp -a "${src}/${f}" "${dest}"
                            continue
                        fi
                        if [ "${subdir}" = "rpm" ]; then
                            bbfatal "avocado-multikernel: ${src}/${f#./} and ${DEPLOY_DIR}/rpm/${f#./} have the same name-version-release but differ, so the feed would serve one build's RPM for the other's. Give each multiconfig's build its own release (one PR server for every multiconfig), or, if the feed's copy came from a merge that kept no record of it in ${DEPLOY_DIR}/avocado-multikernel/*-copied.txt, remove it."
                        fi
                        # Rebuilt here, but another multiconfig's merge copied
                        # it, or no merge did: the feed keeps its copy, which
                        # is now not this build's.
                        bbwarn "avocado-multikernel: skip (already present) ${subdir}/${f#./}: it differs from the build of ${mc} at ${src}/${f#./}, but no merge of ${mc} owns it, so the feed keeps its older copy"
                        continue
                    fi
                    mkdir -p "$(dirname "${dest}")"
                    cp -a "${src}/${f}" "${dest}"
                    printf '%s\n' "${key}" >> "${copied}"
                done
            fi
        done

    done

    for pair in ${AVOCADO_MULTIKERNEL_MC_RECIPES}; do
        merged_list="${DEPLOY_DIR}/avocado-multikernel/${pair%%:*}-rpms.txt"
        [ -f "${merged_list}.tmp" ] || continue
        sort -u -o "${merged_list}.tmp" "${merged_list}.tmp"
        mv -f "${merged_list}.tmp" "${merged_list}"
        rm -f "${DEPLOY_DIR}/avocado-multikernel/${pair%%:*}-adopting"
    done
}
addtask multikernel_merge after do_configure before do_compile
