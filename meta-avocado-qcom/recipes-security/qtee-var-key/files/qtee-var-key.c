// SPDX-License-Identifier: MIT
//
// qtee-var-key: a device-bound /var key from Qualcomm's QTEE PKCS#11 TA.
//
//   qtee-var-key probe   exit 0 when the TA answers (libckqteec -> QTEE)
//   qtee-var-key new     initialise the TA token and generate a 256-bit
//                        HMAC key it will never export
//   qtee-var-key derive  write HMAC-SHA256(key, fixed block) to stdout
//
// The token and its key live in the TA's GP trusted storage, which QTEE
// encrypts and binds to the SoC before handing the files to qtee_supplicant
// to write. cryptsetup-var's var-hwkey.sh keeps those files in the LUKS2
// header, so the passphrase is reproducible only on the SoC that made them.
// The PINs are not secrets: what protects the key is that only this SoC's
// QTEE can open the storage, and the key is CKA_SENSITIVE, !CKA_EXTRACTABLE.

#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <pkcs11.h>

#define TOKEN_LABEL "avocado-var"
#define KEY_LABEL "avocado-var-kek"
#define SO_PIN "avocado-var-so"
#define USER_PIN "avocado-var"

static const char *const msg_prefix = "qtee-var-key";

static int fail(const char *what, CK_RV rv)
{
	fprintf(stderr, "%s: %s failed: 0x%lx\n", msg_prefix, what,
		(unsigned long)rv);
	return 1;
}

// A PKCS#11 token label is 32 bytes, blank-padded, not NUL-terminated.
static void pad_label(CK_UTF8CHAR out[32], const char *label)
{
	size_t n = strlen(label);

	memset(out, ' ', 32);
	memcpy(out, label, n < 32 ? n : 32);
}

// The first slot. The TA exposes a fixed set; slot 0 is ours.
static CK_RV first_slot(CK_SLOT_ID *slot)
{
	CK_SLOT_ID slots[8];
	CK_ULONG count = 8;
	CK_RV rv = C_GetSlotList(CK_FALSE, slots, &count);

	if (rv != CKR_OK)
		return rv;
	if (count == 0)
		return CKR_SLOT_ID_INVALID;
	*slot = slots[0];
	return CKR_OK;
}

static CK_RV login_user(CK_SLOT_ID slot, CK_SESSION_HANDLE *s)
{
	CK_RV rv = C_OpenSession(slot, CKF_SERIAL_SESSION | CKF_RW_SESSION,
				 NULL, NULL, s);

	if (rv != CKR_OK)
		return rv;
	rv = C_Login(*s, CKU_USER, (CK_UTF8CHAR_PTR)USER_PIN,
		     strlen(USER_PIN));
	return rv == CKR_USER_ALREADY_LOGGED_IN ? CKR_OK : rv;
}

static int cmd_new(CK_SLOT_ID slot)
{
	CK_UTF8CHAR label[32];
	CK_SESSION_HANDLE s;
	CK_OBJECT_HANDLE key;
	CK_OBJECT_CLASS cls = CKO_SECRET_KEY;
	CK_KEY_TYPE kt = CKK_GENERIC_SECRET;
	CK_ULONG len = 32;
	CK_BBOOL yes = CK_TRUE, no = CK_FALSE;
	CK_MECHANISM mech = { CKM_GENERIC_SECRET_KEY_GEN, NULL, 0 };
	CK_ATTRIBUTE tmpl[] = {
		{ CKA_CLASS, &cls, sizeof(cls) },
		{ CKA_KEY_TYPE, &kt, sizeof(kt) },
		{ CKA_VALUE_LEN, &len, sizeof(len) },
		{ CKA_TOKEN, &yes, sizeof(yes) },
		{ CKA_PRIVATE, &yes, sizeof(yes) },
		{ CKA_SENSITIVE, &yes, sizeof(yes) },
		{ CKA_EXTRACTABLE, &no, sizeof(no) },
		{ CKA_SIGN, &yes, sizeof(yes) },
		{ CKA_LABEL, KEY_LABEL, sizeof(KEY_LABEL) - 1 },
	};
	CK_RV rv;

	pad_label(label, TOKEN_LABEL);
	rv = C_InitToken(slot, (CK_UTF8CHAR_PTR)SO_PIN, strlen(SO_PIN), label);
	if (rv != CKR_OK)
		return fail("C_InitToken", rv);

	rv = C_OpenSession(slot, CKF_SERIAL_SESSION | CKF_RW_SESSION, NULL,
			   NULL, &s);
	if (rv != CKR_OK)
		return fail("C_OpenSession", rv);
	rv = C_Login(s, CKU_SO, (CK_UTF8CHAR_PTR)SO_PIN, strlen(SO_PIN));
	if (rv != CKR_OK)
		return fail("C_Login(SO)", rv);
	rv = C_InitPIN(s, (CK_UTF8CHAR_PTR)USER_PIN, strlen(USER_PIN));
	if (rv != CKR_OK)
		return fail("C_InitPIN", rv);
	C_Logout(s);
	C_CloseSession(s);

	rv = login_user(slot, &s);
	if (rv != CKR_OK)
		return fail("C_Login(user)", rv);
	rv = C_GenerateKey(s, &mech, tmpl, sizeof(tmpl) / sizeof(tmpl[0]),
			   &key);
	if (rv != CKR_OK)
		return fail("C_GenerateKey", rv);
	C_Logout(s);
	C_CloseSession(s);
	return 0;
}

