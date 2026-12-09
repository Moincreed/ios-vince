/*
 * vince-installer: installs apps on the phone itself, from .ipa files downloaded in Safari (Files > On My iPhone >
 * Downloads, or anywhere in On My iPhone). No computer needed: what tools/sideload.py does on a computer, done here.
 *
 * Every 3 seconds it looks for new .ipa files. For each one, once its size has stopped changing:
 *   - unpacks Payload/NAME.app (not an Apple Watch app) into /Applications/NAME.app,
 *   - keeps only the arm64 build of each program (the Cortex-A53 cannot run arm64e), refuses encrypted (App Store)
 *     copies, and signs each program again, ad hoc, with its own entitlements (a decrypted program keeps the App Store
 *     signature, whose page hashes are of the encrypted pages),
 *   - registers the app with LaunchServices, so it appears on the home screen,
 *   - renames the file to NAME.ipa.installed, or writes "NAME.ipa - not installed.txt" with the reason next to it.
 * An app already there with the same bundle identifier is replaced (an update); one with another identifier is left
 * alone, so a download cannot replace Apple's own apps.
 *
 * Runs as root from the launchd job of IOMFB_FDR_Loader (display calibration, not used on this phone): the root fix-up
 * points that job at /usr/bin//vince-installer, a path of the same length. Messages go to the console as
 * "vince-installer: ..." and to /private/var/mobile/Library/Logs/vince-installer.log.
 *
 * Built with -DVINCE_HOST_TEST on a computer it unpacks one .ipa into a folder instead (vince-installer IPA DIR), to
 * check the unpacking and signing against tools/sideload.py.
 */
// build: -lz -lobjc
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#ifndef VINCE_HOST_TEST
#include <CoreFoundation/CoreFoundation.h>
#include <dlfcn.h>
#include <glob.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <sys/mman.h>
#include <sys/mount.h>
#define MKDIR(p) mkdir((p), 0755)
#else
#define MKDIR(p) mkdir(p)
#endif

#define APPS "/Applications"

#ifdef VINCE_HOST_TEST
static size_t
strnlen(const char *s, size_t max)
{
	size_t n = 0;

	while (n < max && s[n]) {
		n++;
	}
	return n;
}
#endif

static char err_text[512];

static void
say(const char *fmt, ...)
{
	char line[1024];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(line, sizeof(line), fmt, ap);
	va_end(ap);
#ifdef VINCE_HOST_TEST
	fprintf(stderr, "vince-installer: %s\n", line);
#else
	int fd = open("/dev/console", O_WRONLY | O_NOCTTY | O_CLOEXEC);

	if (fd >= 0) {
		dprintf(fd, "vince-installer: %s\n", line);
		close(fd);
	}
	FILE *f = fopen("/private/var/mobile/Library/Logs/vince-installer.log", "a");

	if (f) {
		time_t t = time(NULL);
		char when[32];

		strftime(when, sizeof(when), "%Y-%m-%d %H:%M:%S", localtime(&t));
		fprintf(f, "%s %s\n", when, line);
		fclose(f);
	}
#endif
}

/* fails the current install with a reason for the user */
static int
fail(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(err_text, sizeof(err_text), fmt, ap);
	va_end(ap);
	return -1;
}

/* ---- SHA-256 ---- */

typedef struct {
	uint32_t h[8];
	uint64_t len;
	uint8_t buf[64];
	size_t n;
} sha256_t;

static const uint32_t K256[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
	0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
	0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
	0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
	0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
	0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void
sha256_block(sha256_t *s, const uint8_t *p)
{
	uint32_t w[64], a, b, c, d, e, f, g, h;

	for (int i = 0; i < 16; i++) {
		w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
	}
	for (int i = 16; i < 64; i++) {
		uint32_t s0 = ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3);
		uint32_t s1 = ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10);
		w[i] = w[i - 16] + s0 + w[i - 7] + s1;
	}
	a = s->h[0]; b = s->h[1]; c = s->h[2]; d = s->h[3]; e = s->h[4]; f = s->h[5]; g = s->h[6]; h = s->h[7];
	for (int i = 0; i < 64; i++) {
		uint32_t t1 = h + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K256[i] + w[i];
		uint32_t t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
		h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
	}
	s->h[0] += a; s->h[1] += b; s->h[2] += c; s->h[3] += d; s->h[4] += e; s->h[5] += f; s->h[6] += g; s->h[7] += h;
}

static void
sha256(const void *data, size_t len, uint8_t out[32])
{
	static const uint32_t init[8] = {
		0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
	};
	const uint8_t *p = data;
	sha256_t s;
	uint8_t tail[128];
	size_t full = len & ~(size_t)63, rest = len - full, tn;

	memcpy(s.h, init, sizeof(init));
	for (size_t i = 0; i < full; i += 64) {
		sha256_block(&s, p + i);
	}
	memset(tail, 0, sizeof(tail));
	memcpy(tail, p + full, rest);
	tail[rest] = 0x80;
	tn = rest + 1 + 8 <= 64 ? 64 : 128;
	for (int i = 0; i < 8; i++) {
		tail[tn - 1 - i] = (uint8_t)(((uint64_t)len * 8) >> (8 * i));
	}
	for (size_t i = 0; i < tn; i += 64) {
		sha256_block(&s, tail + i);
	}
	for (int i = 0; i < 8; i++) {
		out[4 * i] = (uint8_t)(s.h[i] >> 24);
		out[4 * i + 1] = (uint8_t)(s.h[i] >> 16);
		out[4 * i + 2] = (uint8_t)(s.h[i] >> 8);
		out[4 * i + 3] = (uint8_t)s.h[i];
	}
}

