"""Find code in the iOS dyld shared cache (split files) that references a C string, directly or via a CFString.
Usage: dsc_find.py CACHE_DIR STRING. Prints vmaddrs of references and dumps 0x400 bytes of code around each to /tmp."""
import os, struct, sys, mmap
cdir, needle = sys.argv[1], sys.argv[2].encode() + b'\0'
files = sorted(f for f in os.listdir(cdir) if f.startswith('dyld_shared_cache_arm64') and not f.endswith('.symbols'))
maps = []  # (vm, size, fileoff, fname, prot)
data = {}
for f in files:
    fh = open(os.path.join(cdir, f), 'rb'); m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ); data[f] = m
    moff, mcnt = struct.unpack_from('<II', m, 0x10)
    for i in range(mcnt):
        a, s, fo, mp, ip = struct.unpack_from('<QQQII', m, moff + 32 * i)
        maps.append((a, s, fo, f, ip))
base = min(x[0] for x in maps)
def f2v(f, off):
    for a, s, fo, ff, p in maps:
        if ff == f and fo <= off < fo + s: return a + off - fo
targets = set()
for f in files:
    m = data[f]; i = m.find(needle)
    while i >= 0:
        if i == 0 or m[i - 1] == 0:
            v = f2v(f, i)
            if v: targets.add(v); print('cstring', hex(v), f)
        i = m.find(needle, i + 1)
cstr = set(targets)
# CFStrings: 32-byte {isa, flags(0x7c8), ptr, len}; ptr is a chained pointer whose low 34 bits are the offset from base
for a, s, fo, f, p in maps:
    if p & 4: continue  # skip executable
    m = data[f]
    for t in cstr:
      for lo, mask in (((t - base) & 0x3ffffffff, 0x3ffffffff), (t & 0xfffffffff, 0xfffffffff)):
        pat = struct.pack('<I', lo & 0xffffffff)
        j = fo
        while True:
            j = m.find(pat, j, fo + s)
            if j < 0: break
            if (j - fo) % 8 == 0 and j >= fo + 16:
                q, = struct.unpack_from('<Q', m, j)
                fl, = struct.unpack_from('<Q', m, j - 8)
                if (q & mask) == lo and (fl & 0xff00) == 0x700:
                    v = a + (j - 16 - fo); targets.add(v); print('cfstring', hex(v), f)
            j += 4
hitfiles = set(ff for a, s, fo, ff, p in maps for t in cstr if a <= t < a + s)
print('targets', [hex(x) for x in targets], flush=True)
import re
adrp = re.compile(rb'(?s)....')
for a, s, fo, f, p in maps:
    if not (p & 4) or f not in hitfiles: continue
    m = data[f]
    print('scanning', f, hex(s), flush=True)
    for i in range(fo, fo + s - 8, 4):
        w, = struct.unpack_from('<I', m, i)
        if (w & 0x9f000000) != 0x90000000: continue
        rd = w & 31
        imm = ((w >> 29) & 3) | (((w >> 5) & 0x7ffff) << 2)
        if imm & (1 << 20): imm -= 1 << 21
        pc = a + i - fo
        page = (pc & ~0xfff) + (imm << 12)
        w2, = struct.unpack_from('<I', m, i + 4)
        if (w2 & 0xffc00000) == 0x91000000 and (w2 >> 5) & 31 == rd:
            t = page + ((w2 >> 10) & 0xfff)
            if t in targets:
                print('xref', hex(pc), '->', hex(t), f)
                open('/tmp/code_%x.bin' % (pc - 0x800), 'wb').write(m[i - 0x800:i + 0x800])
