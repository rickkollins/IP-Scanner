# Image Cropper

A small desktop app (Python + Tkinter) for cropping images in all the major formats. It runs on macOS,
Windows and Linux, and has a command line for batch work.

## Supported formats

| Format | Open | Save |
|---|---|---|
| JPEG (`.jpg .jpeg .jfif`) | ✓ | ✓ |
| PNG / APNG (`.png .apng`) | ✓ | ✓, animated |
| GIF (`.gif`) | ✓ | ✓, animated |
| WebP (`.webp`) | ✓ | ✓, animated |
| TIFF (`.tif .tiff`) | ✓ | ✓, multi-page |
| AVIF (`.avif`) | ✓ | ✓ (needs Pillow 11.3 or newer) |
| HEIC / HEIF (`.heic .heif`, iPhone photos) | ✓ | ✓ (needs `pillow-heif`) |
| BMP (`.bmp .dib`) | ✓ | ✓ |
| ICO, ICNS icons | ✓ | ✓ (padded to a square) |
| JPEG 2000 (`.jp2 .j2k`) | ✓ | ✓ |
| TGA, QOI, PCX, DDS, PPM/PGM/PBM | ✓ | ✓ |
| Photoshop (`.psd`), XBM/XPM, WMF/EMF (Windows only) | ✓ | — (save as PNG etc.) |

To see what your own setup supports, run `python cropper.py --formats`.

It also takes care of the details that make cropping go wrong:

- **Phone photos come out the right way up.** The EXIF orientation is applied first, so the box
  you draw is the box you get.
- **Animations and multi-page TIFFs keep every frame or page**, with the original frame timings
  and looping.
- **Colour profiles (ICC) and EXIF data are kept** where the output format can hold them.
- **You can convert while you crop.** Pick a different type in the Save dialog. Transparency is
  flattened onto white when the new format can't store it, such as JPEG.
- **It never overwrites by accident.** The suggested file name is `name-cropped.ext`,
  then `name-cropped-2.ext`, and so on.

## Install on a Mac

1. Download a disk image from the repo's
   [Releases](https://github.com/rickkollins/IP-Scanner/releases) page. Look for the
   **Image Cropper** release, not IP Scanner. Pick the one for your Mac: Apple menu →
   **About This Mac** shows the chip.
   - **Image-Cropper-x.y.z-AppleSilicon.dmg** for an M1, M2, M3 or M4 Mac.
   - **Image-Cropper-x.y.z-Intel.dmg** for an Intel Mac.
2. Open the DMG and drag **Image Cropper** onto **Applications**.
3. Open it from Applications or Launchpad. The first time, macOS says it can't check the app,
   because the app isn't notarized. Click **Done**, then open **System Settings → Privacy &
   Security**, scroll down and click **Open Anyway**. You only need to do this once.

Everything the app needs, including Python and HEIC support, is inside it. To crop a picture
straight from Finder, right-click it and choose **Open With → Image Cropper**, or drop it on the
Dock icon. Image Cropper never makes itself the default app for any file type.

**Building the DMG yourself:** install Python from
[python.org](https://www.python.org/downloads/), then run `./make_dmg.sh` in this folder. It
builds the app for your kind of Mac, checks it with a self-test, and creates
`dist/Image-Cropper-<version>-AppleSilicon.dmg` (or `-Intel.dmg`). GitHub Actions builds both
DMGs on every push. Pushes to `main` publish a release whenever `__version__` in `cropper.py`
changes.

## Run from source

You need Python 3.9 or newer, with Tk. The python.org installers include Tk. On Linux, install
`python3-tk`.

```bash
cd image_cropper
```

```bash
python3 -m pip install -r requirements.txt
```

```bash
python3 image_cropper_gui.py
```

You can also pass an image to open: `python3 image_cropper_gui.py photo.heic`.

## Using the app

- **Open** an image with the Open button or Ctrl+O (⌘O on a Mac). If `tkinterdnd2` is
  installed, you can drag a file onto the window.
- **Drag** across the image to draw the crop box. To change it, drag inside the box to move it,
  or drag an edge or corner handle to resize it.
- **Aspect** locks the box to a ratio: Original, 1:1, 4:3, 3:2, 16:9, 21:9, 5:4, or the portrait
  ratios.
- **X / Y / W / H** show the box in image pixels. Type a value and press Enter to set it exactly.
- **Keys:**
  - Arrow keys move the box 1 px, and Shift+arrow moves it 10 px.
  - Alt+arrow resizes the box.
  - Esc or Ctrl+A selects the whole image.
  - Ctrl+S saves.
- **Quality** (1–100) applies to JPEG, WebP, AVIF, HEIC and JPEG 2000.
- **Save cropped…** lets you pick the folder, the name and the format.

## Command line

```bash
python3 cropper.py photo.jpg --box 100,50,800,600 -o photo-small.jpg
```

```bash
python3 cropper.py *.png --box 10%,10%,80%,80% --to webp -o cropped/
```

`--box` takes `x,y,width,height` in pixels, or in percent (`10%`). With several inputs, `-o` is a
folder.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The tests run each writable format through a crop and check the pixels. They also cover EXIF
rotation, animated GIF/WebP, multi-page TIFF, transparency, ICC profiles and the command line.