/* ---- byte order ---- */

static uint16_t le16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t le32(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static uint64_t le64(const uint8_t *p) { return le32(p) | (uint64_t)le32(p + 4) << 32; }
static uint32_t be32(const uint8_t *p) { return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]; }
static uint64_t be64(const uint8_t *p) { return (uint64_t)be32(p) << 32 | be32(p + 4); }
static void put_le32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (8 * i)); }
static void put_le64(uint8_t *p, uint64_t v) { for (int i = 0; i < 8; i++) p[i] = (uint8_t)(v >> (8 * i)); }
static void put_be32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (24 - 8 * i)); }
static void put_be64(uint8_t *p, uint64_t v) { put_be32(p, (uint32_t)(v >> 32)); put_be32(p + 4, (uint32_t)v); }

/* ---- Mach-O ---- */

#define CPU_ARM64 0x0100000cu

/*
 * The plain arm64 Mach-O in a program: *out points into data (thin or a slice of a fat file). 0: not a Mach-O,
 * 1: found, -1: a Mach-O without an arm64 build.
 */
static int
arm64_slice(const uint8_t *d, size_t len, const char *name, const uint8_t **out, size_t *outlen)
{
	if (len >= 8 && (be32(d) == 0xcafebabe || be32(d) == 0xcafebabf)) {
		int wide = be32(d) == 0xcafebabf;
		uint32_t n = be32(d + 4);

		if (n == 0 || n > 16) {
			return 0;       /* a Java class file has the same magic */
		}
		for (uint32_t i = 0; i < n; i++) {
			const uint8_t *a = d + 8 + (wide ? 32 : 20) * i;
			uint32_t ct, cs;
			uint64_t off, sz;

			if ((size_t)(a - d) + (wide ? 32 : 20) > len) {
				return fail("%s: damaged", name);
			}
			ct = be32(a);
			cs = be32(a + 4) & 0xffffff;
			off = wide ? be64(a + 8) : be32(a + 8);
			sz = wide ? be64(a + 16) : be32(a + 12);
			if (ct == CPU_ARM64 && (cs == 0 || cs == 1)) {
				if (off + sz > len) {
					return fail("%s: damaged", name);
				}
				*out = d + off;
				*outlen = (size_t)sz;
				return 1;
			}
		}
		return fail("%s has no plain arm64 build (this phone cannot run arm64e or 32-bit code)", name);
	}
	if (len >= 32 && le32(d) == 0xfeedfacf) {
		if (le32(d + 4) == CPU_ARM64 && (le32(d + 8) & 0xffffff) == 2) {
			return fail("%s is only built for arm64e (newer iPhones); this phone needs plain arm64", name);
		}
		*out = d;
		*outlen = len;
		return 1;
	}
	return 0;
}

/* walks the load commands; -1 when they run past the file */
static int
load_commands(const uint8_t *m, size_t len, uint32_t *ncmds)
{
	uint32_t sizeofcmds;

	if (len < 32) {
		return -1;
	}
	*ncmds = le32(m + 16);
	sizeofcmds = le32(m + 20);
	return 32 + (size_t)sizeofcmds > len ? -1 : 0;
}

static int
check_not_encrypted(const uint8_t *m, size_t len, const char *name)
{
	uint32_t ncmds, off = 32;

	if (load_commands(m, len, &ncmds)) {
		return fail("%s: damaged", name);
	}
	for (uint32_t i = 0; i < ncmds; i++) {
		uint32_t cmd = le32(m + off), size = le32(m + off + 4);

		if (size < 8 || off + size > len) {
			return fail("%s: damaged", name);
		}
		if (cmd == 0x2c && le32(m + off + 16) != 0) {
			return fail("%s is encrypted (an App Store copy). A decrypted .ipa is needed", name);
		}
		off += size;
	}
	return 0;
}

/* finds the blob of this magic in an embedded signature; its bytes (header included) or NULL */
static const uint8_t *
sig_blob(const uint8_t *sb, size_t sblen, uint32_t magic, uint32_t *bloblen, uint32_t *type)
{
	if (sblen < 12 || be32(sb) != 0xfade0cc0) {
		return NULL;
	}
	uint32_t count = be32(sb + 8);

	for (uint32_t i = 0; i < count && 12 + 8 * (size_t)i + 8 <= sblen; i++) {
		uint32_t t = be32(sb + 12 + 8 * i), o = be32(sb + 16 + 8 * i);

		if (o + 8 <= sblen && be32(sb + o) == magic && be32(sb + o + 4) <= sblen - o) {
			if (magic == 0xfade0c02 && t != 0) {
				continue;       /* the first code directory */
			}
			*bloblen = be32(sb + o + 4);
			if (type) {
				*type = t;
			}
			return sb + o;
		}
	}
	return NULL;
}

/*
 * Signs a thin arm64 Mach-O again, ad hoc (SHA-256, 4 KiB pages), keeping its identifier and entitlements; the same
 * bytes as adhoc_sign() of tools/sideload.py. Returns a new buffer (free it), or NULL with err_text set. A program
 * without a signature comes back as a copy.
 */
