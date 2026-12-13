"""Sideload apps onto the Redmi 5 Plus (vince) iOS port.

    python tools/sideload.py App1.ipa [App2.ipa | Some.app ...] [--push]

Makes a VINCEAPP archive (the format of bsd/dev/vince_rootfix.c) with each app in /Applications/<Name>.app.
The kernel unpacks it once at the next boot and has LaunchServices register the apps again.

--push writes the archive with adb while the phone is in recovery (TWRP): to the userdata partition, 22 GiB from its
start, which is past the 16 GiB iOS volume (the slot the kernel reads, VF_ARC_USER). Only that slot is written, and only
if it is all zeros or holds an earlier archive.

The apps must be decrypted (App Store copies are encrypted and cannot run) and have an arm64 (not only arm64e) build:
the phone's Cortex-A53 cannot run arm64e code. Each program is signed again, ad hoc, with its own entitlements.
"""
import hashlib
import os
import plistlib
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

SLOT_MIB = 22 * 1024            # where the kernel looks: 22 GiB into userdata (17, 18, 21: system archives, sound;
                                # 19-21: test runs)
SLOT_MAX = 1024 * 1024 * 1024   # 1 GiB, which leaves the console log at the end of userdata alone
ADB = os.environ.get('ADB', 'adb')

CPU_ARM64 = 0x0100000c
LC_ENCRYPTION_INFO_64 = 0x2c


class Refused(Exception):
    pass


def adhoc_sign(m, name):
    """Sign a thin arm64 Mach-O again, ad hoc, keeping its identifier and entitlements.

    A decrypted program keeps the App Store signature, whose page hashes are of the encrypted pages, so the kernel
    would find most of its pages invalid. The new signature hashes the pages as they are now (SHA-256, 4 KiB pages)."""
    ncmds, = struct.unpack('<I', m[16:20])
    filetype, = struct.unpack('<I', m[12:16])
    off = 32
    sig = linkedit = text = None
    for _ in range(ncmds):
        cmd, size = struct.unpack('<II', m[off:off + 8])
        if cmd == 0x1d:
            sig = off
        elif cmd == 0x19:
            seg = m[off + 8:off + 24].rstrip(b'\0')
            if seg == b'__LINKEDIT':
                linkedit = off
            elif seg == b'__TEXT':
                text = off
        off += size
    if sig is None:
        print('  note: %s is not signed; left as it is' % name)
        return m
    if linkedit is None or text is None:
        raise Refused('%s: no __TEXT or __LINKEDIT segment' % name)
    dataoff, datasize = struct.unpack('<II', m[sig + 8:sig + 16])
    if dataoff + datasize < len(m) - 16 or dataoff % 16:
        raise Refused('%s: the signature is not at the end of the file' % name)
    old = m[dataoff:dataoff + datasize]
    ident, ents, der = name.encode(), b'', b''
    if old[:4] == b'\xfa\xde\x0c\xc0':
        count, = struct.unpack('>I', old[8:12])
        for i in range(count):
            t, o = struct.unpack('>II', old[12 + 8 * i:20 + 8 * i])
            magic, ln = struct.unpack('>II', old[o:o + 8])
            if magic == 0xfade0c02 and t == 0:
                io, = struct.unpack('>I', old[o + 20:o + 24])
                ident = old[o + io:old.index(b'\0', o + io)]
            elif magic == 0xfade7171:
                ents = old[o:o + ln]
            elif magic == 0xfade7172:
                der = old[o:o + ln]
    reqs = struct.pack('>III', 0xfade0c01, 12, 0)
    blobs = [(2, reqs)] + ([(5, ents)] if ents else []) + ([(7, der)] if der else [])
    nspecial = 7 if der else 5 if ents else 2
    npages = (dataoff + 4095) // 4096
    ident_z = ident + b'\0'
    hash_off = 88 + len(ident_z) + nspecial * 32
    cd_len = hash_off + npages * 32
    head_len = 12 + 8 * (1 + len(blobs))
    total = head_len + cd_len + sum(len(b) for _, b in blobs)
    new_size = (total + 15) & ~15
    # the load commands first: they are in the first page, which is hashed too
    h = bytearray(m[:dataoff])
    struct.pack_into('<I', h, sig + 12, new_size)
    le_fileoff, = struct.unpack('<Q', h[linkedit + 40:linkedit + 48])
    le_vmsize, = struct.unpack('<Q', h[linkedit + 32:linkedit + 40])
    le_filesize = dataoff + new_size - le_fileoff
    struct.pack_into('<Q', h, linkedit + 48, le_filesize)
    struct.pack_into('<Q', h, linkedit + 32, max(le_vmsize, (le_filesize + 0x3fff) & ~0x3fff))
    h = bytes(h)
    text_fileoff, text_filesize = struct.unpack('<QQ', h[text + 40:text + 56])
    special = {i: bytes(32) for i in range(1, nspecial + 1)}
    for t, b in blobs:
        special[t] = hashlib.sha256(b).digest()
    cd = struct.pack('>IIIIIIIIIBBBBIIIIQQQQ', 0xfade0c02, cd_len, 0x20400, 0x2, hash_off, 88, nspecial, npages,
                     dataoff, 32, 2, 0, 12, 0, 0, 0, 0, 0, text_fileoff, text_filesize, 1 if filetype == 2 else 0)
    assert len(cd) == 88
    cd += ident_z + b''.join(special[i] for i in range(nspecial, 0, -1))
    cd += b''.join(hashlib.sha256(h[p * 4096:min((p + 1) * 4096, dataoff)]).digest() for p in range(npages))
    assert len(cd) == cd_len
    index, body, at = b'', cd, head_len + cd_len
    index += struct.pack('>II', 0, head_len)
    for t, b in blobs:
        index += struct.pack('>II', t, at)
        body += b
        at += len(b)
    sb = struct.pack('>III', 0xfade0cc0, total, 1 + len(blobs)) + index + body
    assert len(sb) == total
    return h + sb.ljust(new_size, b'\0')


