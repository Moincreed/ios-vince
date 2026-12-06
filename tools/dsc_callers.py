import sys, subprocess, re
# usage: dsc_callers.py START END STUBHEX... : prints the CF/C strings loaded in the 12 instructions before each call
import importlib.util
D = 'C:/vince/work/dsc'
lo, hi = sys.argv[1], sys.argv[2]; stubs = set(sys.argv[3:])
out = subprocess.run([sys.executable, 'C:/vince/work/tools/dsc_dis.py', D, lo, hi], capture_output=True, text=True, encoding='utf-8').stdout.splitlines()
for i, l in enumerate(out):
    m = re.search(r'bl\s+#0x([0-9a-f]+)', l)
    if m and m.group(1) in stubs:
        ss = [re.search(r'(@?"[^"]*")', x).group(1) for x in out[max(0, i - 14):i] if '"' in x]
        print(l.split(':')[0], m.group(1), ss)