static uint8_t *
adhoc_sign(const uint8_t *m, size_t len, const char *name, size_t *outlen)
{
	uint32_t ncmds, off = 32, filetype = le32(m + 12);
	int64_t sig = -1, linkedit = -1, text = -1;

	if (load_commands(m, len, &ncmds)) {
		fail("%s: damaged", name);
		return NULL;
	}
	for (uint32_t i = 0; i < ncmds; i++) {
		uint32_t cmd = le32(m + off), size = le32(m + off + 4);

		if (size < 8 || off + size > len) {
			fail("%s: damaged", name);
			return NULL;
		}
		if (cmd == 0x1d) {
			sig = off;
		} else if (cmd == 0x19 && size >= 72) {
			if (strncmp((const char *)m + off + 8, "__LINKEDIT", 16) == 0) {
				linkedit = off;
			} else if (strncmp((const char *)m + off + 8, "__TEXT", 16) == 0) {
				text = off;
			}
		}
		off += size;
	}
	if (sig < 0) {
		uint8_t *copy = malloc(len);

		if (copy) {
			memcpy(copy, m, len);
			*outlen = len;
		}
		return copy;
	}
	if (linkedit < 0 || text < 0) {
		fail("%s: no __TEXT or __LINKEDIT segment", name);
		return NULL;
	}
	uint32_t dataoff = le32(m + sig + 8), datasize = le32(m + sig + 12);

	if ((size_t)dataoff + datasize > len || (size_t)dataoff + datasize < len - 16 || dataoff % 16) {
		fail("%s: the signature is not at the end of the file", name);
		return NULL;
	}
	const uint8_t *old = m + dataoff;
	const uint8_t *ents = NULL, *der = NULL, *cd;
	uint32_t entslen = 0, derlen = 0, cdlen, t;
	char ident[512];

	snprintf(ident, sizeof(ident), "%s", name);
	cd = sig_blob(old, datasize, 0xfade0c02, &cdlen, &t);
	if (cd && cdlen >= 24) {
		uint32_t io = be32(cd + 20);

		if (io < cdlen) {
			size_t n = strnlen((const char *)cd + io, cdlen - io);

			if (n < sizeof(ident)) {
				memcpy(ident, cd + io, n);
				ident[n] = 0;
			}
		}
	}
	ents = sig_blob(old, datasize, 0xfade7171, &entslen, NULL);
	der = sig_blob(old, datasize, 0xfade7172, &derlen, NULL);

	static const uint8_t reqs[12] = { 0xfa, 0xde, 0x0c, 0x01, 0, 0, 0, 12, 0, 0, 0, 0 };
	struct { uint32_t type; const uint8_t *b; uint32_t len; } blobs[3];
	int nblobs = 0;

	blobs[nblobs].type = 2; blobs[nblobs].b = reqs; blobs[nblobs++].len = sizeof(reqs);
	if (ents) {
		blobs[nblobs].type = 5; blobs[nblobs].b = ents; blobs[nblobs++].len = entslen;
	}
	if (der) {
		blobs[nblobs].type = 7; blobs[nblobs].b = der; blobs[nblobs++].len = derlen;
	}
	uint32_t nspecial = der ? 7 : ents ? 5 : 2;
	uint32_t npages = (dataoff + 4095) / 4096;
	size_t identz = strlen(ident) + 1;
	uint32_t hash_off = (uint32_t)(88 + identz + nspecial * 32);
	uint32_t cd_len = hash_off + npages * 32;
	uint32_t head_len = 12 + 8 * (1 + nblobs);
	uint32_t total = head_len + cd_len;

	for (int i = 0; i < nblobs; i++) {
		total += blobs[i].len;
	}
	uint32_t new_size = (total + 15) & ~15u;
	uint8_t *out = calloc(1, (size_t)dataoff + new_size);

	if (out == NULL) {
		fail("out of memory");
		return NULL;
	}
	memcpy(out, m, dataoff);
	/* the load commands first: they are in the first page, which is hashed too */
	put_le32(out + sig + 12, new_size);
	uint64_t le_fileoff = le64(out + linkedit + 40), le_vmsize = le64(out + linkedit + 32);
	uint64_t le_filesize = (uint64_t)dataoff + new_size - le_fileoff;
	uint64_t le_vm = (le_filesize + 0x3fff) & ~(uint64_t)0x3fff;

	put_le64(out + linkedit + 48, le_filesize);
	put_le64(out + linkedit + 32, le_vmsize > le_vm ? le_vmsize : le_vm);
	uint64_t text_fileoff = le64(out + text + 40), text_filesize = le64(out + text + 48);

	uint8_t *sb = out + dataoff, *c = sb + head_len;

	put_be32(sb, 0xfade0cc0);
	put_be32(sb + 4, total);
	put_be32(sb + 8, (uint32_t)(1 + nblobs));
	put_be32(sb + 12, 0);
	put_be32(sb + 16, head_len);
	/* the code directory */
	put_be32(c, 0xfade0c02);
	put_be32(c + 4, cd_len);
	put_be32(c + 8, 0x20400);
	put_be32(c + 12, 0x2);                  /* ad hoc */
	put_be32(c + 16, hash_off);
	put_be32(c + 20, 88);                   /* identifier */
	put_be32(c + 24, nspecial);
	put_be32(c + 28, npages);
	put_be32(c + 32, dataoff);              /* code limit */
	c[36] = 32;                             /* hash size */
	c[37] = 2;                              /* SHA-256 */
	c[38] = 0;
	c[39] = 12;                             /* 4 KiB pages */
	put_be64(c + 64, text_fileoff);         /* exec segment */
	put_be64(c + 72, text_filesize);
	put_be64(c + 80, filetype == 2 ? 1 : 0); /* main binary */
	memcpy(c + 88, ident, identz);
	uint32_t at = head_len + cd_len;

	for (int i = 0; i < nblobs; i++) {
		sha256(blobs[i].b, blobs[i].len, c + hash_off - 32 * blobs[i].type);
		put_be32(sb + 20 + 8 * i, blobs[i].type);
		put_be32(sb + 24 + 8 * i, at);
		memcpy(sb + at, blobs[i].b, blobs[i].len);
		at += blobs[i].len;
	}
	for (uint32_t p = 0; p < npages; p++) {
		size_t start = (size_t)p * 4096, end = start + 4096 > dataoff ? dataoff : start + 4096;

		sha256(out + start, end - start, c + hash_off + 32 * p);
	}
	*outlen = (size_t)dataoff + new_size;
	return out;
}

