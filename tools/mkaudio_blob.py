#!/usr/bin/env python3
"""Make the sound blob for bsd/dev/vince_audio.c from the phone's own files (none of which are in this repository).

    mkaudio_blob.py ADSP_DIR tas2557_uCDSP.bin OUT

ADSP_DIR holds adsp.mdt and adsp.bNN (the modem partition's /image). OUT goes to userdata at 21 GiB (past the HFS+ volume).
"""
import hashlib, os, struct, sys


class R:
    def __init__(s, b): s.b, s.p = b, 0
    def u(s, n):
        v = int.from_bytes(s.b[s.p:s.p + n], 'big'); s.p += n; return v
    def raw(s, n):
        v = s.b[s.p:s.p + n]; s.p += n; return v
    def name(s):
        s.p += 64; s.p = s.b.index(b'\0', s.p) + 1


def tas_parse(b):
    r = R(b)
    assert r.raw(4) == b'5552'
    _, _, _, _, drv, _ = [r.u(4) for _ in range(6)]
    r.name(); r.u(4); r.u(4)

    def block():
        t = r.u(4)
        if drv >= 0x200: r.raw(4)
        return t, r.raw(4 * r.u(4))

    def data():
        r.name(); return [block() for _ in range(r.u(2))]
    pll, prog, cfg = [], [], []
    for _ in range(r.u(2)): r.name(); pll.append(block())
    for _ in range(r.u(2)): r.name(); r.u(1); r.u(2); prog.append(data())
    for _ in range(r.u(2)):
        r.name()
        if drv >= 0x300 or 0x101 <= drv < 0x200: r.u(2)
        r.u(1); r.u(1); r.u(4); cfg.append(data())
    assert r.p == len(b)
    return pll, prog, cfg


def W(book, page, reg, data):
    return struct.pack('<BBBBH', 0, book, page, reg, len(data)) + bytes(data)


def MS(n): return struct.pack('<BBBBH', 1, 0, 0, 0, n)
def RMW(book, page, reg, mask, val): return struct.pack('<BBBBHBB', 2, book, page, reg, 2, mask, val)


END = struct.pack('<BBBBH', 255, 0, 0, 0, 0)


def cmds(c):
    i, n, out = 0, len(c) // 4, b''
    while i < n:
        b, p, o, d = c[4 * i:4 * i + 4]; i += 1
        if o <= 0x7f: out += W(b, p, o, [d])
        elif o == 0x81: out += MS((b << 8) + p)
        elif o == 0x85:
            L = (b << 8) + p; q = c[4 * i:]
            out += W(q[0], q[1], q[2], q[3:3 + L]); i += 1
            if L >= 2: i += (L - 2) // 4 + 1
        else: raise SystemExit('bad command %#x' % o)
    return out


def tas_streams(b):
    pll, prog, cfg = tas_parse(b)
    init = W(0, 0, 1, [1]) + MS(2)
    for r, v in ((21, 5), (45, 0x21), (46, 0x21), (37, 0x5a)): init += W(0, 0, r, [v])
    for r, v in ((106, 0x71), (108, 0x11), (109, 0x11), (110, 0x11), (111, 1), (64, 7), (114, 0x80)): init += W(0, 1, r, [v])
    init += RMW(0, 1, 1, 0x18, 0) + RMW(0, 1, 1, 1, 1)
    for t, c in prog[0]:
        if t == 1: init += cmds(c)
    init += cmds(pll[0][1])
    for want in (4, 3):
        for t, c in cfg[0]:
            if t == want: init += cmds(c)
    start = b''.join(W(b, p, r, [v]) for b, p, r, v in ((0, 1, 77, 0x15), (0, 1, 61, 1), (0, 1, 62, 1), (0, 0, 5, 0xa0),
            (0, 0, 5, 0xa3), (0, 0, 4, 0xf8))) + MS(2) + W(0, 0, 44, [0x2b]) + W(0, 0, 7, [0]) + W(100, 0, 7, [0])
    stop = W(0, 0, 44, [0]) + W(100, 0, 7, [1]) + MS(10) + W(0, 0, 7, [3]) + W(0, 0, 4, [0x60]) + MS(2) + W(0, 0, 5, [0]) + \
        W(0, 0, 4, [0]) + W(0, 1, 61, [0]) + W(0, 1, 62, [0]) + W(0, 1, 77, [0])
    out, off = b'', []
    for s in (init, start, stop):
        off.append(len(out)); out += s + END
    return out, off


def main():
    d, tasf, outf = sys.argv[1:4]
    mdt = open(os.path.join(d, 'adsp.mdt'), 'rb').read()
    phoff, n = struct.unpack_from('<I', mdt, 28)[0], struct.unpack_from('<H', mdt, 44)[0]
    ph = [struct.unpack_from('<8I', mdt, phoff + 32 * i) for i in range(n)]
    loads = [(i, p) for i, p in enumerate(ph) if p[0] == 1 and (p[6] >> 24 & 7) != 2 and p[5]]
    base = min(p[3] for _, p in loads); span = max(p[3] + p[5] for _, p in loads) - base
    b1 = open(os.path.join(d, 'adsp.b01'), 'rb').read()
    body = bytearray(); start = 2
    def add(b):
        s = start + len(body) // 512
        body.extend(b); body.extend(bytes(-len(body) % 512)); return s
    tas, off = tas_streams(open(tasf, 'rb').read())
    ms, ts = add(mdt), add(tas)
    chunks = []
    for i, p in loads:
        if not p[4]: continue
        b = open(os.path.join(d, 'adsp.b%02d' % i), 'rb').read()
        assert len(b) == p[4], i
        assert hashlib.sha256(b).digest() == b1[40 + 32 * i:72 + 32 * i], 'segment %d hash' % i
        chunks.append((add(b), len(b), p[3] - base, 0))
    assert len(chunks) <= 24
    h = struct.pack('<8s6I4I', b'VADSP01\0', len(chunks), span, ms, len(mdt), ts, len(tas), *off, 0)
    h += b''.join(struct.pack('<4I', *c) for c in chunks)
    open(outf, 'wb').write(h.ljust(1024, b'\0') + body)
    print('%d segments, span %#x, TAS %d bytes %s, blob %d bytes' % (len(chunks), span, len(tas), off, 1024 + len(body)))


main()