def arm64_slice(data, name):
    """The plain arm64 Mach-O of a file (thin or fat); None if it is not a Mach-O."""
    if data[:4] in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
        wide = data[3] == 0xbf
        n, = struct.unpack('>I', data[4:8])
        if n == 0 or n > 16:
            return None         # a Java class file has the same magic; not a Mach-O
        arches = []
        for i in range(n):
            if wide:
                ct, cs, off, sz, al, _ = struct.unpack('>iiQQII', data[8 + 32 * i:40 + 32 * i])
            else:
                ct, cs, off, sz, al = struct.unpack('>5i', data[8 + 20 * i:28 + 20 * i])
            arches.append((ct, cs & 0xffffff))
            if ct == CPU_ARM64 and (cs & 0xffffff) in (0, 1):
                return data[off:off + sz]
        raise Refused('%s: no plain arm64 build in it (cpu types %s); this phone cannot run arm64e or 32-bit code'
                      % (name, arches))
    if data[:4] == b'\xcf\xfa\xed\xfe':
        ct, cs = struct.unpack('<ii', data[4:12])
        if ct == CPU_ARM64 and (cs & 0xffffff) == 2:
            raise Refused('%s: only an arm64e build; this phone needs plain arm64' % name)
        return data
    return None


def check_not_encrypted(macho, name):
    ncmds, = struct.unpack('<I', macho[16:20])
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack('<II', macho[off:off + 8])
        if cmd == LC_ENCRYPTION_INFO_64:
            cryptid, = struct.unpack('<I', macho[off + 16:off + 20])
            if cryptid:
                raise Refused('%s is encrypted (an App Store copy): a decrypted .ipa is needed' % name)
        off += size


def notifications(files):
    """iOS keeps notification settings for an app in /Applications only with this key; without it the question whether
    the app may send notifications comes back each time it is answered. XML, and not shorter than before: the kernel
    does not cut a file that is already there."""
    out = []
    for name, data, mode in files:
        if name == 'Info.plist':
            p = plistlib.loads(data)
            p['SBAppUsesLocalNotifications'] = True
            data = plistlib.dumps(p).ljust(len(data), b'\n')
        out.append((name, data, mode))
    return out


def app_files(path):
    """[(path inside the .app, bytes, mode)] and the .app's name, from an .ipa or an .app folder."""
    out = []
    if os.path.isdir(path):
        app = os.path.basename(os.path.normpath(path))
        for dp, dn, fn in os.walk(path):
            dn.sort()
            if os.path.relpath(dp, path).replace(os.sep, '/').split('/')[0] == 'Watch':
                dn[:] = []
                continue
            for f in sorted(fn):
                full = os.path.join(dp, f)
                if os.path.islink(full):
                    print('  skipped symbolic link', full)
                    continue
                rel = os.path.relpath(full, path).replace(os.sep, '/')
                mode = 0o755 if os.stat(full).st_mode & stat.S_IXUSR else 0o644
                out.append((rel, open(full, 'rb').read(), mode))
        return app, notifications(out)
    z = zipfile.ZipFile(path)
    apps = sorted({n.split('/')[1] for n in z.namelist() if n.startswith('Payload/') and n.count('/') >= 2
                   and n.split('/')[1].endswith('.app')})
    if len(apps) != 1:
        raise Refused('%s: expected one Payload/*.app, found %s' % (path, apps))
    app = apps[0]
    pre = 'Payload/%s/' % app
    for info in z.infolist():
        if not info.filename.startswith(pre) or info.is_dir() or info.filename.startswith(pre + 'Watch/'):
            continue            # the Apple Watch app is not for this phone
        unix = info.external_attr >> 16
        if stat.S_ISLNK(unix):
            print('  skipped symbolic link', info.filename)
            continue
        mode = 0o755 if unix & stat.S_IXUSR else 0o644
        out.append((info.filename[len(pre):], z.read(info), mode))
    return app, notifications(out)