/* ---- the .ipa (a zip file) ---- */

typedef struct {
	const uint8_t *d;
	size_t len;
	const uint8_t *cd;      /* central directory */
	uint64_t count;
	size_t cdlen;
} zip_t;

typedef struct {
	char name[1024];
	uint16_t method, flags;
	uint32_t mode;          /* unix mode, 0 when unknown */
	uint64_t csize, usize, local;
} zent_t;

static int
zip_open(zip_t *z, const uint8_t *d, size_t len)
{
	size_t e;
	uint64_t count, cdsize, cdoff;

	if (len < 22) {
		return fail("not a zip file");
	}
	for (e = len - 22;; e--) {
		if (le32(d + e) == 0x06054b50) {
			break;
		}
		if (e == 0 || len - e > 22 + 65535) {
			return fail("not a zip file (or a damaged download)");
		}
	}
	count = le16(d + e + 10);
	cdsize = le32(d + e + 12);
	cdoff = le32(d + e + 16);
	if (count == 0xffff || cdsize == 0xffffffff || cdoff == 0xffffffff) {
		/* zip64: the locator just before */
		if (e < 20 || le32(d + e - 20) != 0x07064b50) {
			return fail("damaged zip64 file");
		}
		uint64_t z64 = le64(d + e - 20 + 8);

		if (z64 + 56 > len || le32(d + z64) != 0x06064b50) {
			return fail("damaged zip64 file");
		}
		count = le64(d + z64 + 32);
		cdsize = le64(d + z64 + 40);
		cdoff = le64(d + z64 + 48);
	}
	if (cdoff + cdsize > len) {
		return fail("the download is incomplete");
	}
	z->d = d;
	z->len = len;
	z->cd = d + cdoff;
	z->cdlen = (size_t)cdsize;
	z->count = count;
	return 0;
}

/* the entry at *pos of the central directory; advances *pos */
static int
zip_next(const zip_t *z, size_t *pos, zent_t *e)
{
	const uint8_t *h = z->cd + *pos;
	uint16_t nlen, xlen, clen;

	if (*pos + 46 > z->cdlen || le32(h) != 0x02014b50) {
		return fail("damaged zip directory");
	}
	nlen = le16(h + 28);
	xlen = le16(h + 30);
	clen = le16(h + 32);
	if (*pos + 46 + nlen + xlen + clen > z->cdlen || nlen >= sizeof(e->name)) {
		return fail("damaged zip directory");
	}
	e->flags = le16(h + 8);
	e->method = le16(h + 10);
	e->csize = le32(h + 20);
	e->usize = le32(h + 24);
	e->local = le32(h + 42);
	e->mode = (h[5] == 3) ? le32(h + 38) >> 16 : 0;     /* made on unix */
	memcpy(e->name, h + 46, nlen);
	e->name[nlen] = 0;
	/* zip64 sizes and offset */
	for (const uint8_t *x = h + 46 + nlen, *xe = x + xlen; x + 4 <= xe;) {
		uint16_t id = le16(x), sz = le16(x + 2);
		const uint8_t *v = x + 4;

		if (x + 4 + sz > xe) {
			break;
		}
		if (id == 1) {
			if (e->usize == 0xffffffff && v + 8 <= x + 4 + sz) {
				e->usize = le64(v);
				v += 8;
			}
			if (e->csize == 0xffffffff && v + 8 <= x + 4 + sz) {
				e->csize = le64(v);
				v += 8;
			}
			if (e->local == 0xffffffff && v + 8 <= x + 4 + sz) {
				e->local = le64(v);
			}
		}
		x += 4 + sz;
	}
	*pos += 46 + (size_t)nlen + xlen + clen;
	return 0;
}

