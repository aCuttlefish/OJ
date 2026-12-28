from pathlib import Path
import sys, subprocess as sub, hashlib
from concurrent.futures import ThreadPoolExecutor
items = {}
for rec in Path("Packages").read_text().split('\n\n'):
 row={a.partition(': ')[0]:a.partition(': ')[2] for a in rec.splitlines() if a and a[0]!=' '}
 if row.get('Package') in sys.argv[1:]:items[row['Package']]=row
def runit(name):
 row=items[name]
 print(name, row['Size'], flush=True)
 src=Path("downloads")/(name+'.deb')
 if not src.exists() or hashlib.sha256(src.read_bytes()).hexdigest()!=row['SHA256']:
  sub.run(['curl','-fsSL','--retry','1','--max-time','90','-o',str(src),'https://deb.debian.org/debian/'+row['Filename']],check=True)
 assert hashlib.sha256(src.read_bytes()).hexdigest()==row['SHA256'], name
 sub.run(['dpkg-deb','-x',str(src),'usrroot'],check=True)
 print(name,'OK', flush=True)
with ThreadPoolExecutor(max_workers=5) as pool:
 list(pool.map(runit,sys.argv[1:]))

