import os, struct, sys, mmap
cdir = sys.argv[1]; t = int(sys.argv[2], 16)
for f in sorted(os.listdir(cdir)):
    if not f.startswith('dyld_shared_cache_arm64') or f.endswith('.symbols'): continue
    fh = open(os.path.join(cdir, f), 'rb'); m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    for pat in (struct.pack('<I', t & 0xffffffff), struct.pack('<I', (t - 0x180000000) & 0xffffffff)):
        j = m.find(pat)
        n = 0
        while j >= 0 and n < 5:
            print(f, hex(j), m[j-16:j+16].hex(' ', 8)); n += 1
            j = m.find(pat, j + 1)