/* the uncompressed contents of an entry (malloc'ed) */
static uint8_t *
zip_read(const zip_t *z, const zent_t *e)
{
	const uint8_t *l = z->d + e->local, *data;
	uint8_t *out;

	if (e->local + 30 > z->len || le32(l) != 0x04034b50) {
		fail("damaged zip entry %s", e->name);
		return NULL;
	}
	data = l + 30 + le16(l + 26) + le16(l + 28);
	if ((size_t)(data - z->d) + e->csize > z->len) {
		fail("the download is incomplete");
		return NULL;
	}
	if (e->flags & 1) {
		fail("the .ipa is password protected");
		return NULL;
	}
	out = malloc(e->usize ? (size_t)e->usize : 1);
	if (out == NULL) {
		fail("out of memory (%s)", e->name);
		return NULL;
	}
	if (e->method == 0) {
		if (e->csize != e->usize) {
			free(out);
			fail("damaged zip entry %s", e->name);
			return NULL;
		}
		memcpy(out, data, (size_t)e->usize);
		return out;
	}
	if (e->method != 8) {
		free(out);
		fail("unsupported compression in %s", e->name);
		return NULL;
	}
	z_stream s;
	int r;
	uint64_t in_left = e->csize, out_done = 0;

	memset(&s, 0, sizeof(s));
	if (inflateInit2(&s, -MAX_WBITS) != Z_OK) {
		free(out);
		fail("inflate");
		return NULL;
	}
	s.next_in = (Bytef *)data;
	s.next_out = out;
	do {
		uInt in_chunk = in_left > 0x40000000 ? 0x40000000 : (uInt)in_left;
		uInt out_chunk = e->usize - out_done > 0x40000000 ? 0x40000000 : (uInt)(e->usize - out_done);

		s.avail_in = in_chunk;
		s.avail_out = out_chunk;
		r = inflate(&s, Z_NO_FLUSH);
		in_left -= in_chunk - s.avail_in;
		out_done += out_chunk - s.avail_out;
	} while (r == Z_OK && (in_left || out_done < e->usize));
	inflateEnd(&s);
	if (r != Z_STREAM_END || out_done != e->usize) {
		free(out);
		fail("damaged zip entry %s", e->name);
		return NULL;
	}
	return out;
}

/* ---- files ---- */

static int
mkdirs(const char *path)
{
	char p[2048];

	snprintf(p, sizeof(p), "%s", path);
	for (char *s = p + 1; *s; s++) {
		if (*s == '/') {
			*s = 0;
			if (MKDIR(p) && errno != EEXIST) {
				return -1;
			}
			*s = '/';
		}
	}
	return MKDIR(p) && errno != EEXIST ? -1 : 0;
}

static int
write_file(const char *path, const uint8_t *d, size_t len, int mode)
{
	int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC
#ifdef O_BINARY
	    | O_BINARY
#endif
	    , mode);

	if (fd < 0) {
		return fail("cannot write %s: %s", path, strerror(errno));
	}
	for (size_t done = 0; done < len;) {
		ssize_t n = write(fd, d + done, len - done > (1u << 30) ? (1u << 30) : len - done);

		if (n <= 0) {
			int e = errno;

			close(fd);
			return fail("cannot write %s: %s", path, e == ENOSPC ? "the phone is full" : strerror(e));
		}
		done += (size_t)n;
	}
	return close(fd) ? fail("cannot write %s", path) : 0;
}

static int
remove_tree(const char *path)
{
	struct stat st;
	DIR *dir;
	struct dirent *de;
	char p[2048];

	if (lstat(path, &st)) {
		return errno == ENOENT ? 0 : -1;
	}
	if (!S_ISDIR(st.st_mode)) {
		return unlink(path);
	}
	dir = opendir(path);
	if (dir == NULL) {
		return -1;
	}
	while ((de = readdir(dir)) != NULL) {
		if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) {
			continue;
		}
		snprintf(p, sizeof(p), "%s/%s", path, de->d_name);
		remove_tree(p);
	}
	closedir(dir);
	return rmdir(path);
}

/* ---- unpacking ---- */

typedef struct {
	char app[256];          /* NAME.app */
	char bundle_id[256];
	char exe[256];
	int programs;
	uint64_t bytes;
	uint8_t *ents;          /* the main program's XML entitlements */
	uint32_t entslen;
} app_t;

static int
safe_rel(const char *rel)
{
	return rel[0] != '/' && strstr(rel, "../") == NULL && strcmp(rel, "..") != 0;
}

/* a plain value of the app's Info.plist (XML or binary is left to CoreFoundation on the phone) */
#ifdef VINCE_HOST_TEST
static void
plist_value(const uint8_t *p, size_t len, const char *key, char *out, size_t outlen)
{
	char k[300];
	const char *s, *e;

	out[0] = 0;
	snprintf(k, sizeof(k), "<key>%s</key>", key);
	char *text = malloc(len + 1);

	memcpy(text, p, len);
	text[len] = 0;
	s = strstr(text, k);
	if (s && (s = strstr(s, "<string>")) && (e = strstr(s, "</string>"))) {
		snprintf(out, outlen, "%.*s", (int)(e - s - 8), s + 8);
	}
	free(text);
}
#else
static void
plist_value(const uint8_t *p, size_t len, const char *key, char *out, size_t outlen)
{
	CFDataRef data = CFDataCreateWithBytesNoCopy(NULL, p, (CFIndex)len, kCFAllocatorNull);
	CFPropertyListRef pl = CFPropertyListCreateWithData(NULL, data, kCFPropertyListImmutable, NULL, NULL);
	CFStringRef k = CFStringCreateWithCString(NULL, key, kCFStringEncodingUTF8);

	out[0] = 0;
	if (pl && CFGetTypeID(pl) == CFDictionaryGetTypeID()) {
		CFTypeRef v = CFDictionaryGetValue(pl, k);

		if (v && CFGetTypeID(v) == CFStringGetTypeID()) {
			CFStringGetCString(v, out, (CFIndex)outlen, kCFStringEncodingUTF8);
		}
	}
	if (pl) {
		CFRelease(pl);
	}
	CFRelease(k);
	CFRelease(data);
}
#endif

