#!/usr/bin/env python3
"""Finish an iPadOS 16.7.16 root (iPad6,11) for vince: what the iPhone root got over time, in one step.

  sudo ipad-root-finish.py MOUNTED_ROOT FILES_DIR

MOUNTED_ROOT: the image of mkiosroot.sh, mounted read-write, after sweet-root-tweaks.py. FILES_DIR holds
  libdispatch.dylib     see vincedispatch in bsd/dev/vince_rootfix.c
  negronigl.dylib vincesafari.dylib vince-installer ngl_test   (branches gl-builds, userland-builds)
  InterfaceNamer.plist  its Info.plist with short wait times (Wi-Fi soon after boot)
  NegroniAudio NegroniAudio.plist
  wallpaper.jpg         shown on any screen size
"""
import os
import plistlib
import shutil
import struct
import sys

root, files = sys.argv[1:]
MOBILE = 501


def at(path):
    return os.path.join(root, path.lstrip('/'))


def put(path, data, mode=0o644, owner=0):
    if isinstance(data, dict):
        data = plistlib.dumps(data, fmt=plistlib.FMT_BINARY)
    p = at(path)
    missing = []
    d = os.path.dirname(p)
    while not os.path.isdir(d):
        missing.append(d)
        d = os.path.dirname(d)
    for d in reversed(missing):
        os.mkdir(d, 0o755)
        os.chown(d, owner, owner)
    if os.path.lexists(p):
        os.unlink(p)            # never through a hard link into a cryptex
    with open(p, 'wb') as f:
        f.write(data)
    os.chown(p, owner, owner)
    os.chmod(p, mode)
    print('wrote', path, len(data))


def have(name):
    with open(os.path.join(files, name), 'rb') as f:
        return f.read()


# launchd's job list
path = at('/System/Library/xpc/launchd.plist')
with open(path, 'rb') as f:
    plist = plistlib.load(f)
jobs = plist['LaunchDaemons']
for key in list(jobs):
    job = jobs[key]
    program = ' '.join([str(job.get('Program', ''))] + [str(a) for a in job.get('ProgramArguments', [])])
    if 'fsck' in key.lower() or 'fsck' in program.lower() or os.path.basename(key) in (
            'com.apple.mobileassetd.plist', 'com.apple.mobile.softwareupdated.plist',
            'com.apple.softwareupdateservicesd.plist', 'com.apple.triald.plist',
            'com.apple.AssetCacheLocatorService.plist'):
        del jobs[key]
        print('job removed:', key)
# as fairplayd.H2 on the iPhone: no keys here, it would crash and restart for ever. The kernel writes the stand-in.
fp = jobs['/System/Library/LaunchDaemons/com.apple.fairplayd.A2.plist']
assert fp['Program'] == '/usr/sbin/fairplayd.A2'
fp['Program'] = '/usr/libexec/vincefpd2'
# The iPhone's IOMFB_FDR_Loader job runs the app installer; this iPad has no such job.
jobs['/System/Library/LaunchDaemons/com.apple.iomfb_fdr_loader.plist'] = {
    'Label': 'com.apple.iomfb_fdr_loader', 'ProcessType': 'Interactive', 'RunAtLoad': True, 'ExitTimeOut': 5,
    'EnablePressuredExit': False, 'LimitLoadToSessionType': 'System',
    'ProgramArguments': ['/usr/bin//vince-installer', '--launchd_boot']}
put('/System/Library/xpc/launchd.plist', plist)

with open(at('/sbin/mount'), 'rb') as f:
    mount = f.read()
for name in ('fsck', 'fsck_apfs'):
    if os.path.exists(at('/sbin/' + name)):
        put('/sbin/' + name, mount, 0o755)

# Apple's removable apps: installd cannot install them here, so they are system apps
staged = at('/private/var/staged_system_apps')
for name in sorted(os.listdir(staged)):
    if name.endswith('.app'):
        to = at('/Applications/' + name)
        assert not os.path.exists(to), name
        os.rename(os.path.join(staged, name), to)
        for d, _, fs in os.walk(to):
            for p in [d] + [os.path.join(d, x) for x in fs]:
                os.lchown(p, 0, 0)
        print('system app:', name)
