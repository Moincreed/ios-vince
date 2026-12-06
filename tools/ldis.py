"""ldis.py START END : disassemble, naming bl targets from locals.txt (fast)"""
import subprocess,sys,re
out=subprocess.run([sys.executable,r'C:\vince\work\tools\dsc_dis.py',r'C:\vince\work\dsc',sys.argv[1],sys.argv[2]],capture_output=True,text=True,encoding='utf-8',errors='replace').stdout
T=set(re.findall(r'\bbl?\s+#0x([0-9a-f]+)',out))
N={}
for l in open(r'C:\vince\work\locals.txt','rb'):
    a,_,n=l.partition(b' ')
    a=a.decode()
    if a in T: N[a]=n.strip().decode()[:110]
miss=[t for t in T if t not in N and not(int(sys.argv[1],16)<=int(t,16)<int(sys.argv[2],16))]
if miss:
    o=subprocess.run([sys.executable,r'C:\vince\work\tools\dsc_sym.py',r'C:\vince\work\dsc',*miss],capture_output=True,text=True).stdout
    for l in o.splitlines():
        p=l.split(); N[p[0][2:]]=p[3] if p[3]!='None' else ''
for l in out.splitlines():
    m=re.search(r'\bbl?\s+#0x([0-9a-f]+)',l); print(l.rstrip()+('   '+N.get(m.group(1),'') if m else ''))