/* unpacks Payload/NAME.app of the zip into dest (a new folder) */
static int
unpack(const zip_t *z, const char *dest, app_t *a)
{
	size_t pos = 0;
	zent_t e;
	char pre[300], path[2048];

	memset(a, 0, sizeof(*a));
	/* which app */
	for (uint64_t i = 0; i < z->count; i++) {
		if (zip_next(z, &pos, &e)) {
			return -1;
		}
		if (strncmp(e.name, "Payload/", 8) == 0) {
			char *s = strchr(e.name + 8, '/');
			size_t n = s ? (size_t)(s - e.name - 8) : 0;

			if (n > 4 && n < sizeof(a->app) && strncmp(s - 4, ".app", 4) == 0) {
				if (a->app[0] && (strlen(a->app) != n || strncmp(a->app, e.name + 8, n) != 0)) {
					return fail("the .ipa holds more than one app");
				}
				memcpy(a->app, e.name + 8, n);
				a->app[n] = 0;
			}
		}
	}
	if (!a->app[0] || strchr(a->app, '/') || a->app[0] == '.') {
		return fail("no Payload/NAME.app in the .ipa: not an iPhone app");
	}
	snprintf(pre, sizeof(pre), "Payload/%s/", a->app);
	if (mkdirs(dest)) {
		return fail("cannot create %s: %s", dest, strerror(errno));
	}
	pos = 0;
	for (uint64_t i = 0; i < z->count; i++) {
		const char *rel;
		uint8_t *data, *signed_data = NULL;
		const uint8_t *macho;
		size_t mlen, slen;
		int r, mode;

		if (zip_next(z, &pos, &e)) {
			return -1;
		}
		if (strncmp(e.name, pre, strlen(pre)) != 0) {
			continue;
		}
		rel = e.name + strlen(pre);
		if (!*rel || strncmp(rel, "Watch/", 6) == 0) {
			continue;       /* the Apple Watch app is not for this phone */
		}
		if (!safe_rel(rel)) {
			return fail("bad file name in the .ipa: %s", rel);
		}
		snprintf(path, sizeof(path), "%s/%s", dest, rel);
		if (rel[strlen(rel) - 1] == '/') {
			if (mkdirs(path)) {
				return fail("cannot create %s: %s", path, strerror(errno));
			}
			continue;
		}
		if ((e.mode & 0170000) == 0120000) {
			continue;       /* symbolic link */
		}
		*strrchr(path, '/') = 0;
		if (mkdirs(path)) {
			return fail("cannot create %s: %s", path, strerror(errno));
		}
		path[strlen(path)] = '/';
		data = zip_read(z, &e);
		if (data == NULL) {
			return -1;
		}
		mode = (e.mode & 0100) ? 0755 : 0644;
		r = arm64_slice(data, (size_t)e.usize, rel, &macho, &mlen);
		if (r < 0) {
			free(data);
			return -1;
		}
		if (r == 1) {
			if (check_not_encrypted(macho, mlen, rel)) {
				free(data);
				return -1;
			}
			signed_data = adhoc_sign(macho, mlen, rel, &slen);
			if (signed_data == NULL) {
				free(data);
				return -1;
			}
			mode = 0755;
			a->programs++;
		}
		if (strcmp(rel, "Info.plist") == 0) {
			plist_value(data, (size_t)e.usize, "CFBundleIdentifier", a->bundle_id, sizeof(a->bundle_id));
			plist_value(data, (size_t)e.usize, "CFBundleExecutable", a->exe, sizeof(a->exe));
		}
		r = signed_data ? write_file(path, signed_data, slen, mode) : write_file(path, data, (size_t)e.usize, mode);
		a->bytes += signed_data ? slen : e.usize;
		free(signed_data);
		free(data);
		if (r) {
			return -1;
		}
	}
	if (!a->bundle_id[0] || !a->exe[0]) {
		return fail("the app's Info.plist has no bundle identifier or program name");
	}
	/* the main program's entitlements, for LaunchServices */
	snprintf(path, sizeof(path), "%s/%s", dest, a->exe);
	FILE *f = fopen(path, "rb");

	if (f) {
		static uint8_t buf[4 << 20];
		size_t n;

		fseek(f, -(long)sizeof(buf), SEEK_END);
		if (ftell(f) <= 0) {
			fseek(f, 0, SEEK_SET);
		}
		n = fread(buf, 1, sizeof(buf), f);
		fclose(f);
		/* the signature is at the end: find its entitlements blob */
		for (size_t i = 0; i + 8 <= n; i++) {
			if (be32(buf + i) == 0xfade7171 && be32(buf + i + 4) >= 8 && be32(buf + i + 4) <= n - i) {
				a->entslen = be32(buf + i + 4) - 8;
				a->ents = malloc(a->entslen);
				memcpy(a->ents, buf + i + 8, a->entslen);
				break;
			}
		}
	}
	return 0;
}

#ifdef VINCE_HOST_TEST

