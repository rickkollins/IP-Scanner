# PyInstaller spec for a self-contained "Image Cropper.app" (Python, Tk,
# Pillow and pillow-heif bundled). Built by image_cropper/make_dmg.sh:
#   pyinstaller image_cropper/packaging/image_cropper.spec
#
# Pillow publishes separate Apple-silicon and Intel wheels, not universal2
# ones, so the app is built for the Mac it is built on (TARGET_ARCH can name
# arm64 or x86_64 to check that).
import os
import re
import sys

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
VERSION = re.search(r'__version__ = "([^"]+)"',
                    open(os.path.join(ROOT, "cropper.py")).read()).group(1)

datas, binaries, hidden = [], [], ["cropper", "PIL._tkinter_finder"]
for pkg in ("pillow_heif",):  # HEIC support: bring its native libraries
    try:
        d, b, h = collect_all(pkg)
    except Exception:
        continue
    datas += d
    binaries += b
    hidden += h

a = Analysis(
    [os.path.join(ROOT, "image_cropper_gui.py")],
    pathex=[ROOT],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["pydoc", "test", "numpy"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Image Cropper",
    console=False,
    icon=os.path.join(SPECPATH, "icon.ico") if sys.platform == "win32" else None,
    target_arch=os.environ.get("TARGET_ARCH") or None,
    codesign_identity=os.environ.get("CODESIGN_IDENTITY") or None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Image Cropper")
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Image Cropper.app",
        icon=os.path.join(SPECPATH, "icon.icns"),
        bundle_identifier="com.rickkollins.imagecropper",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "Image Cropper",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.photography",
            # Lets images be opened with "Open With > Image Cropper" or by
            # dropping them on the Dock icon. Alternate: never the default app.
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "Image",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": ["public.image"],
            }],
        },
    )
