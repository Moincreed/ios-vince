import struct, sys
from capstone import *
d = open(sys.argv[1], 'rb').read()
ncmds, = struct.unpack_from('<I', d, 16)
off = 32; segs = []; sects = []
for _ in range(ncmds):
    cmd, sz = struct.unpack_from('<II', d, off)
    if cmd == 0x19:
        name = d[off+8:off+24].rstrip(b'\0').decode()
        vm, vs, fo, fs = struct.unpack_from('<4Q', d, off + 24)
        ns, = struct.unpack_from('<I', d, off + 64)
        segs.append((name, vm, vs, fo, fs))
        for k in range(ns):
            so = off + 72 + 80 * k
            sn = d[so:so+16].rstrip(b'\0').decode(); sg = d[so+16:so+32].rstrip(b'\0').decode()
            a, s, o = struct.unpack_from('<QQI', d, so + 32)
            sects.append((sg, sn, a, s, o))
    off += sz
def f2v(fo):
    for n, vm, vs, so, fs in segs:
        if so <= fo < so + fs: return vm + fo - so
def v2f(va):
    for n, vm, vs, so, fs in segs:
        if vm <= va < vm + fs: return so + va - vm
if __name__ == '__main__':
    for s in sects: print(s[0], s[1], hex(s[2]), hex(s[3]))
