"""Disassemble a vm range of the dyld shared cache, resolving ADRP+ADD/LDR to C strings / CFStrings and BL targets to images.
Usage: dsc_dis.py CACHE_DIR START END"""
import os, struct, sys, mmap
from capstone import *
cdir = sys.argv[1]; lo, hi = int(sys.argv[2], 16), int(sys.argv[3], 16)
files = sorted(f for f in os.listdir(cdir) if f.startswith('dyld_shared_cache_arm64') and not f.endswith('.symbols'))
maps = []; data = {}
for f in files:
    fh = open(os.path.join(cdir, f), 'rb'); m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ); data[f] = m
    moff, mcnt = struct.unpack_from('<II', m, 0x10)
    for i in range(mcnt):
        a, s, fo, mp, ip = struct.unpack_from('<QQQII', m, moff + 32 * i)
        maps.append((a, s, fo, f))
def rd(v, n):
    for a, s, fo, f in maps:
        if a <= v < a + s: return data[f][v - a + fo: v - a + fo + n]
    return None
def cstr(v):
    b = rd(v, 200)
    if not b: return None
    e = b.find(b'\0')
    if e <= 0: return None
    s = b[:e]
    if all(32 <= c < 127 for c in s): return s.decode()
def desc(v):
    s = cstr(v)
    if s and len(s) > 2: return '"%s"' % s
    b = rd(v, 32)
    if b:
        isa, fl, p, ln = struct.unpack('<QQQQ', b)
        if fl & 0xffff == 0x7c8:
            s = cstr(p & 0xfffffffff)
            if s: return '@"%s"' % s
        q = struct.unpack('<Q', b[:8])[0] & 0xfffffffff
        s = cstr(q)
        if s: return '*"%s"' % s
    return ''
cs = Cs(CS_ARCH_ARM64, CS_MODE_ARM); cs.detail = False; cs.skipdata = True
code = rd(lo, hi - lo)
regs = {}
for i in cs.disasm(code, lo):
    ann = ''
    ops = i.op_str
    if i.mnemonic == 'adrp':
        r = ops.split(',')[0]; regs[r] = int(ops.split('#')[1], 16)
    elif i.mnemonic == 'add' and '#' in ops:
        p = [x.strip() for x in ops.split(',')]
        if p[1] in regs:
            try:
                v = regs[p[1]] + int(p[2].lstrip('#'), 16); regs[p[0]] = v; ann = hex(v) + ' ' + desc(v)
            except ValueError: pass
    elif i.mnemonic in ('ldr', 'ldrsw') and '[' in ops and '#' in ops:
        p = ops.split('[')[1].rstrip(']!').split(',')
        if p[0].strip() in regs:
            try:
                v = regs[p[0].strip()] + int(p[1].strip().lstrip('#'), 16); ann = hex(v) + ' ' + desc(v)
            except (ValueError, IndexError): pass
    print('%x: %-7s %s  %s' % (i.address, i.mnemonic, ops, ann))
