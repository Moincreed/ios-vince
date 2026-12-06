"""Print C strings inside one dyld cache image's __TEXT matching a regex. Usage: dsc_strs.py CACHE_DIR IMAGE_SUBSTR REGEX"""
import os, struct, sys, mmap, re
cdir, want, rx = sys.argv[1], sys.argv[2], re.compile(sys.argv[3].encode(), re.I)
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
for i in range(icnt):
    addr, mt, ino, po, pad = struct.unpack_from('<QQQII', m, ioff + 32 * i)
    name = m[po:m.find(b'\0', po)].decode()
    if not name.endswith(want): continue
    f, o = v2f(addr); mm = data[f]; ncmds = struct.unpack_from('<I', mm, o + 16)[0]; p = o + 32
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from('<II', mm, p)
        if cmd == 0x19:
            nsect = struct.unpack_from('<I', mm, p + 64)[0]
            for k in range(nsect):
                sp = p + 72 + 80 * k
                sect = mm[sp:sp + 16].rstrip(b'\0'); sa, ss = struct.unpack_from('<QQ', mm, sp + 32)
                if sect in (b'__cstring', b'__oslogstring'):
                    ff, so = v2f(sa); blob = data[ff][so:so + ss]
                    for mt2 in re.finditer(rb'[^\0]+', blob):
                        if rx.search(mt2.group()): print(name.split('/')[-1], sect.decode(), hex(sa + mt2.start()), mt2.group()[:200].decode('latin1'))
        p += sz
