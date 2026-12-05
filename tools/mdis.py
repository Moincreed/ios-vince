import struct, sys
sys.path.insert(0, 'C:/vince/work/tools')
from macho_xref import d, v2f, sects, f2v
from capstone import *
cs = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
a = int(sys.argv[2], 16); n = int(sys.argv[3])
# objc selref / cfstring annotation
def cstr(va):
    fo = v2f(va)
    if fo is None: return None
    e = d.find(b'\0', fo); return d[fo:e][:60].decode('latin1')
code = d[v2f(a):v2f(a) + 4 * n]
pages = {}
for ins in cs.disasm(code, a):
    note = ''
    if ins.mnemonic == 'adrp':
        pages[ins.op_str.split(',')[0]] = int(ins.op_str.split('#')[1], 16)
    elif ins.mnemonic in ('add', 'ldr') and '#' in ins.op_str:
        ops = [x.strip() for x in ins.op_str.replace('[', '').replace(']', '').split(',')]
        base = ops[1]
        if base in pages:
            t = pages[base] + int(ops[2].lstrip('#'), 16) if len(ops) > 2 and ops[2].startswith('#') else None
            fo = v2f(t) if t is not None else None
            if fo is not None:
                p, = struct.unpack_from('<Q', d, fo)
                for sg, sn, sa, ss, so in sects:
                    if sa <= t < sa + ss:
                        if sn == '__objc_selrefs': note = 'sel ' + str(cstr(0x100000000 + (p & 0xfffffffff)))
                        elif sn == '__cfstring':
                            q, = struct.unpack_from('<Q', d, fo + 16); note = 'cfstr ' + str(cstr(0x100000000 + (q & 0xfffffffff)))
                        elif sn in ('__cstring',): note = 'str ' + str(cstr(t))
                        else: note = sn
    print('%x: %-8s %s %s' % (ins.address, ins.mnemonic, ins.op_str, ('; ' + note) if note else ''))
