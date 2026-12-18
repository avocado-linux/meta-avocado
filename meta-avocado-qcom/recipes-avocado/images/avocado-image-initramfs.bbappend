# Check the assembled initrd, including transitive dependencies and recommends.
ROOTFS_POSTPROCESS_COMMAND:append:qcm6490 = " check_qtee_var_key;"

check_qtee_var_key() {
    root="${IMAGE_ROOTFS}"
    backend="${libexecdir}/cryptsetup-var/var-hwkey.sh"
    tas="${nonarch_base_libdir}/qtee-tas"
    ta="$tas/qcm6490/FD02C9DA-306C-48C7-A49C-BBD827AE86EE.mbn"
    if [ "${AVOCADO_QTEE_VAR_KEY}" != "1" ]; then
        if [ -e "$root$backend" ] || [ -e "$root$ta" ]; then
            bbfatal "QTEE backend or TA installed without opt-in"
        fi
        return 0
    fi
    [ -e "$root${libexecdir}/cryptsetup-var/cryptsetup-var.sh" ] || return 0
    for path in "$backend" "${bindir}/qtee_supplicant" "${bindir}/qtee-var-key" \
        "$ta" "$tas/NO.LOGIN.BINARY.LICENSE.QTI.pdf"; do
        [ -f "$root$path" ] || bbfatal "QTEE initramfs missing $path"
    done
    for path in "$root${nonarch_libdir}/udev/rules.d/99-qcomtee-udev.rules" \
        "$root${systemd_system_unitdir}/qteesupplicant.service" "$root${systemd_system_unitdir}/sfsconfig.service" \
        "$root${systemd_system_unitdir}/var-lib-tee.mount" "$root${libdir}"/librpmbservice.so*; do
        [ ! -e "$path" ] || bbfatal "Unexpected QTEE initramfs dependency $path"
    done
}
