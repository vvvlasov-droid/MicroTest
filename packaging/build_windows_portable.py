#!/usr/bin/env python3
"""Assemble a Windows x64 portable folder from upstream binary distributions.
Usage: python3 packaging/build_windows_portable.py BUILD_DIR [--download-only]
Compile packaging/windows/launcher.c + launcher.rc to BUILD_DIR/MicroTest.exe,
then rerun without --download-only. No Python package installation on the host.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BUILD=Path(sys.argv[1]).resolve()
CACHE=BUILD/'downloads'; CACHE.mkdir(parents=True,exist_ok=True)
STAGE=BUILD/'stage'/'MicroTest'
PYTHON='3.14.10'
PACKAGES=[
 ('PyQt6','6.10.2','cp39-abi3-win_amd64'),
 ('PyQt6-Qt6','6.10.2','py3-none-win_amd64'),
 ('PyQt6-sip','13.13.0','cp314-cp314-win_amd64'),
 ('cryptography','46.0.5','cp311-abi3-win_amd64'),
 ('cffi','2.1.1','cp314-cp314-win_amd64'),
 ('pycparser','3.12','py3-none-any'),
]
manifest=[]
def get(url,dest):
 if not dest.exists():
  subprocess.run(['curl','-fL','--retry','2','--connect-timeout','20','--max-time','600',url,'-o',str(dest)+'.part'],check=True)
  Path(str(dest)+'.part').replace(dest)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
pyfile=CACHE/f'python-{PYTHON}-embed-amd64.zip'; pyurl=f'https://www.python.org/ftp/python/{PYTHON}/{pyfile.name}'
get(pyurl,pyfile);manifest.append({'component':'CPython','version':PYTHON,'file':pyfile.name,'url':pyurl,'sha256':sha(pyfile)})
archives=[(pyfile,'runtime')]
for name,version,tag in PACKAGES:
 meta=CACHE/f'{name}-{version}.json'
 get(f'https://pypi.org/pypi/{name}/{version}/json',meta)
 data=json.loads(meta.read_text()); options=[f for f in data['urls'] if f['filename'].endswith(tag+'.whl')]
 if len(options)!=1:raise RuntimeError(f'Expected one matching wheel for {name}, got {len(options)}')
 file=options[0]; path=CACHE/file['filename'];get(file['url'],path)
 if sha(path)!=file['digests']['sha256']:raise RuntimeError(f'SHA256 mismatch: {path.name}')
 manifest.append({'component':name,'version':version,'file':path.name,'url':file['url'],'sha256':sha(path)})
 archives.append((path,'vendor'));print('Verified:',path.name,flush=True)
(BUILD/'upstream-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
if '--download-only' in sys.argv:raise SystemExit(0)
if not (BUILD/'MicroTest.exe').exists():raise RuntimeError('Compile the Windows launcher to '+str(BUILD/'MicroTest.exe'))
if STAGE.exists():shutil.rmtree(STAGE)
STAGE.mkdir(parents=True)
for archive,folder in archives:
 with zipfile.ZipFile(archive) as z:z.extractall(STAGE/folder)
(STAGE/'runtime'/'python314._pth').write_text('python314.zip\n.\n../vendor\n../app\nimport site\n')
shutil.copytree(ROOT/'microtest',STAGE/'app'/'microtest',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
shutil.copytree(ROOT/'assets',STAGE/'app'/'assets')
shutil.copy2(ROOT/'packaging/windows/portable_main.py',STAGE/'app'/'portable_main.py')
shutil.copy2(BUILD/'MicroTest.exe',STAGE/'MicroTest.exe')
for name in ['LICENSE','README.md','Пример.gift','Пример-метки.png']:
 shutil.copy2(ROOT/name,STAGE/name)
shutil.copy2(ROOT/'packaging/windows/НАЧНИТЕ ЗДЕСЬ.txt',STAGE/'НАЧНИТЕ ЗДЕСЬ.txt')
shutil.copy2(BUILD/'upstream-manifest.json',STAGE/'UPSTREAM-MANIFEST.json')
(STAGE/'data').mkdir()
print('Windows portable folder:',STAGE)
