#!/bin/bash
# Builds a self-contained "Image Cropper.app" (Python, Tk and Pillow bundled
# inside) and packs it into an installable disk image:
#   dist/Image-Cropper-<version>-<AppleSilicon|Intel>.dmg
#
# Run on a Mac:  ./make_dmg.sh
# Needs Python 3 with Tk 8.6 (the python.org installer works). The app is
# built for the kind of Mac you run this on: Pillow has no universal2 builds.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
BUILD="$SRC/build"
DIST="$SRC/dist"
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/cropper.py")

if [ "$(uname)" != "Darwin" ]; then
  echo "make_dmg.sh must run on macOS (it uses hdiutil)." >&2
  exit 1
fi
case "$(uname -m)" in
  arm64) ARCH_LABEL=AppleSilicon ;;
  *)     ARCH_LABEL=Intel ;;
esac

# Pick a Python with Tk 8.6+ (Apple's /usr/bin/python3 has the old Tk 8.5).
PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
  for PY in /Library/Frameworks/Python.framework/Versions/3.*/bin/python3 \
            /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    [ -x "$PY" ] || continue
    TK=$("$PY" -c "import tkinter; print(tkinter.TkVersion)" 2>/dev/null) || continue
    if [ "$TK" = "8.6" ] || [ "${TK%%.*}" -ge 9 ]; then PYTHON="$PY"; break; fi
  done
fi
if [ -z "$PYTHON" ]; then
  echo "No Python with Tk 8.6 found. Install Python from https://www.python.org/downloads/" >&2
  exit 1
fi
echo "Using $PYTHON"

# PyInstaller and Pillow go in a private virtual environment, not your
# system Python.
mkdir -p "$BUILD"
if [ ! -x "$BUILD/venv/bin/pyinstaller" ]; then
  "$PYTHON" -m venv "$BUILD/venv"
  "$BUILD/venv/bin/pip" install --quiet --upgrade pip
fi
"$BUILD/venv/bin/pip" install --quiet --upgrade pyinstaller -r "$SRC/requirements.txt"

rm -rf "$BUILD/pyinstaller" "$DIST/Image Cropper.app" "$DIST/Image Cropper"
"$BUILD/venv/bin/pyinstaller" --noconfirm --log-level WARN \
  --workpath "$BUILD/pyinstaller" --distpath "$DIST" \
  "$SRC/packaging/image_cropper.spec"

APP="$DIST/Image Cropper.app"
# Ad-hoc signature so the app runs on Apple silicon. It is not notarized,
# so a downloaded copy needs "Open Anyway" once (see README).
codesign --force --deep --sign "${CODESIGN_IDENTITY:--}" "$APP"

# Check the bundled Pillow can crop every format before packing it.
REPORT="$BUILD/self-test.txt"
if ! "$APP/Contents/MacOS/Image Cropper" --self-test "$REPORT"; then
  cat "$REPORT" >&2
  echo "The built app failed its self-test." >&2
  exit 1
fi
tail -1 "$REPORT"

# Disk image: the app plus an Applications shortcut to drag it onto.
STAGE="$BUILD/dmg"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"

DMG="$DIST/Image-Cropper-$VERSION-$ARCH_LABEL.dmg"
rm -f "$DMG"
hdiutil create -volname "Image Cropper" -srcfolder "$STAGE" -fs HFS+ \
  -format UDZO -imagekey zlib-level=9 -ov "$DMG" >/dev/null
rm -rf "$STAGE" "$DIST/Image Cropper"

echo
echo "Built: $DMG"
if [ -z "${CI:-}" ]; then
  open -R "$DMG"   # show it in Finder
fi