int
main(int argc, char **argv)
{
	FILE *f;
	long len;
	uint8_t *d;
	zip_t z;
	app_t a;

	if (argc != 3) {
		fprintf(stderr, "usage: %s IPA DIR\n", argv[0]);
		return 2;
	}
	f = fopen(argv[1], "rb");
	if (f == NULL) {
		return 1;
	}
	fseek(f, 0, SEEK_END);
	len = ftell(f);
	fseek(f, 0, SEEK_SET);
	d = malloc((size_t)len);
	if (fread(d, 1, (size_t)len, f) != (size_t)len) {
		return 1;
	}
	fclose(f);
	if (zip_open(&z, d, (size_t)len) || unpack(&z, argv[2], &a)) {
		say("not installed: %s", err_text);
		return 1;
	}
	say("%s (%s): %d programs, %llu bytes, entitlements %u bytes", a.app, a.bundle_id, a.programs,
	    (unsigned long long)a.bytes, a.entslen);
	return 0;
}

#else

/* ---- LaunchServices ---- */

#define MSG(ret, ...) ((ret (*)(__VA_ARGS__))objc_msgSend)

static CFStringRef
cfstr(const char *s)
{
	return CFStringCreateWithCString(NULL, s, kCFStringEncodingUTF8);
}

static void
dict_set(CFMutableDictionaryRef d, const char *key, CFTypeRef v)
{
	CFStringRef k = cfstr(key);

	CFDictionarySetValue(d, k, v);
	CFRelease(k);
}

static void
dict_set_str(CFMutableDictionaryRef d, const char *key, const char *s)
{
	CFStringRef v = cfstr(s);

	dict_set(d, key, v);
	CFRelease(v);
}

static void
dict_set_int(CFMutableDictionaryRef d, const char *key, int n)
{
	CFNumberRef v = CFNumberCreate(NULL, kCFNumberIntType, &n);

	dict_set(d, key, v);
	CFRelease(v);
}

/* registers the app like the apps of /Applications are found at boot: a system app, its data in /var/mobile */
static int
ls_register(const char *path, const app_t *a)
{
	static id ws;
	CFMutableDictionaryRef d;
	BOOL ok;

	if (ws == nil) {
		dlopen("/System/Library/Frameworks/MobileCoreServices.framework/MobileCoreServices", RTLD_NOW);
		Class c = objc_getClass("LSApplicationWorkspace");

		if (c == Nil) {
			return fail("LaunchServices not found");
		}
		ws = MSG(id, Class, SEL)(c, sel_registerName("defaultWorkspace"));
	}
	d = CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	dict_set_str(d, "ApplicationType", "System");
	dict_set_str(d, "CFBundleIdentifier", a->bundle_id);
	dict_set_str(d, "CodeInfoIdentifier", a->bundle_id);
	dict_set_int(d, "CompatibilityState", 0);
	dict_set(d, "IsContainerized", kCFBooleanFalse);
	dict_set_str(d, "Path", path);
	dict_set_str(d, "SignerOrganization", "Apple Inc.");
	dict_set_int(d, "SignatureVersion", 132352);
	dict_set_str(d, "SignerIdentity", "Apple iPhone OS Application Signing");
	dict_set(d, "IsAdHocSigned", kCFBooleanTrue);
	dict_set_int(d, "LSInstallType", 1);
	dict_set_int(d, "HasMIDBasedSINF", 0);
	dict_set_int(d, "MissingSINF", 0);
	dict_set_int(d, "FamilyID", 0);
	dict_set_int(d, "IsOnDemandInstallCapable", 0);
	if (a->ents) {
		CFDataRef data = CFDataCreate(NULL, a->ents, a->entslen);
		CFPropertyListRef pl = CFPropertyListCreateWithData(NULL, data, kCFPropertyListImmutable, NULL, NULL);

		if (pl && CFGetTypeID(pl) == CFDictionaryGetTypeID()) {
			dict_set(d, "Entitlements", pl);
		}
		if (pl) {
			CFRelease(pl);
		}
		CFRelease(data);
	}
	ok = MSG(BOOL, id, SEL, id)(ws, sel_registerName("registerApplicationDictionary:"), (id)d);
	CFRelease(d);
	if (!ok) {
		SEL rebuild = sel_registerName("_LSPrivateRebuildApplicationDatabasesForSystemApps:internal:user:");

		say("registering %s failed; rebuilding the app list instead", a->bundle_id);
		if (class_respondsToSelector(object_getClass(ws), rebuild)) {
			ok = MSG(BOOL, id, SEL, BOOL, BOOL, BOOL)(ws, rebuild, YES, YES, NO);
		}
	}
	return ok ? 0 : fail("LaunchServices did not take the app");
}

/* ---- the loop ---- */

static const char *const DIRS[] = {
	"/private/var/mobile/Containers/Shared/AppGroup/*/File Provider Storage/Downloads",
	"/private/var/mobile/Containers/Shared/AppGroup/*/File Provider Storage",
	"/private/var/mobile/Downloads",
};

static int
same_app(const char *app_dir, const char *bundle_id)
{
	char p[2048], id[256];
	struct stat st;
	int fd;
	uint8_t *buf;

	snprintf(p, sizeof(p), "%s/Info.plist", app_dir);
	fd = open(p, O_RDONLY);
	if (fd < 0) {
		return 0;
	}
	if (fstat(fd, &st) || st.st_size <= 0 || st.st_size > (16 << 20)) {
		close(fd);
		return 0;
	}
	buf = malloc((size_t)st.st_size);
	if (read(fd, buf, (size_t)st.st_size) != st.st_size) {
		free(buf);
		close(fd);
		return 0;
	}
	close(fd);
	plist_value(buf, (size_t)st.st_size, "CFBundleIdentifier", id, sizeof(id));
	free(buf);
	return strcmp(id, bundle_id) == 0;
}

