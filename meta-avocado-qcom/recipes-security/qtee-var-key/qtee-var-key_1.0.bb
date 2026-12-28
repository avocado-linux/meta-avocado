SUMMARY = "Device-bound /var key from the QTEE PKCS#11 trusted application"
DESCRIPTION = "Small PKCS#11 client for cryptsetup-var's qtee hardware key \
backend: initialises the QTEE PKCS#11 TA token, generates a non-extractable \
HMAC key in it, and derives the /var keyslot passphrase from that key."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://qtee-var-key.c"

# libckqteec (the OP-TEE libckteec PKCS#11 client over libminkteec) and its
# pkcs11.h come from meta-qcom's minkipc.
DEPENDS = "minkipc"

S = "${UNPACKDIR}"

do_compile() {
    ${CC} ${CFLAGS} ${LDFLAGS} -Wall -Wextra -Werror \
        -o qtee-var-key ${S}/qtee-var-key.c -lckqteec
}

do_install() {
    install -D -m 0755 qtee-var-key ${D}${bindir}/qtee-var-key
}
