#!/usr/bin/env python3
"""Rebuild a vince iOS boot image with a new XNU kernel, keeping everything else.

  repack_boot.py BASE_BOOT.img KERNEL.macho OUT.img [--cmdline "..."]

Takes from BASE_BOOT.img: the Android boot header, the Vince Boot Shim (kernel slot), the ADT and
command line inside the VINCEXNU payload (ramdisk slot), and the VWCNSS01 Wi-Fi firmware blob that
sits after the payload. Only the kernel segments are rebuilt (tools/mkpayload_vince.py build()).
"""
import argparse, hashlib, importlib.util, os, struct, sys

TOOLS = r"C:\vince\ios-vince\tools"
sys.path.insert(0, TOOLS)                     # tools/adt.py stands in for upstream/ios-sweet/tools/adt.py
spec = importlib.util.spec_from_file_location("mkpayload_vince", os.path.join(TOOLS, "mkpayload_vince.py"))
mp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mp)

ap = argparse.ArgumentParser()
ap.add_argument("base"); ap.add_argument("kernel"); ap.add_argument("out")
ap.add_argument("--cmdline")
ap.add_argument("--adt-u32", action="append", default=[], help="NODE:PROP=VALUE, set a u32 property of the named ADT node")
ap.add_argument("--adt-file", help="use this device tree instead of the one in BASE_BOOT.img (tools/ipad_adt.py)")
a = ap.parse_args()

d = open(a.base, "rb").read()
magic, ks, kaddr, rs, raddr, ss, saddr, tags, page = struct.unpack_from("<8s8I", d, 0)
assert magic == b"ANDROID!" and ss == 0
rup = lambda n: (n + page - 1) // page * page
ko, ro = page, page + rup(ks)
pend = ro + rup(rs)
payload = d[ro:ro + rs]
assert payload[:8] == b"VINCEXNU"
adt_off, adt_len = struct.unpack_from("<2Q", payload, 0x20)
adt_blob = payload[adt_off:adt_off + adt_len]
cmdline = a.cmdline or payload[0x48:0x48 + 608].split(b"\0")[0].decode()
trailer = d[pend:]                            # zero padding + VWCNSS01 blob at a fixed offset

if a.adt_file:
    adt_blob = open(a.adt_file, "rb").read()

if a.adt_u32:
    import adt as adtlib
    root, _ = adtlib.parse(adt_blob)
    def find(n, name):
        if n.name == name:
            return n
        for c in n.children:
            r = find(c, name)
            if r:
                return r
    for spec in a.adt_u32:
        nn, rest = spec.split(":", 1)
        pn, val = rest.split("=", 1)
        n = find(root, nn)
        assert n, "no ADT node " + nn
        v = struct.pack("<I", int(val, 0))
        n.props = [(k, f, x) for k, f, x in n.props if k != pn] + [(pn, 0, v)]
        print("ADT", nn, pn, "=", val)
    adt_blob = adtlib.serialize(root)
adt_path = a.out + ".adt"
open(adt_path, "wb").write(adt_blob)
new_payload, info = mp.build(a.kernel, adt_path, cmdline)
os.remove(adt_path)

hdr = bytearray(d[:page])
struct.pack_into("<I", hdr, 16, len(new_payload))
sha = hashlib.sha1()
for blob in (d[ko:ko + ks], new_payload, b""):
    sha.update(blob); sha.update(struct.pack("<I", len(blob)))
hdr[576:608] = sha.digest().ljust(32, b"\0")
body = bytearray(hdr) + d[ko:ko + rup(ks)] + new_payload + b"\0" * (rup(len(new_payload)) - len(new_payload))
blob_at = len(d) - len(trailer.lstrip(b"\0"))
assert len(body) <= blob_at, "new payload runs into the Wi-Fi firmware blob"
body += b"\0" * (blob_at - len(body)) + d[blob_at:]
open(a.out, "wb").write(body)
print("payload", len(payload), "->", len(new_payload), "| same payload:", new_payload == payload)
print("cmdline:", cmdline)
print("wrote", a.out, len(body))
