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
#      deploy dir it merges into ${DEPLOY_DIR}: from rpm/ exactly the RPMs the
#      named alt-mc recipes produced, plus pulp-uploads/ additively. It lists
#      the RPMs it published in ${DEPLOY_DIR}/avocado-multikernel/<mc>-rpms.txt,
#      which avocado-cve-report's RPM manifest reads so it names exactly what
#      the feed serves, and records every path it copied in
#      ${DEPLOY_DIR}/avocado-multikernel/<mc>-copied.txt, so a later merge
#      refreshes its own copy when the build rewrote it. spdx/ is
#      intentionally excluded: both kernels produce SPDX files with the same
#      unversioned package names (kernel.spdx.json etc.), so merging them into
#      the shared deploy area causes a "files already exist" collision in
#      do_create_spdx. Each mc's spdx/ stays in its own tmp-<mc>/deploy/spdx/
#      and is collected separately if needed.
#
# This affects the LOCAL feed only. Production needs no merge at all:
# avocado-pulp-upload.bbclass hooks do_package_write_rpm[postfuncs] per recipe
# and uploads into a Pulp repo keyed on release/channel + arch, not on TMPDIR,
# so every mc's RPMs reach the same repo on their own.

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
    # Each multiconfig's RPM list, one path under rpm/ per line: invalidated
    # before anything is copied and published only after every entry for its
    # multiconfig, so a merge that fails or is interrupted leaves no list rather
    # than a partial or stale one. avocado_sbom.rpms reads it at this path.
    for pair in ${AVOCADO_MULTIKERNEL_MC_RECIPES}; do
        merged_list="${DEPLOY_DIR}/avocado-multikernel/${pair%%:*}-rpms.txt"
        rm -f "${merged_list}" "${merged_list}.tmp"
    done
    # Multiconfigs with no record of what their merges copied (below): their
    # first merge, or a build directory whose earlier merges kept none. Read
    # before any entry merges, so every entry of such a multiconfig adopts.
    # An adoption that has not finished (its marker is removed only once the
    # multiconfig merged completely) resumes on the next run: its partial
    # record alone must not end adoption for the RPMs it had not reached.
    mkdir -p "${DEPLOY_DIR}/avocado-multikernel"
    unrecorded_mcs=""
    for pair in ${AVOCADO_MULTIKERNEL_MC_RECIPES}; do
        mk="${DEPLOY_DIR}/avocado-multikernel/${pair%%:*}"
        if [ ! -e "${mk}-copied.txt" ] || [ -e "${mk}-adopting" ]; then
            touch "${mk}-adopting"
            unrecorded_mcs="${unrecorded_mcs} ${pair%%:*}"
        fi
    done
    # Every RPM path the default multiconfig's own builds installed, from all
    # its package_write_rpm manifests: a path one of them lists is never a
    # merge's copy. All of them, not only the alternate's recipe: a default
    # kernel under another recipe name can install the same path.
    mkdir -p "${DEPLOY_DIR}/avocado-multikernel"
    default_rpms="${DEPLOY_DIR}/avocado-multikernel/default-rpms.txt"
    find "${SSTATE_MANIFESTS}" -maxdepth 1 -name 'manifest-*.package_write_rpm' \
        -exec cat {} + > "${default_rpms}" 2>/dev/null || true

    for pair in ${AVOCADO_MULTIKERNEL_MC_RECIPES}; do
        mc="${pair%%:*}"
        recipe="${pair#*:}"
        base="${TOPDIR}/tmp-${mc}"
        # Every path this multiconfig's merges copied, appended as copied and
        # never cleared: this task is nostamp and its copies outlive it, so a
        # later merge needs it to tell its own earlier copy (refreshed when the
        # build rewrote the file under the same name) from another build's.
        copied="${DEPLOY_DIR}/avocado-multikernel/${mc}-copied.txt"
        # With no record yet, an RPM already in the feed that neither another
        # multiconfig's record nor the default build claims is taken as this
        # one's earlier copy and adopted into the record: refreshed if it
        # differs. Without it, the first rebuild under the same
        # name-version-release after the record was introduced would stop
        # the build.
        adopt=""
        case " ${unrecorded_mcs} " in
            *" ${mc} "*) adopt=1 ;;
        esac

        # Only the named recipes' OWN RPMs may cross into the shared deploy/rpm.
        # Every other RPM the alt mc emits (base-files, systemd-conf,
        # shadow-securetty, the unversioned packagegroup-avocado-* ...) is a
        # shared MACHINE_ARCH build dep the default mc also owns under the same
        # NEVRA. Copying those lands sstate-unmanaged files in the shared
        # deploy/rpm and trips the "trying to install files into a shared area
        # when those files already exist / not matched to any task" guard the
        # next time the default mc runs do_package_write_rpm for that recipe.
        #
        # A skip-if-exists check is NOT sufficient on its own: bitbake's
        # stale-sstate prune (sstate_eventhandler_stalesstate, the "Removing N
        # stale sstate objects" pass) routinely empties exactly these common
        # RPMs from the default deploy/rpm on a kernel re-sign, so at merge time
        # the destination is momentarily absent and skip-if-exists wrongly
        # copies the alt's copy in.
        #
        # So take the set from the alt mc's own sstate manifest for that
        # recipe's do_package_write_rpm, which lists precisely the files that
        # task installed into DEPLOY_DIR_RPM. It is written on both the live and
        # the setscene path, it names nothing any other recipe owns, and it
        # depends solely on the alt mc's state -- never on the prunable default
        # deploy tree -- so it is immune to prune/ordering races.
        #
        # This replaces a heuristic that filtered rpm/ by "basename contains the
        # alt kernel's N.N.N", derived by sed from an rpm filename. That key only
        # separates the two kernels when they differ in upstream version, which
        # holds for Jetson (6.18 vs 6.8) and Raspberry Pi (6.12 vs 6.6) but not
        # for a stock/PREEMPT_RT pair built from one source tree, where both
        # reduce to the same N.N.N and the filter stops filtering. It also
        # dropped each alt kernel's kernel, kernel-dbg, kernel-dev and
        # kernel-vmlinux subpackages on families where it did work, since
        # kernel.bbclass never version-qualifies those four names.
        #
        # Corollary: a recipe whose NEVRA genuinely collides across mcs must not
        # be listed in AVOCADO_MULTIKERNEL_MC_RECIPES at all. kernel-devsrc was
        # the example -- kernelsrc.bbclass sets its PKGV to
        # KERNEL_VERSION.split("-")[0], so two kernels off one source tree share
        # it -- until kernel-devsrc.bbappend put the full KERNEL_VERSION in its
        # package NAME, which is what makes it safe to list.
        # Plain $rpmroot, not ${rpmroot}: bitbake expands any ${...} it can
        # resolve before the shell sees the function, and a nested
        # ${src#${rpmroot}/} is not worth relying on it leaving alone.
        rpmroot="${base}/deploy/rpm"
        merged_list="${DEPLOY_DIR}/avocado-multikernel/${mc}-rpms.txt"
        mkdir -p "$(dirname "${merged_list}")"
        touch "${merged_list}.tmp"
        manifest="$(ls "${base}/sstate-control/manifest-"*"-${recipe}.package_write_rpm" 2>/dev/null | head -1)"
        if [ -z "${manifest}" ]; then
            bbfatal "avocado-multikernel: no package_write_rpm manifest for '${recipe}' under ${base}/sstate-control, so the feed would be missing every RPM multiconfig ${mc} built from it. Check that AVOCADO_MULTIKERNEL_MC_RECIPES gives the recipe's PN and that ${mc} sets TMPDIR to ${base}."
        else
            bbnote "avocado-multikernel: merging alt-mc ${mc} recipe ${recipe} rpms into ${DEPLOY_DIR}/rpm (from ${manifest})"
            merged_any=""
            while read -r src; do
                # The manifest also carries the directory it created; -f drops
                # that and any entry whose file is gone.
                [ -f "${src}" ] || continue
                case "${src}" in
                    "${base}/deploy/rpm/"*) ;;
                    *) continue ;;
                esac
                merged_any=1
                rel="${src#$rpmroot/}"
                dest="${DEPLOY_DIR}/rpm/${rel}"
                key="rpm/${rel}"
                # Already present is still published, but only as the same
                # file, or as this multiconfig's own copy refreshed: the feed
                # serves that path and the RPM manifest reads its header from
                # the feed. Two builds of one NEVRA that differ
                # (nvidia-kernel-oot built against two kernels without one PR
                # server) would serve one kernel's modules for the other's.
                printf '%s\n' "${rel}" >> "${merged_list}.tmp"
                if [ -e "${dest}" ] || [ -L "${dest}" ]; then
                    # Claimed by another multiconfig's record.
                    claimed=""
                    for other in "${DEPLOY_DIR}/avocado-multikernel/"*-copied.txt; do
                        [ "${other}" = "${copied}" ] && continue
                        if grep -qxF "${key}" "${other}" 2>/dev/null; then claimed=1; fi
                    done
                    # Installed by one of the default multiconfig's own builds.
                    default_owned=""
                    if grep -qxF "${dest}" "${default_rpms}"; then
                        default_owned=1
                    fi
                    if [ -n "${adopt}" ] && [ -z "${claimed}${default_owned}" ] && \
                       ! grep -qxF "${key}" "${copied}" 2>/dev/null; then
                        if ! cmp -s "${src}" "${dest}"; then
                            bbnote "avocado-multikernel: refresh ${key}: ${mc} has no record of its merges yet and neither another multiconfig's record nor the default build claims it"
                            rm -f "${dest}"
                            cp -a "${src}" "${dest}"
                        fi
                        printf '%s\n' "${key}" >> "${copied}"
                        continue
                    fi
                    if cmp -s "${src}" "${dest}"; then
                        # Another multiconfig's merge copied these same bytes:
                        # they are published for this one too, so neither may
                        # refresh them alone. A file no merge copied (the
                        # default build's) is never claimed.
                        if [ -n "${claimed}" ] && ! grep -qxF "${key}" "${copied}" 2>/dev/null; then
                            printf '%s\n' "${key}" >> "${copied}"
                        fi
                        bbnote "avocado-multikernel: skip (already present) ${key}"
                        continue
                    fi
                    # Ours only if this multiconfig copied it and nothing else
                    # claims it: a file two builds share is served for both.
                    if [ -z "${claimed}${default_owned}" ] && grep -qxF "${key}" "${copied}" 2>/dev/null; then
                        bbnote "avocado-multikernel: refresh ${key}: an earlier merge of ${mc} copied it and ${mc} has rebuilt it"
                        rm -f "${dest}"
                        cp -a "${src}" "${dest}"
                        continue
                    fi
                    bbfatal "avocado-multikernel: ${src} and ${dest} have the same name-version-release but differ, so the feed would serve one build's RPM for the other's. Give each multiconfig's build its own release (one PR server for every multiconfig), or, if ${dest} came from a merge that kept no record of it in ${DEPLOY_DIR}/avocado-multikernel/*-copied.txt, remove it."
                fi
                mkdir -p "$(dirname "${dest}")"
                cp -a "${src}" "${dest}"
                printf '%s\n' "${key}" >> "${copied}"
            done < "${manifest}"
            if [ -z "${merged_any}" ]; then
                bbfatal "avocado-multikernel: none of the RPMs ${manifest} lists for '${recipe}' are in ${rpmroot}, so the feed would be missing all of them. Rebuild it with 'bitbake -c package_write_rpm -f mc:${mc}:${recipe}', and check that ${mc} sets TMPDIR to ${base}."
            fi
        fi

        # pulp-uploads/ is a separate, non-sstate deploy area that does not hit
        # the shared-area guard, so it keeps the additive copy of the whole
        # tree, refreshing only what this multiconfig's merges copied. Merged
        # once per pair; a second pair naming the same mc just re-walks it and
        # finds every file already present.
        src="${base}/deploy/pulp-uploads"
        if [ -d "${src}" ]; then
            bbnote "avocado-multikernel: merging alt-mc ${mc} deploy/pulp-uploads into ${DEPLOY_DIR}/pulp-uploads"
            ( cd "${src}" && find . -type f -o -type l ) | while read -r f; do
                dest="${DEPLOY_DIR}/pulp-uploads/${f}"
                key="pulp-uploads/${f#./}"
                if [ -e "${dest}" ] || [ -L "${dest}" ]; then
                    claimed=""
                    for other in "${DEPLOY_DIR}/avocado-multikernel/"*-copied.txt; do
                        [ "${other}" = "${copied}" ] && continue
                        if grep -qxF "${key}" "${other}" 2>/dev/null; then claimed=1; fi
                    done
                    if cmp -s "${src}/${f}" "${dest}"; then
                        if [ -n "${claimed}" ] && ! grep -qxF "${key}" "${copied}" 2>/dev/null; then
                            printf '%s\n' "${key}" >> "${copied}"
                        fi
                        continue
                    fi
                    if [ -z "${claimed}" ] && grep -qxF "${key}" "${copied}" 2>/dev/null; then
                        bbnote "avocado-multikernel: refresh ${key}: an earlier merge of ${mc} copied it and ${mc} has rebuilt it"
                        rm -f "${dest}"
                        cp -a "${src}/${f}" "${dest}"
                        continue
                    fi
                    # Rebuilt here, but another multiconfig's merge copied
                    # it, or no merge did: the feed keeps its copy, which is
                    # now not this build's.
                    bbwarn "avocado-multikernel: skip (already present) ${key}: it differs from the build of ${mc} at ${src}/${f#./}, but no merge of ${mc} owns it, so the feed keeps its older copy"
                    continue
                fi
                mkdir -p "$(dirname "${dest}")"
                cp -a "${src}/${f}" "${dest}"
                printf '%s\n' "${key}" >> "${copied}"
            done
        fi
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
