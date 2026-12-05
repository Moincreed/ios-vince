"""tracev3 reader, second step: map every firehose chunk to its process (pid and binary path from uuidtext), and
print the printable strings of each chunk prefixed with the process name. Strings only, no format strings."""
import os, re, struct, sys
sys.path.insert(0, os.path.dirname(__file__))
from tracev3_strings import chunks, bv41

UUIDTEXT = sys.argv[1]
pat = re.compile(rb'[\x20-\x7e]{%d,}' % int(sys.argv[2]))
names = {}

def binpath(uuid):
    if uuid in names:
        return names[uuid]
    h = uuid.hex().upper()
    p = os.path.join(UUIDTEXT, h[:2], h[2:])
    name = '?' + h[:8]
    try:
        d = open(p, 'rb').read()
        # footer: the image path is the last NUL-terminated string
        tail = d.rstrip(b'\0').rsplit(b'\0', 1)[-1]
        name = tail.decode('utf-8', 'replace').rsplit('/', 1)[-1]
    except OSError:
        pass
    names[uuid] = name
    return name

def catalog(body):
    sub_off, proc_off, nproc, sc_off, nsc = struct.unpack_from('<5H', body, 0)
    uuids = [body[24 + 16 * i:40 + 16 * i] for i in range(sub_off // 16)]
    off = 24 + proc_off
    procs = {}
    for _ in range(nproc):
        idx, unk, main_i, dsc_i, p1 = struct.unpack_from('<4HQ', body, off)
        p2, pid, euid, unk2, nu, unk3 = struct.unpack_from('<6I', body, off + 16)
        off += 40 + nu * 16
        nsub, unk4 = struct.unpack_from('<2I', body, off)
        off += 8 + nsub * 6
        off = (off + 7) & ~7
        name = binpath(uuids[main_i]) if main_i < len(uuids) else '?'
        procs[(p1, p2)] = (pid, name)
    return procs

for path in sys.argv[3:]:
    data = open(path, 'rb').read()
    procs = {}
    for tag, body in chunks(data):
        if tag == 0x600b:
            try:
                procs = catalog(body)
            except Exception as e:
                print('catalog error', e)
                procs = {}
        elif tag == 0x600d:
            try:
                dec = bv41(body)
            except Exception:
                continue
            for t2, b2 in chunks(dec):
                if t2 != 0x6001 or len(b2) < 32:
                    continue
                p1, = struct.unpack_from('<Q', b2, 0)
                p2, = struct.unpack_from('<I', b2, 8)
                pid, name = procs.get((p1, p2), (-1, '?'))
                for s in pat.findall(b2[32:]):
                    print('%s[%d] %s' % (name, pid, s.decode()))
