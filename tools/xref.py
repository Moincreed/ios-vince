import struct, sys
sys.path.insert(0, 'C:/vince/work/tools')
from macho_xref import d, sects, f2v, v2f
from capstone import *
needle = sys.argv[2].encode()
fo = d.find(needle + b'\0'); sva = f2v(fo); print('string', hex(sva))
targets = {sva}
for sg, sn, a, s, o in sects:
    if sn == '__cfstring':
        for e in range(o, o + s, 32):
            p, = struct.unpack_from('<Q', d, e + 16)
            if (p & 0xfffffffff) in (sva - 0x100000000, sva & 0xfffffffff):
                print('cfstring', hex(f2v(e))); targets.add(f2v(e))
    if sn in ('__const',) and sg == '__DATA_CONST':
        for e in range(o, o + s, 8):
            p, = struct.unpack_from('<Q', d, e)
            if (p & 0xfffffffff) in (sva - 0x100000000,):
                print('const ptr at', hex(f2v(e))); targets.add(f2v(e))
text = [x for x in sects if x[1] == '__text'][0]
a0, sz, o0 = text[2], text[3], text[4]
for i in range(0, sz - 4, 4):
    w, = struct.unpack_from('<I', d, o0 + i)
    if (w & 0x9f000000) == 0x90000000:
        rd = w & 31
        imm = ((w >> 29) & 3) | (((w >> 5) & 0x7ffff) << 2)
        if imm & (1 << 20): imm -= 1 << 21
        page = ((a0 + i) & ~0xfff) + (imm << 12)
        for j in range(1, 6):
            w2, = struct.unpack_from('<I', d, o0 + i + 4 * j)
            if (w2 & 0xffc00000) == 0x91000000 and (w2 >> 5) & 31 == rd:
                t = page + ((w2 >> 10) & 0xfff)
                if t in targets: print('xref', hex(a0 + i), '->', hex(t))
                break
            if (w2 & 0xffc00000) == 0xf9400000 and (w2 >> 5) & 31 == rd:
                t = page + ((w2 >> 10) & 0xfff) * 8
                if t in targets: print('xref ldr', hex(a0 + i), '->', hex(t))
                break
