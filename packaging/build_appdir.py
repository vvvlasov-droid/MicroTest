#!/usr/bin/env python3
"""Bundle the current Ubuntu x86_64 runtime. Build on oldest target Ubuntu for releases."""
import os, re, shutil, subprocess, sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=Path(sys.argv[1]).resolve(); out.mkdir(parents=True,exist_ok=True)
def cp(src,dst):
 src=Path(src); dst=Path(dst); dst.parent.mkdir(parents=True,exist_ok=True)
 if src.is_dir():shutil.copytree(src,dst,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','test','tests','*.pyi','*.pyc'))
 else:shutil.copy2(src,dst)
cp(sys.executable,out/'usr/bin/python3')
version=f'python{sys.version_info.major}.{sys.version_info.minor}'
cp(Path(sys.base_prefix)/'lib'/version,out/'usr/lib'/version)
site=out/'usr/lib'/version/'site-packages'; site.mkdir(parents=True,exist_ok=True)
import PyQt6, cryptography
qt=Path(PyQt6.__path__[0]); (site/'PyQt6').mkdir(exist_ok=True)
for file in qt.iterdir():
 if file.name=='__init__.py' or re.match(r'(QtCore|QtGui|QtWidgets|sip)\..*\.so$',file.name):cp(file,site/'PyQt6'/file.name)
cp(Path(cryptography.__file__).parent,site/'cryptography')
import _cffi_backend
cp(_cffi_backend.__file__,site/Path(_cffi_backend.__file__).name)
import _sqlite3, _ssl
plugins=Path('/usr/lib/x86_64-linux-gnu/qt6/plugins')
for folder in ['platforms','imageformats','wayland-decoration-client','wayland-graphics-integration-client','wayland-shell-integration','xcbglintegrations']:
 cp(plugins/folder,out/'usr/plugins'/folder)
cp('/usr/share/qt6/translations/qtbase_ru.qm',out/'usr/translations/qtbase_ru.qm')
(out/'usr/bin/qt.conf').write_text('[Paths]\nPrefix=..\nPlugins=plugins\nTranslations=translations\n')
cp(root/'LICENSE',out/'usr/licenses/MicroTest-LICENSE'); cp(root/'README.md',out/'usr/app/README.md')
cp(root/'microtest',out/'usr/app/microtest'); cp(root/'main.py',out/'usr/app/main.py'); cp(root/'assets',out/'usr/app/assets')
# Resolve all native dependencies (including the matching loader and libc).
lib=out/'usr/lib/runtime'; lib.mkdir(parents=True,exist_ok=True)
queue=[out/'usr/bin/python3']+[p for p in out.rglob('*.so')]+[p for p in out.rglob('*.so.*')]; seen=set(); sources=[]
while queue:
 file=queue.pop()
 text=subprocess.run(['ldd',str(file)],capture_output=True,text=True).stdout
 for path in re.findall(r'(?:=>\s*)?(/[^\s()]+)',text):
  path=Path(path)
  if not path.exists() or path.name in seen:continue
  seen.add(path.name); cp(path,lib/path.name); queue.append(path); sources.append(path)
# Fontconfig uses bundled fonts, with a writable cache in the user's normal cache directory.
cp('/usr/share/fonts/truetype/dejavu',out/'usr/fonts')
(out/'usr/fonts/fonts.conf').write_text('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig><dir prefix="relative">.</dir><cachedir prefix="xdg">fontconfig</cachedir><config><rescan><int>30</int></rescan></config></fontconfig>')
# Include distribution copyright/license notices for dependencies.
licenses=out/'usr/licenses'; licenses.mkdir(exist_ok=True)
packages={version,'python3-pyqt6','python3-pyqt6.sip','python3-cryptography','python3-cffi-backend','fonts-dejavu-core'}
for path in sources:
 result=subprocess.run(['dpkg-query','-S',str(path)],capture_output=True,text=True).stdout
 for line in result.splitlines():
  if ': ' in line:packages.add(line.split(': ')[0].split(':')[0])
for package in packages:
 src=Path('/usr/share/doc')/package/'copyright'
 if src.exists():cp(src,licenses/(package+'.copyright'))
cp('/usr/share/common-licenses',out/'usr/licenses/common-licenses')
(out/'AppRun').write_text('''#!/bin/sh
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export PYTHONHOME="$HERE/usr"
export PYTHONPATH="$HERE/usr/app:$HERE/usr/lib/'''+version+'''/site-packages"
export PYTHONDONTWRITEBYTECODE=1
export QT_PLUGIN_PATH="$HERE/usr/plugins"
export FONTCONFIG_FILE="$HERE/usr/fonts/fonts.conf"
export QT_ENABLE_HIGHDPI_SCALING=1
unset QT_QPA_PLATFORM_PLUGIN_PATH
if [ "$1" = "--self-test" ]; then
 shift
 export QT_QPA_PLATFORM=offscreen
 exec "$HERE/usr/lib/runtime/ld-linux-x86-64.so.2" --library-path "$HERE/usr/lib/runtime" "$HERE/usr/bin/python3" -c 'from PyQt6.QtWidgets import QApplication; from microtest.core import Store; from cryptography.hazmat.primitives.ciphers.aead import AESGCM; import tempfile; a=QApplication([]); s=Store(tempfile.mkdtemp()); print("MicroTest runtime OK")'
fi
exec "$HERE/usr/lib/runtime/ld-linux-x86-64.so.2" --library-path "$HERE/usr/lib/runtime" "$HERE/usr/bin/python3" "$HERE/usr/app/main.py" "$@"
''')
(out/'AppRun').chmod(0o755)
cp(root/'assets/icon.png', out/'microtest.png')
cp(root/'assets/icon.png', out/'usr/share/icons/hicolor/512x512/apps/microtest.png')
dir_icon = out/'.DirIcon'
dir_icon.unlink(missing_ok=True)
dir_icon.symlink_to('microtest.png')
(out/'microtest.desktop').write_text('[Desktop Entry]\nType=Application\nName=МикроТест\nComment=Система тестирования студентов\nExec=AppRun\nIcon=microtest\nCategories=Education;\nTerminal=false\n')
print('AppDir ready:',out)
