"""Make sideloaded apps visible on the iPad root, after tools/sideload.py and one boot (recovery, adb).

    python tools/ipad_show_app.py com.google.ios.youtube [more bundle ids]

The iPad's SpringBoard hides apps in /Applications that are not on Apple's list, until SBShowNonDefaultSystemApps is set
(the change to the dyld cache in ipad_kb_patch.py does the same for good), and it does not put a new one on the home screen by itself. This reads the phone's SpringBoard settings and saved layout
(read-only, from the HFS+ volume), adds the setting and the icons on the last page, and sends both back as a one-time
VINCEAPP archive. With --reset-list it also blanks the LaunchServices databases, which iPadOS then builds again: needed once
after sideload.py, because the kernel only deletes them at the path of the old iPhone root.
"""
import hashlib
import plistlib
import os
import struct
import subprocess
import sys
import tempfile
import time

import sideload

U = '/dev/block/bootdevice/by-name/userdata'


def rd(off, n):
    d = subprocess.run([sideload.ADB, 'exec-out', 'dd if=%s bs=4096 skip=%d count=%d 2>/dev/null' % (U, off // 4096, n // 4096)],
                       capture_output=True).stdout
    assert len(d) == n
    return d


def find(names):
    """{path: bytes} of the files with these names in the phone's HFS+ volume."""
    v = rd(0, 4096)[1024:1536]
    bs, = struct.unpack('>I', v[40:44])
    size, = struct.unpack('>Q', v[272:280])
    ext = struct.unpack('>16I', v[288:352])
    cat = b''
    for i in range(0, 16, 2):
        o, n = ext[i] * bs, ext[i + 1] * bs
        while n:
            c = min(n, 64 << 20)
            cat += rd(o, c)
            o, n = o + c, n - c
    node, = struct.unpack('>H', cat[32:34])
    folders, hits = {}, []
    for k in range(0, min(len(cat), size), node):
        n = cat[k:k + node]
        if n[8] != 0xff:
            continue
        for r in range(struct.unpack('>H', n[10:12])[0]):
            o, = struct.unpack('>H', n[node - 2 * (r + 1):node - 2 * r])
            kl, par, nl = struct.unpack('>HIH', n[o:o + 8])
            nm = n[o + 8:o + 8 + 2 * nl].decode('utf-16-be', 'replace')
            d = o + 2 + kl
            d += d & 1
            t, = struct.unpack('>H', n[d:d + 2])
            if t == 1:
                folders[struct.unpack('>I', n[d + 8:d + 12])[0]] = (par, nm)
            elif t == 2 and nm in names:
                hits.append((par, nm, struct.unpack('>Q', n[d + 88:d + 96])[0], struct.unpack('>16I', n[d + 104:d + 168])))
    out = {}
    for par, nm, s, e in hits:
        p = '/' + nm
        while par in folders and par != 2:
            par, q = folders[par][0], folders[par][1]
            p = '/' + q + p
        if p.startswith('/private/var/mobile/'):
            out[p] = b''.join(rd(e[i] * bs, e[i + 1] * bs) for i in range(0, 16, 2) if e[i + 1])[:s]
    return out


def main():
    ids = [a for a in sys.argv[1:] if not a.startswith('--')]
    names = ['com.apple.springboard.plist', 'IconState.plist', 'com.apple.LaunchServices-4035-v2.csstore',
             'SystemDataOnly-com.apple.LaunchServices-4035-v2.csstore']
    files = []
    for path, data in find(names).items():
        if path.endswith('.csstore'):
            if '--reset-list' in sys.argv:
                files.append((path, b'\0' * 4096))
            continue
        p = plistlib.loads(data)
        if path.endswith('IconState.plist'):
            new = [b for b in ids if b not in str(p)]
            p['iconLists'][-1] += new
            print('icons added to page %d: %s' % (len(p['iconLists']), new))
        else:
            p['SBShowNonDefaultSystemApps'] = True
        # the kernel does not cut an existing file: a shorter one would keep the old end and be refused
        files.append((path, plistlib.dumps(p).ljust(len(data), b'\n')))
    assert len([1 for p, _ in files if p.endswith('.plist')]) == 2, files
    pos = 1 + (len(files) * 256 + 511) // 512
    table = body = b''
    for path, data in files:
        table += struct.pack('<4I', pos, len(data), 0o644, 0) + path.encode().ljust(240, b'\0')
        body += data.ljust((len(data) + 511) // 512 * 512, b'\0')
        pos += (len(data) + 511) // 512
        print('  ', path, len(data))
    arc = struct.pack('<8sII', b'VINCEAPP', int(time.time()), len(files)) + hashlib.sha256(table).digest()
    arc = arc.ljust(512, b'\0') + table.ljust((len(table) + 511) // 512 * 512, b'\0') + body
    out = os.path.join(tempfile.gettempdir(), 'vince-show.arc')
    open(out, 'wb').write(arc)
    sideload.push(out, len(arc))


main()
