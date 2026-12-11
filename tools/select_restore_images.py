#!/usr/bin/env python3
"""Print the OS, SystemOS and AppOS DMG paths from one IPSW build identity."""

import argparse
import plistlib
from pathlib import Path
from stat import S_ISREG
from xml.parsers.expat import ExpatError


COMPONENTS = ('OS', 'Cryptex1,SystemOS', 'Cryptex1,AppOS')
ERASE_VARIANT = 'Customer Erase Install (IPSW)'


def select_restore_images(manifest, board, build):
    if not isinstance(manifest, dict) or manifest.get('ProductBuildVersion') != build:
        raise ValueError(f'BuildManifest does not identify build {build}')
    identities = manifest.get('BuildIdentities')
    if not isinstance(identities, list):
        raise ValueError('BuildManifest does not contain BuildIdentities')

    candidates = []
    for identity in identities:
        if not isinstance(identity, dict):
            continue
        info = identity.get('Info')
        if not isinstance(info, dict):
            continue
        device_class = info.get('DeviceClass')
        if (isinstance(device_class, str) and device_class.casefold() == board.casefold()
                and info.get('Variant') == ERASE_VARIANT and info.get('RestoreBehavior') == 'Erase'):
            candidates.append(identity)
    if len(candidates) != 1:
        raise ValueError(f'Expected one {ERASE_VARIANT} identity for {board}, found {len(candidates)}')

    components = candidates[0].get('Manifest')
    if not isinstance(components, dict):
        raise ValueError('The selected identity does not contain a component manifest')

    names = []
    for key in COMPONENTS:
        component = components.get(key)
        info = component.get('Info') if isinstance(component, dict) else None
        name = info.get('Path') if isinstance(info, dict) else None
        if (not isinstance(name, str) or not name.lower().endswith('.dmg')
                or any(char in name for char in '/\\:')
                or any(ord(char) < 32 or ord(char) == 127 for char in name)):
            raise ValueError(f'{key} does not specify a DMG basename')
        names.append(name)
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError('OS, SystemOS and AppOS must name distinct DMG files')
    return names


def resolve_images(directory, names):
    directory = directory.resolve(strict=True)
    if not directory.is_dir():
        raise ValueError(f'{directory} is not a DMG directory')

    paths = [directory / name for name in names]
    files = set()
    for path in paths:
        stat = path.lstat()
        if not S_ISREG(stat.st_mode):
            raise ValueError(f'{path} is not a regular DMG file')
        file_id = (stat.st_dev, stat.st_ino)
        if file_id in files:
            raise ValueError(f'{path} aliases another selected DMG')
        files.add(file_id)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path, help='Path to the IPSW BuildManifest.plist')
    parser.add_argument('--board', required=True, help='BuildIdentity DeviceClass')
    parser.add_argument('--build', required=True, help='Expected ProductBuildVersion')
    parser.add_argument('--image-dir', type=Path, help='Verify and print paths in this extracted DMG directory')
    args = parser.parse_args()

    try:
        with args.manifest.open('rb') as file:
            manifest = plistlib.load(file)
        images = select_restore_images(manifest, args.board, args.build)
        if args.image_dir is not None:
            images = resolve_images(args.image_dir, images)
    except (OSError, ValueError, ExpatError) as error:
        parser.error(str(error))

    for image in images:
        print(image)


if __name__ == '__main__':
    main()
