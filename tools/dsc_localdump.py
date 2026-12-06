import sys, struct, mmap
F = open(r'C:\vince\work\dsc\dyld_shared_cache_arm64.symbols', 'rb'); m = mmap.mmap(F.fileno(), 0, access=mmap.ACCESS_READ)
off, size = struct.unpack_from('<QQ', m, 0x48)
no, nc, so, ss, eo, ec = struct.unpack_from('<6I', m, off)
st = m[off + so: off + so + ss]; nl = m[off + no: off + no + 16 * nc]
L = sorted((v, x) for x, t, s, d, v in struct.iter_unpack('<IBBHQ', nl))
with open(r'C:\vince\work\locals.txt', 'wb', 1 << 20) as o:
    for v, x in L: o.write(b'%x ' % v + st[x:st.find(b'\0', x)] + b'\n')