def build(inputs, out_path):
    entries = []            # (path, data or None for a directory, mode)
    for src in inputs:
        app, files = app_files(src)
        top = '/Applications/' + app
        print('%s -> %s (%d files)' % (src, top, len(files)))
        dirs = {top}
        programs = 0
        for rel, data, mode in files:
            macho = arm64_slice(data, rel)
            if macho is not None:
                check_not_encrypted(macho, rel)
                data, mode = adhoc_sign(macho, rel), 0o755
                programs += 1
            parts = rel.split('/')
            for i in range(1, len(parts)):
                dirs.add(top + '/' + '/'.join(parts[:i]))
            entries.append((top + '/' + rel, data, mode))
        print('  %d programs and libraries, all arm64, none encrypted, signed again' % programs)
        for d in dirs:
            entries.append((d, None, 0o755))
    # directories before what is in them
    entries.sort(key=lambda e: (e[0].count('/'), e[1] is not None, e[0]))
    n = len(entries)
    tsec = (n * 256 + 511) // 512
    pos = 1 + tsec
    table = b''
    with open(out_path, 'wb') as o:
        for p, data, mode in entries:
            b = p.encode('utf-8')
            if len(b) >= 240:
                raise Refused('path too long for the archive: ' + p)
            if data is None:
                table += struct.pack('<4I', 0, 0, mode, 1) + b.ljust(240, b'\0')
                continue
            table += struct.pack('<4I', pos, len(data), mode, 0) + b.ljust(240, b'\0')
            o.seek(pos * 512)
            o.write(data)
            pos += (len(data) + 511) // 512
        o.truncate(pos * 512)
        o.seek(0)
        ident = int(time.time()) & 0xffffffff
        o.write(struct.pack('<8sII', b'VINCEAPP', ident, n) + hashlib.sha256(table).digest())
        o.seek(512)
        o.write(table)
    size = pos * 512
    if size > SLOT_MAX:
        raise Refused('the archive is %d MiB, more than the 1024 MiB slot: sideload fewer apps at once' % (size >> 20))
    print('%s: %d entries, %.1f MiB, id %u' % (out_path, n, size / 1048576, ident))
    return size


def adb(*args, **kw):
    return subprocess.run([ADB] + list(args), check=True, capture_output=True, text=True, **kw).stdout


def push(arc, size):
    state = adb('get-state').strip()
    if state != 'recovery':
        raise Refused('the phone is in "%s": boot it into recovery (power + volume up) first' % state)
    u = '/dev/block/bootdevice/by-name/userdata'
    total = int(adb('shell', 'blockdev --getsize64 ' + u).strip())
    if total < (SLOT_MIB << 20) + SLOT_MAX:
        raise Refused('userdata is only %d MiB: no room for the sideload slot' % (total >> 20))
    first = adb('shell', 'dd if=%s bs=512 skip=%d count=1 2>/dev/null | od -An -tx1 -v' % (u, SLOT_MIB * 2048)).split()
    if bytes(int(x, 16) for x in first[:8]) == b'VINCEAPP':
        print('replacing the previous archive')
    else:
        mib = (size + 1048575) >> 20
        used = adb('shell', "dd if=%s bs=1048576 skip=%d count=%d 2>/dev/null | tr -d '\\000' | wc -c"
                   % (u, SLOT_MIB, mib)).strip()
        if used != '0':
            raise Refused('the sideload slot is not empty (%s bytes in use); not writing over it' % used)
        print('the slot is empty')
    adb('push', arc, '/tmp/sideload.arc')
    want = hashlib.sha256(open(arc, 'rb').read()).hexdigest()
    got = adb('shell', 'sha256sum /tmp/sideload.arc').split()[0]
    if got != want:
        raise Refused('the copy on the phone differs from the archive')
    adb('shell', 'dd if=/tmp/sideload.arc of=%s bs=1048576 seek=%d conv=notrunc 2>/dev/null && sync; '
        'echo 3 > /proc/sys/vm/drop_caches' % (u, SLOT_MIB))
    back = adb('shell', 'dd if=%s bs=512 skip=%d count=%d 2>/dev/null | sha256sum; rm /tmp/sideload.arc'
               % (u, SLOT_MIB * 2048, size // 512)).split()[0]
    if back != want:
        raise Refused('read back from userdata differs')
    print('written and checked; restart the phone into iOS and the apps appear on the home screen')


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if not args:
        sys.exit(__doc__)
    out = os.path.join(tempfile.gettempdir(), 'vince-sideload.arc')
    try:
        size = build(args, out)
        if '--push' in sys.argv:
            push(out, size)
    except Refused as e:
        sys.exit('sideload: ' + str(e))


if __name__ == '__main__':
    main()