static int cmd_derive(CK_SLOT_ID slot)
{
	// Domain-separated fixed input: the passphrase is a pure function of
	// the key, so the same storage always yields the same passphrase.
	CK_BYTE msg[64] = "avocado-var-hwkey-qtee-v1";
	CK_BYTE mac[32];
	CK_ULONG mac_len = sizeof(mac);
	CK_OBJECT_CLASS cls = CKO_SECRET_KEY;
	CK_ATTRIBUTE find[] = {
		{ CKA_CLASS, &cls, sizeof(cls) },
		{ CKA_LABEL, KEY_LABEL, sizeof(KEY_LABEL) - 1 },
	};
	CK_MECHANISM mech = { CKM_SHA256_HMAC, NULL, 0 };
	CK_OBJECT_HANDLE key;
	CK_ULONG found = 0;
	CK_SESSION_HANDLE s;
	CK_RV rv;

	rv = login_user(slot, &s);
	if (rv != CKR_OK)
		return fail("C_Login(user)", rv);
	rv = C_FindObjectsInit(s, find, 2);
	if (rv != CKR_OK)
		return fail("C_FindObjectsInit", rv);
	rv = C_FindObjects(s, &key, 1, &found);
	C_FindObjectsFinal(s);
	if (rv != CKR_OK)
		return fail("C_FindObjects", rv);
	if (found != 1) {
		fprintf(stderr, "%s: no key '%s' in the token\n", msg_prefix,
			KEY_LABEL);
		return 1;
	}
	rv = C_SignInit(s, &mech, key);
	if (rv != CKR_OK)
		return fail("C_SignInit", rv);
	rv = C_Sign(s, msg, sizeof(msg), mac, &mac_len);
	if (rv != CKR_OK)
		return fail("C_Sign", rv);
	if (mac_len != sizeof(mac)) {
		fprintf(stderr, "%s: unexpected MAC length %lu\n", msg_prefix,
			(unsigned long)mac_len);
		return 1;
	}
	C_Logout(s);
	C_CloseSession(s);
	if (write(STDOUT_FILENO, mac, mac_len) != (ssize_t)mac_len)
		return fail("write", CKR_GENERAL_ERROR);
	return 0;
}

int main(int argc, char **argv)
{
	CK_SLOT_ID slot;
	CK_RV rv;
	int ret;

	if (argc != 2) {
		fprintf(stderr, "usage: %s probe|new|derive\n", msg_prefix);
		return 2;
	}
	rv = C_Initialize(NULL);
	if (rv != CKR_OK)
		return fail("C_Initialize", rv);
	rv = first_slot(&slot);
	if (rv != CKR_OK) {
		C_Finalize(NULL);
		return fail("C_GetSlotList", rv);
	}

	if (!strcmp(argv[1], "probe")) {
		ret = 0;
	} else if (!strcmp(argv[1], "new")) {
		ret = cmd_new(slot);
	} else if (!strcmp(argv[1], "derive")) {
		ret = cmd_derive(slot);
	} else {
		fprintf(stderr, "usage: %s probe|new|derive\n", msg_prefix);
		ret = 2;
	}
	C_Finalize(NULL);
	return ret;
}
