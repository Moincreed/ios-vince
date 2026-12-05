"""Rough reader for iOS unified log tracev3 files: decompress every chunkset (bv41 LZ4 blocks) and print printable
strings (dynamic log arguments, subsystem names), with the file and chunk they came from. No format strings."""
import re, struct, sys

def lz4_block(src, out_len):
    dst = bytearray(); i = 0; n = len(src)
    while i < n:
        tok = src[i]; i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]; i += 1; lit += b
                if b != 255: break
        dst += src[i:i + lit]; i += lit
        if i >= n: break
        off = src[i] | src[i + 1] << 8; i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]; i += 1; ml += b
                if b != 255: break
        ml += 4
        s = len(dst) - off
        for k in range(ml): dst.append(dst[s + k])
    return bytes(dst)

def chunks(data):
    i = 0
    while i + 16 <= len(data):
        tag, sub, size = struct.unpack_from('<IIQ', data, i)
        yield tag, data[i + 16:i + 16 + size]
        i += 16 + size
        i = (i + 7) & ~7

def bv41(blob):
    out = bytearray(); i = 0
    while i + 4 <= len(blob):
        m = blob[i:i + 4]
        if m == b'bv41':
            dlen, clen = struct.unpack_from('<II', blob, i + 4)
            out += lz4_block(blob[i + 12:i + 12 + clen], dlen); i += 12 + clen
        elif m == b'bv4-':
            dlen = struct.unpack_from('<I', blob, i + 4)[0]
            out += blob[i + 8:i + 8 + dlen]; i += 8 + dlen
        elif m == b'bv4$':
            break
        else:
            break
    return bytes(out)

if __name__ == '__main__':
    pat = re.compile(rb'[\x20-\x7e]{%d,}' % int(sys.argv[1]))
    for path in sys.argv[2:]:
        data = open(path, 'rb').read()
        for tag, body in chunks(data):
            if tag != 0x600d:
                continue
            try:
                dec = bv41(body)
            except Exception as e:
                print(path, 'chunk error', e); continue
            for s in pat.findall(dec):
                print(path.split('/')[-1], s.decode())
