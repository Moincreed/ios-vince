#!/usr/bin/env python3
"""Give a vince device tree the identity of the fifth-generation iPad (iPad6,11 / J71sAP), for an iPadOS 16 root.

  ipad_adt.py VINCE.adt J71S.adt OUT.adt [--width 1088 --height 2176] [--scale 2]

VINCE.adt is the tree of a working vince boot image (cut out by work/repack_boot.py), J71S.adt the raw
DeviceTree.j71sap.im4p of the iPad restore (adt.py unwrap). The hardware nodes stay as they are: only the
names, the /product node and the size of the screen change. Boot-args to match: vincefb_lw / vincefb_lh.

The screen must not be exactly 1080x2160: the kernel lets the display controller show iOS's picture only through
the scaler (SweetFramebuffer.cpp fScaled). 1088x2176 is 544x1088 points and fills the 1080x2160 panel.
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402


def child(node, name):
    for c in node.children:
        if c.name == name:
            return c
    raise SystemExit(f'no node {name} under {node.name}')


def put(node, key, value):
    for i, (k, f, v) in enumerate(node.props):
        if k == key:
            node.props[i] = (k, f, value)
            return
    node.props.append((key, 0, value))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('vince'); ap.add_argument('ipad'); ap.add_argument('out')
    ap.add_argument('--width', type=int, default=1088)
    ap.add_argument('--height', type=int, default=2176)
    ap.add_argument('--scale', type=int, default=2)
    a = ap.parse_args()
    u32 = lambda v: struct.pack('<I', v)
    root, _ = adt.parse(adt.load(a.vince))
    ipad, _ = adt.parse(adt.load(a.ipad))
    if ipad.prop('model') != b'iPad6,11\0':
        raise SystemExit('the second tree is not an iPad6,11')

    put(root, 'compatible', b'J71sAP\0iPad6,11\0xiaomi,vince\0qcom,msm8953\0AppleARM\0\0')
    put(root, 'model', b'iPad6,11\0')
    chosen = child(root, 'chosen')
    put(chosen, 'chip-id', u32(0x8000))
    put(chosen, 'board-id', u32(0x10))
    put(chosen, 'display-scale', u32(a.scale))
    disp0 = child(child(root, 'arm-io'), 'disp0')
    put(disp0, 'canvas-width', u32(a.width))
    put(disp0, 'canvas-height', u32(a.height))
    # /buttons home-button-type stays 2 (no home button: gestures), as this phone has none.

    product, donor = child(root, 'product'), child(ipad, 'product')
    phandle = product.prop('AAPL,phandle')
    # wifi-chipset stays this phone's (4357 from the iPhone X tree): with the iPad's '4355', bluetoothd exits with 1 a
    # minute after it starts, over and over.
    keep = {k: v for k, f, v in product.props if k in ('wifi-chipset',)}
    # Placeholders are filled in by iBoot from the device's own storage: there is nothing to fill them with here.
    product.props = [('name', 0, b'product\0'), ('AAPL,phandle', 0, phandle)]
    product.props += [(k, 0, v) for k, f, v in donor.props if not f and k not in ('name', 'AAPL,phandle')]
    for k, v in keep.items():
        put(product, k, v)
    put(product, 'artwork-scale-factor', u32(a.scale))
    # The donor's camera, facetime, maps and audio nodes are left out, as in the iPhone X tree of this port.
    product.children = []

    with open(a.out, 'wb') as f:
        f.write(adt.serialize(root))
    again, _ = adt.parse(open(a.out, 'rb').read())
    print(again.prop('model'), len(child(again, 'product').props), 'product properties,', os.path.getsize(a.out), 'bytes')


if __name__ == '__main__':
    main()
