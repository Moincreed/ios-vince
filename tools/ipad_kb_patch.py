"""Full-screen keyboard for the iPad port: three 4-byte changes to UIKitCore, and one to QuartzCore for Safari video, in the iPadOS 16.7.x dyld shared cache
(J71sAP, cache uuid 9bec380a..., subcache .03). Usage:
  ipad_kb_patch.py CACHE_DIR                 show the places and their bytes
  ipad_kb_patch.py CACHE_DIR --file F.03     patch a copy of dyld_shared_cache_arm64.03 (or .21) in place (new|old with --undo)

Why: on a screen taller than an iPad (768x1536 points) iPadOS
 1. picks the keyboard type from a table of iPad sizes (UIKeyboardComputeKeyboardIdiomFromScreenTraits); a size
    that is not in the table gets the type of a bigger iPad, which has no layout for a 768-wide screen;
 2. treats any screen taller than 1194 points as a 12.9" iPad Pro (UIKeyboardGetDerivedKeyboardForSpecificOrientation)
    and builds a "derived" keyboard whose height comes out as 24 points, so the keys sit below the screen.
The changes make every size use the 768x1024 keyboard type and skip the 12.9" path, as a real 768x1024 iPad does.
The QuartzCore change: CoreAnimation hands a video to the display as a layer of its own (420v, scaled). Our display
driver shows one BGRA layer only, so the video was black. Now CoreAnimation draws it into the normal picture.
The kernel does not check 16K-page code hashes on this port (patch 0093), so the edited cache loads as it is.
On the phone the file lies whole on userdata; auto/dscpatch.py (scratchpad) wrote these bytes there from recovery,
checking the 64 bytes around each place first.
"""
import os, struct, sys, mmap

PATCHES = [
    # vm address, stock bytes, new bytes, what
    (0x18909e454, 'c9008052', '09008052', 'idiom table: mov w9,#6 -> mov w9,#0 (no size table, idiom stays iPad)'),
    (0x1896d17a0, 'f3d79f1a', '13008052', 'derived keyboard: cset w19,gt (height > 1194) -> mov w19,#0'),
    (0x1896d1880, 'e8c79f1a', '28008052', 'derived keyboard: cset w8,le (height <= 1194) -> mov w8,#1'),
    (0x18835f39c, '540100b4', '0a000014', 'QuartzCore detach layer: cbz x20 -> b (no display layers: video is drawn by the GPU)'),
    (0x1884be6b8, 'e8979f1a', '28008052', 'QuartzCore: look once for IOAcceleratorES (there is none), not 300 times 0.1 s: pages were blank for up to 30 s'),
    (0x1c54f3c74, '60000036', '1f2003d5', 'SpringBoard (.21) _updateVisibilityPreferences: tbz -> nop (show apps in /Applications that are not on Apple\'s list)'),
]


def place(cache_dir, vm):
    for sub in ('.03', '.21'):
        with open(os.path.join(cache_dir, 'dyld_shared_cache_arm64' + sub), 'rb') as fh:
            m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
            moff, mcnt = struct.unpack_from('<II', m, 0x10)
            for i in range(mcnt):
                a, s, fo, mp, ip = struct.unpack_from('<QQQII', m, moff + 32 * i)
                if a <= vm < a + s:
                    o = vm - a + fo
                    return sub, o, m[o:o + 4].hex()
    raise SystemExit('0x%x is not in subcache .03 or .21' % vm)


def main():
    cache = sys.argv[1]
    undo = '--undo' in sys.argv
    target = sys.argv[sys.argv.index('--file') + 1] if '--file' in sys.argv else None
    for vm, old, new, what in PATCHES:
        sub, o, cur = place(cache, vm)
        print('0x%x %s+0x%x %s (stock %s, new %s): %s' % (vm, sub, o, cur, old, new, what))
        if cur != old:
            raise SystemExit('the local cache does not have the stock bytes here: other iPadOS build?')
        if target and target.endswith(sub):
            want = bytes.fromhex(old if undo else new)
            with open(target, 'r+b') as t:
                t.seek(o)
                have = t.read(4)
                if have.hex() not in (old, new):
                    raise SystemExit('%s has %s at 0x%x' % (target, have.hex(), o))
                t.seek(o)
                t.write(want)


if __name__ == '__main__':
    main()