static void
report(const char *ipa, int ok, const app_t *a)
{
	char p[2048];

	if (ok) {
		snprintf(p, sizeof(p), "%s.installed", ipa);
		rename(ipa, p);
		say("installed %s (%s), %d programs, %llu MB", a->app, a->bundle_id, a->programs,
		    (unsigned long long)(a->bytes >> 20));
		return;
	}
	snprintf(p, sizeof(p), "%s - not installed.txt", ipa);
	FILE *f = fopen(p, "w");

	if (f) {
		fprintf(f, "This app was not installed:\n\n%s\n", err_text);
		fclose(f);
		chown(p, 501, 501);
	}
	snprintf(p, sizeof(p), "%s.failed", ipa);
	rename(ipa, p);
	say("not installed: %s: %s", ipa, err_text);
}

static void
install(const char *ipa)
{
	int fd = open(ipa, O_RDONLY);
	struct stat st;
	struct statfs fs;
	uint8_t *d = MAP_FAILED;
	zip_t z;
	app_t a;
	char tmp[1024], dest[1024], old[1024];
	int ok = 0;

	memset(&a, 0, sizeof(a));
	err_text[0] = 0;
	say("installing %s", ipa);
	if (fd < 0 || fstat(fd, &st)) {
		fail("cannot read the file");
		goto out;
	}
	d = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
	if (d == MAP_FAILED) {
		fail("cannot read the file");
		goto out;
	}
	if (zip_open(&z, d, (size_t)st.st_size)) {
		goto out;
	}
	if (statfs("/", &fs) == 0 && (uint64_t)fs.f_bavail * fs.f_bsize < (uint64_t)st.st_size * 3 + (500ull << 20)) {
		fail("not enough free space: %llu MB free, about %llu MB needed",
		    (unsigned long long)((uint64_t)fs.f_bavail * fs.f_bsize >> 20),
		    (unsigned long long)(((uint64_t)st.st_size * 3 + (500ull << 20)) >> 20));
		goto out;
	}
	snprintf(tmp, sizeof(tmp), APPS "/.vince-installing-%d", (int)getpid());
	remove_tree(tmp);
	if (unpack(&z, tmp, &a)) {
		remove_tree(tmp);
		goto out;
	}
	snprintf(dest, sizeof(dest), APPS "/%s", a.app);
	if (access(dest, F_OK) == 0) {
		if (!same_app(dest, a.bundle_id)) {
			remove_tree(tmp);
			fail("%s is already there and is another app (maybe one of Apple's)", dest);
			goto out;
		}
		snprintf(old, sizeof(old), APPS "/.vince-old-%d", (int)getpid());
		remove_tree(old);
		if (rename(dest, old)) {
			remove_tree(tmp);
			fail("cannot replace the installed copy: %s", strerror(errno));
			goto out;
		}
		remove_tree(old);
		say("replacing the installed %s", a.app);
	}
	if (rename(tmp, dest)) {
		remove_tree(tmp);
		fail("cannot move the app into place: %s", strerror(errno));
		goto out;
	}
	ok = ls_register(dest, &a) == 0;
out:
	if (d != MAP_FAILED) {
		munmap(d, (size_t)st.st_size);
	}
	if (fd >= 0) {
		close(fd);
	}
	report(ipa, ok, &a);
	free(a.ents);
}

/* .ipa files whose size was the same at the last look: ready */
#define MAX_SEEN 64
static struct {
	char path[1024];
	off_t size;
} seen[MAX_SEEN];

static void
scan(void)
{
	for (size_t i = 0; i < sizeof(DIRS) / sizeof(DIRS[0]); i++) {
		char pattern[1100];
		glob_t g;

		snprintf(pattern, sizeof(pattern), "%s/*.ipa", DIRS[i]);
		if (glob(pattern, 0, NULL, &g) != 0) {
			continue;
		}
		for (size_t j = 0; j < g.gl_pathc; j++) {
			const char *p = g.gl_pathv[j];
			struct stat st;
			int k, slot = -1;

			if (stat(p, &st) || !S_ISREG(st.st_mode)) {
				continue;
			}
			for (k = 0; k < MAX_SEEN; k++) {
				if (strcmp(seen[k].path, p) == 0) {
					break;
				}
				if (slot < 0 && !seen[k].path[0]) {
					slot = k;
				}
			}
			if (k < MAX_SEEN) {
				if (seen[k].size == st.st_size && time(NULL) - st.st_mtime >= 3) {
					seen[k].path[0] = 0;
					install(p);
				} else {
					seen[k].size = st.st_size;
				}
			} else if (slot >= 0) {
				snprintf(seen[slot].path, sizeof(seen[slot].path), "%s", p);
				seen[slot].size = st.st_size;
			}
		}
		globfree(&g);
	}
}

int
main(void)
{
	say("started: .ipa files in Files > On My iPhone (Downloads too) are installed");
	for (;;) {
		scan();
		sleep(3);
	}
}

#endif
