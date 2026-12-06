"""Resolve dyld cache addresses (functions or stubs) to exported symbols. Usage: dsc_sym.py CACHE_DIR ADDR..."""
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
def rd(v, n):
    f, o = v2f(v); return data[f][o:o + n] if f else None
m = data['dyld_shared_cache_arm64']
ioff, icnt = struct.unpack_from('<II', m, 0x1c0)
imgs = []
for i in range(icnt):
    addr, mt, ino, po, pad = struct.unpack_from('<QQQII', m, ioff + 32 * i)
    imgs.append((addr, m[po:m.find(b'\0', po)].decode()))
def uleb(b, p):
    r = s = 0
    while True:
        c = b[p]; p += 1; r |= (c & 0x7f) << s; s += 7
        if c < 0x80: return r, p
cache_ex = {}
def exports(hdr):
    if hdr in cache_ex: return cache_ex[hdr]
    f, o = v2f(hdr); mm = data[f]; ncmds = struct.unpack_from('<I', mm, o + 16)[0]; p = o + 32
    text = None; linkedit = None; trie = None
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from('<II', mm, p)
        if cmd == 0x19:
            seg = mm[p + 8:p + 24].rstrip(b'\0'); va, vs, fo, fs = struct.unpack_from('<QQQQ', mm, p + 24)
            if seg == b'__TEXT': text = va
            if seg == b'__LINKEDIT': linkedit = (va, fo)
        if cmd == 0x80000033: trie = struct.unpack_from('<II', mm, p + 8)
        if cmd in (0x22, 0x80000022) and trie is None:
            eo, es = struct.unpack_from('<II', mm, p + 40)
            if es: trie = (eo, es)
        p += sz
    out = {}
    if trie and linkedit:
        # trie offset is a file offset in the linkedit subcache; locate via linkedit vm
        lva, lfo = linkedit
        b = rd(lva + trie[0] - lfo, trie[1])
        if b:
            stack = [(0, b'')]
            while stack:
                n, pre = stack.pop()
                tl, q = uleb(b, n)
                if tl:
                    fl, q2 = uleb(b, q)
                    if not fl & 8:
                        a, _ = uleb(b, q2); out[text + a] = pre.decode('latin1')
                q += tl; nc = b[q]; q += 1
                for _ in range(nc):
                    e = b.find(b'\0', q); s = b[q:e]; q = e + 1
                    c, q = uleb(b, q); stack.append((c, pre + s))
    cache_ex[hdr] = out; return out
def image_of(v):
    best = None
    for a, n in imgs:
        if a <= v and (best is None or a > best[0]): best = (a, n)
    return best
for a in addrs:
    t = a; note = ''
    ins = rd(a, 12)
    if ins:
        i0, i1, i2 = struct.unpack('<III', ins)
        if (i0 & 0x9f00001f) == 0x90000010 and (i1 & 0xffc003ff) == 0x91000210 and i2 == 0xd61f0200:
            immlo = (i0 >> 29) & 3; immhi = (i0 >> 5) & 0x7ffff; imm = ((immhi << 2) | immlo)
            if imm & (1 << 20): imm -= 1 << 21
            t = (a & ~0xfff) + (imm << 12) + ((i1 >> 10) & 0xfff); note = 'stub->'
        elif (i0 & 0x9f00001f) == 0x90000010 and i2 == 0xd61f0200:
            immlo = (i0 >> 29) & 3; immhi = (i0 >> 5) & 0x7ffff; imm = ((immhi << 2) | immlo)
            if imm & (1 << 20): imm -= 1 << 21
            page = (a & ~0xfff) + (imm << 12); off = ((i1 >> 10) & 0xfff) * 8
            ptr = struct.unpack('<Q', rd(page + off, 8))[0] & 0xfffffffff
            note = 'stub->'; t = ptr
    h = image_of(t)
    sym = exports(h[0]).get(t) if h else None
    print(hex(a), note + hex(t), h[1].split('/')[-1] if h else '?', sym)
