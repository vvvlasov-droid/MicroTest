#!/bin/sh
set -eu
# Run from a machine with Python3, PyQt6, cryptography, ldd, dpkg-query, curl and squashfs-tools.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
BUILD="$ROOT/../../work/linux-build"
mkdir -p "$BUILD"
python3 "$ROOT/packaging/build_appdir.py" "$BUILD/MicroTest.AppDir"
if [ ! -f "$BUILD/appimagetool.AppImage" ]; then
 curl -fL https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage -o "$BUILD/appimagetool.AppImage"
fi
if [ ! -f "$BUILD/runtime-x86_64" ]; then
 curl -fL https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 -o "$BUILD/runtime-x86_64"
fi
chmod +x "$BUILD/appimagetool.AppImage"
(cd "$BUILD" && ./appimagetool.AppImage --appimage-extract)
ARCH=x86_64 "$BUILD/squashfs-root/AppRun" --runtime-file "$BUILD/runtime-x86_64" --no-appstream "$BUILD/MicroTest.AppDir" "$ROOT/../MicroTest-0.1.16-x86_64.AppImage"
