"""Sideload apps onto the Redmi 5 Plus (vince) iOS port.

    python tools/sideload.py App1.ipa [App2.ipa | Some.app ...] [--push]

Makes a VINCEAPP archive (the format of bsd/dev/vince_rootfix.c) with each app in /Applications/<Name>.app.
The kernel unpacks it once at the next boot and has LaunchServices register the apps again.

--push writes the archive with adb while the phone is in recovery (TWRP): to the userdata partition, 22 GiB from its
start, which is past the 16 GiB iOS volume (the slot the kernel reads, VF_ARC_USER). Only that slot is written, and only
if it is all zeros or holds an earlier archive.

The apps must be decrypted (App Store copies are encrypted and cannot run) and have an arm64 (not only arm64e) build:
the phone's Cortex-A53 cannot run arm64e code.
"""
import hashlib
import os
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
        return app, out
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
    return app, out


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
                data, mode = macho, 0o755
                programs += 1
            parts = rel.split('/')
            for i in range(1, len(parts)):
                dirs.add(top + '/' + '/'.join(parts[:i]))
            entries.append((top + '/' + rel, data, mode))
        print('  %d programs and libraries, all arm64, none encrypted' % programs)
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