put('/private/var/tmp/vince-staged-apps-1', b'1\n')
# Archives for the iPhone root behind the volume (apps, Safari, sideloaded): already done, by their ids
put('/private/var/db/vince-apps', struct.pack('<I', 1))
put('/private/var/db/vince-safari', struct.pack('<I', 1))
put('/private/var/db/vince-userapps', struct.pack('<I', 0x6b194302))

put('/usr/lib/system/libdispatch.dylib', have('libdispatch.dylib'), 0o755)
put('/usr/lib/negronigl.dylib', have('negronigl.dylib'), 0o755)
put('/usr/lib/vincesafari.dylib', have('vincesafari.dylib'), 0o755)
put('/usr/bin/vince-installer', have('vince-installer'), 0o755)
put('/usr/libexec/vince-gputest', have('ngl_test'), 0o755)
put('/private/var/db/negronigl/clients', b'backboardd\n')
put('/private/var/db/negronigpu/off', b'1')
namer = '/System/Library/SystemConfiguration/InterfaceNamer.bundle/Info.plist'
with open(at(namer), 'rb') as f:
    old = plistlib.load(f)
new = plistlib.loads(have('InterfaceNamer.plist'))
print('InterfaceNamer changes:', {k: (old.get(k), new.get(k)) for k in set(old) | set(new) if old.get(k) != new.get(k)})
put(namer, have('InterfaceNamer.plist'))
hal = '/System/Library/Audio/Plug-Ins/HAL/NegroniAudio.driver/'
put(hal + 'NegroniAudio', have('NegroniAudio'), 0o755)
put(hal + 'Info.plist', have('NegroniAudio.plist'))

# The default wallpaper (7410) exists only for real iPad screens: one picture for any screen instead
stills = at('/Library/Wallpaper/Stills/iPad')
for name in os.listdir(stills):
    if name.startswith('7410.'):
        shutil.rmtree(os.path.join(stills, name))
w = '/Library/Wallpaper/Stills/iPad/7410.Vince.wallpaper/'
put(w + 'default@2x.jpg', have('wallpaper.jpg'))
put(w + 'Wallpaper.plist', {
    'appearanceAware': False, 'identifier': 7410, 'logicalScreenClass': 'any', 'name': 'Vince', 'version': 1,
    'thumbnailImageFileName': 'default@2x.jpg', 'assets': {'lockAndHome': {'default': {
        'identifier': 7410, 'name': 'Vince', 'type': 'Still', 'fullSizeImageFileName': 'default@2x.jpg',
        'thumbnailImageFileName': 'default@2x.jpg'}}}})

# What the kernel's root fix-up sets on the iPhone root's existing preference files
for name, values in (
        ('com.apple.Accessibility', {'ReduceMotionEnabled': True, 'EnhancedBackgroundContrastEnabled': False}),
        ('.GlobalPreferences', {'WebKit2GPUProcessForDOMRendering': False, 'WebKitDebugAcceleratedDrawingEnabled': False})):
    p = f'/private/var/mobile/Library/Preferences/{name}.plist'
    data = plistlib.load(open(at(p), 'rb')) if os.path.exists(at(p)) else {}
    data.update(values)
    put(p, data, 0o644 if name[0] == '.' else 0o600, MOBILE)
put('/private/var/db/vince-prefs-1', b'1\n')
put('/private/var/db/vince-prefs-2', b'1\n')

# System keybag: the image's placeholder ({'KeyBagKeys': b'SWEET'}, 5 bytes) is refused by the key store (it wants
# 44 bytes) and keybagd --init then reboots into recovery. A VINCEKB1 bag without a passcode.
put('/private/var/keybags/systembag.kb', {'KeyBagKeys': b'VINCEKB1' + struct.pack('<I', 0) + bytes(32)}, 0o600)
