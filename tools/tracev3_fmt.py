"""tracev3 reader, third step: decode firehose log entries (format string from uuidtext or the shared cache strings in
uuidtext/dsc, plus arguments) and print 'process: message'. Usage: tracev3_fmt.py UUIDTEXT PROC_REGEX files..."""
import os, re, struct, sys
sys.path.insert(0, os.path.dirname(__file__))
from tracev3_strings import chunks, bv41

UT = sys.argv[1]
want = re.compile(sys.argv[2])
_files = {}

def ufile(uuid, dsc=False):
    h = uuid.hex().upper()
    p = os.path.join(UT, 'dsc', h) if dsc else os.path.join(UT, h[:2], h[2:])
    if p not in _files:
        try:
            _files[p] = open(p, 'rb').read()
        except OSError:
            _files[p] = None
    return _files[p]

def cstr(d, o):
    e = d.find(b'\0', o)
    return d[o:e].decode('utf-8', 'replace')

def fmt_main(uuid, off):
    d = ufile(uuid)
    if not d:
        return None
    n, = struct.unpack_from('<I', d, 12)
    base = 16 + 8 * n
    for i in range(n):
        start, size = struct.unpack_from('<II', d, 16 + 8 * i)
        if start <= off < start + size:
            return cstr(d, base + off - start)
        base += size
    return None

_dsc = {}
def fmt_dsc(uuid, off):
    d = ufile(uuid, True)
    if not d:
        return None
    if uuid not in _dsc:
        nr, = struct.unpack_from('<I', d, 8)
        _dsc[uuid] = [struct.unpack_from('<QII', d, 16 + 24 * i) for i in range(nr)]
    for ro, do, rs in _dsc[uuid]:
        if ro <= off < ro + rs:
            return cstr(d, do + off - ro)
    return None

def catalog(body):
    sub_off, proc_off, nproc = struct.unpack_from('<3H', body, 0)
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
        mu = uuids[main_i] if main_i < len(uuids) else None
        du = uuids[dsc_i] if dsc_i < len(uuids) else None
        procs[(p1, p2)] = (pid, mu, du)
    return procs

def name_of(mu):
    d = ufile(mu) if mu else None
    if not d:
        return '?'
    return d.rstrip(b'\0').rsplit(b'\0', 1)[-1].decode('utf-8', 'replace').rsplit('/', 1)[-1]

SPEC = re.compile(r'%(\{[^}]*\})?[-+ #0]*(\d+|\*)?(\.(\d+|\*))?(hh|h|ll|l|q|z|t|j|L)?([diouxXeEfgGcsSp@aA%])')

def render(fmt, args):
    out = []; pos = 0; ai = 0
    for m in SPEC.finditer(fmt):
        out.append(fmt[pos:m.start()]); pos = m.end()
        if m.group(6) == '%':
            out.append('%'); continue
        v = args[ai] if ai < len(args) else '?'
        ai += 1
        if isinstance(v, int):
            c = m.group(6)
            if c in 'xX': v = '%x' % (v & 0xffffffffffffffff)
            elif c == 'p': v = '0x%x' % v
            elif c in 'diu' and m.group(1) and 'bool' in m.group(1): v = 'YES' if v else 'NO'
            elif c in 'di' and v >= 1 << 63: v = v - (1 << 64)
        out.append(str(v))
    out.append(fmt[pos:])
    return ''.join(out)

def entry(b, flags, loc, procinfo):
    pid, mu, du = procinfo
    o = 0
    if flags & 0x1: o += 8
    priv = flags & 0x100
    if priv: o += 4
    o += 4  # pc
    large = 0; lsc = 0
    t = flags & 0xe
    if t == 0x8:
        o += 2
    elif t in (0x2, 0x4):
        if flags & 0x20: large, = struct.unpack_from('<H', b, o); o += 2
    elif t == 0xc:
        if flags & 0x20: large, = struct.unpack_from('<H', b, o); o += 2
        lsc, = struct.unpack_from('<H', b, o); o += 2
    elif t == 0xa:
        o += 16
    if flags & 0x200: o += 2
    if flags & 0x400: o += 1
    if flags & 0x800: return None
    if t == 0x2:
        fmt = fmt_main(mu, loc | large << 31) if mu else None
    elif t in (0x4, 0xc):
        off = loc
        if large: off |= large << 31
        if lsc: off |= (lsc >> 1) << 31
        fmt = fmt_dsc(du, off) if du else None
    else:
        return None
    if fmt is None:
        return None
    args = []
    if o + 2 <= len(b):
        n = b[o + 1]; o += 2
        items = []
        for _ in range(n):
            if o + 2 > len(b): break
            it, sz = b[o], b[o + 1]; o += 2
            if it in (0x0, 0x2):
                items.append(('n', int.from_bytes(b[o:o + sz], 'little'))); o += sz
            elif it == 0x1:
                items.append(('p', None)); o += sz
            elif it in (0x10, 0x12):
                continue
            elif it in (0x20, 0x22, 0x40, 0x42, 0x30, 0x32, 0xf2):
                so, ss = struct.unpack_from('<HH', b, o); o += 4
                items.append(('s', (so, ss)))
            else:
                if sz >= 4 and it & 0x1:
                    o += 4
                else:
                    o += sz
                items.append(('p', None))
        sbase = o
        for k, v in items:
            if k == 'n': args.append(v)
            elif k == 'p': args.append('<private>')
            else:
                so, ss = v
                args.append(b[sbase + so:sbase + so + ss].rstrip(b'\0').decode('utf-8', 'replace') if ss else '(null)')
    return render(fmt, args)

for path in sys.argv[3:]:
    data = open(path, 'rb').read()
    procs = {}
    for tag, body in chunks(data):
        if tag == 0x600b:
            try: procs = catalog(body)
            except Exception: procs = {}
        elif tag == 0x600d:
            try: dec = bv41(body)
            except Exception: continue
            for t2, b2 in chunks(dec):
                if t2 != 0x6001 or len(b2) < 32: continue
                p1, = struct.unpack_from('<Q', b2, 0); p2, = struct.unpack_from('<I', b2, 8)
                info = procs.get((p1, p2))
                if not info: continue
                nm = name_of(info[1])
                if not want.search(nm): continue
                pub, = struct.unpack_from('<H', b2, 16)
                end = 16 + pub; o = 32
                while o + 24 <= min(end, len(b2)):
                    at, lt, fl, loc = struct.unpack_from('<BBHI', b2, o)
                    if at == 0: break
                    ds, = struct.unpack_from('<H', b2, o + 22)
                    eb = b2[o + 24:o + 24 + ds]
                    if at == 4:
                        try:
                            m = entry(eb, fl, loc, info)
                        except Exception as e:
                            m = None
                        if m is not None:
                            print('%s[%d]: %s' % (nm, info[0], m.replace('\n', ' | ')))
                    o += 24 + ds
                    o = (o + 7) & ~7
