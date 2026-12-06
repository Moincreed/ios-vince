"""Map vmaddrs to dyld shared cache images. Usage: dsc_img.py CACHE_DIR ADDR..."""
import os, struct, sys, mmap
cdir = sys.argv[1]; addrs = [int(a, 16) for a in sys.argv[2:]]
files = sorted(f for f in os.listdir(cdir) if f.startswith('dyld_shared_cache_arm64') and not f.endswith('.symbols'))
maps = []; data = {}
for f in files:
    fh = open(os.path.join(cdir, f), 'rb'); m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ); data[f] = m
    moff, mcnt = struct.unpack_from('<II', m, 0x10)
    for i in range(mcnt):
        a, s, fo, mp, ip = struct.unpack_from('<QQQII', m, moff + 32 * i)
        maps.append((a, s, fo, f))
def v2f(v):
    for a, s, fo, f in maps:
        if a <= v < a + s: return f, v - a + fo
    return None, None
m = data['dyld_shared_cache_arm64']
ioff, icnt = struct.unpack_from('<II', m, 0x1c0)
if icnt == 0: ioff, icnt = struct.unpack_from('<II', m, 0x18)
imgs = []
for i in range(icnt):
    addr, mt, ino, po, pad = struct.unpack_from('<QQQII', m, ioff + 32 * i)
    name = m[po:m.find(b'\0', po)].decode()
    f, o = v2f(addr)
    if not f: continue
    mm = data[f]; ncmds = struct.unpack_from('<I', mm, o + 16)[0]; p = o + 32
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from('<II', mm, p)
        if cmd == 0x19:
            seg = mm[p + 8:p + 24].rstrip(b'\0'); va, vs = struct.unpack_from('<QQ', mm, p + 24)
            if seg == b'__TEXT': imgs.append((va, va + vs, name))
        p += sz
for a in addrs:
    print(hex(a), [n for lo, hi, n in imgs if lo <= a < hi])
