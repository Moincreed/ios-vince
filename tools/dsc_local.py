"""Local symbols of the dyld cache (.symbols file). Usage: dsc_local.py CACHE_DIR REGEX"""
import sys, struct, mmap, re, os
F = open(os.path.join(sys.argv[1], 'dyld_shared_cache_arm64.symbols'), 'rb'); m = mmap.mmap(F.fileno(), 0, access=mmap.ACCESS_READ)
off, size = struct.unpack_from('<QQ', m, 0x48)
no, nc, so, ss, eo, ec = struct.unpack_from('<6I', m, off)
st = m[off + so: off + so + ss]
hits = {}
for x in re.finditer(sys.argv[2].encode(), st):
    s = st.rfind(b'\0', 0, x.start()) + 1; e = st.find(b'\0', x.end())
    hits[s] = st[s:e].decode()
nl = m[off + no: off + no + 16 * nc]
for strx, t, sect, d, v in struct.iter_unpack('<IBBHQ', nl):
    if strx in hits: print(hex(v), hits[strx])
