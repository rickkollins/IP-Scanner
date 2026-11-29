#!/usr/bin/env python3
"""Image Cropper core: open, crop and save images in all major formats.

Used by image_cropper_gui.py, and usable on its own from the command line:

    python cropper.py photo.heic --box 100,50,800,600 -o photo-cropped.jpg
    python cropper.py --formats

Handles the things that make "just crop it" go wrong:
  * EXIF orientation: phone photos are rotated upright first, so the box you
    draw is the box you get, and the saved file is marked as upright.
  * Animation: every frame of an animated GIF, WebP or PNG is cropped, keeping
    frame timings and looping.
  * Multi-page TIFFs: every page is cropped.
  * Metadata: EXIF and ICC colour profiles are kept where the format allows.
  * Converting: saving to a different format (e.g. PNG with transparency to
    JPEG) converts the colour mode, flattening transparency onto white.
"""

from __future__ import annotations

__version__ = "1.0.0"

import argparse
import os
import sys
from dataclasses import dataclass, field

from PIL import Image, ImageOps, ImageSequence, features

# HEIC/HEIF (iPhone photos) need the optional pillow-heif plugin.
try:
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except ImportError:
    HEIF_AVAILABLE = False

Image.MAX_IMAGE_PIXELS = 400_000_000  # allow big panoramas, still stop bombs


@dataclass(frozen=True)
class Format:
    name: str            # shown to people
    pil: str             # Pillow format id
    exts: tuple          # first one is the default when saving
    writable: bool = True
    alpha: bool = True   # can store transparency
    multi: bool = False  # can store several frames/pages
    exif: bool = False   # can store EXIF
    modes: tuple = ("RGB", "RGBA", "L", "LA", "P")  # modes the writer takes


FORMATS = [
    Format("JPEG", "JPEG", (".jpg", ".jpeg", ".jpe", ".jfif"), alpha=False,
           exif=True, modes=("RGB", "L", "CMYK")),
    Format("PNG", "PNG", (".png", ".apng"), multi=True, exif=True,
           modes=("RGB", "RGBA", "L", "LA", "P", "1", "I;16")),
    Format("GIF", "GIF", (".gif",), multi=True, modes=("P", "L", "RGB", "RGBA")),
    Format("WebP", "WEBP", (".webp",), multi=True, exif=True,
           modes=("RGB", "RGBA")),
    Format("TIFF", "TIFF", (".tif", ".tiff"), multi=True, exif=True,
           modes=("RGB", "RGBA", "L", "LA", "P", "1", "CMYK", "I;16")),
    Format("BMP", "BMP", (".bmp", ".dib"), modes=("RGB", "RGBA", "L", "P", "1")),
    Format("AVIF", "AVIF", (".avif",), multi=True, exif=True,
           modes=("RGB", "RGBA")),
    Format("HEIC / HEIF", "HEIF", (".heic", ".heif", ".hif"), exif=True,
           modes=("RGB", "RGBA")),
    Format("ICO (icon)", "ICO", (".ico",), modes=("RGBA",)),
    Format("JPEG 2000", "JPEG2000", (".jp2", ".j2k", ".jpf", ".jpx"),
           modes=("RGB", "RGBA", "L", "LA")),
    Format("TGA", "TGA", (".tga", ".icb", ".vda", ".vst"),
           modes=("RGB", "RGBA", "L", "LA", "P")),
    Format("QOI", "QOI", (".qoi",), modes=("RGB", "RGBA")),
    Format("PPM / PGM / PBM", "PPM", (".ppm", ".pgm", ".pbm", ".pnm"),
           alpha=False, modes=("RGB", "L", "1")),
    Format("PCX", "PCX", (".pcx",), alpha=False, modes=("RGB", "L", "P", "1")),
    Format("DDS", "DDS", (".dds",), modes=("RGB", "RGBA", "L", "LA")),
    Format("ICNS (macOS icon)", "ICNS", (".icns",), modes=("RGBA",)),
    Format("Photoshop (read only)", "PSD", (".psd",), writable=False),
    Format("Windows metafile (read only)", "WMF", (".wmf", ".emf"), writable=False),
    Format("XBM / XPM (read only)", "XPM", (".xbm", ".xpm"), writable=False),
]

_FEATURE_FOR = {"WEBP": "webp", "AVIF": "avif", "JPEG2000": "jpg_2000"}


def _has_feature(name: str) -> bool:
    """True if Pillow was built with this codec (unknown names count as no)."""
    if name in features.modules:
        return bool(features.check_module(name))
    if name in features.codecs:
        return bool(features.check_codec(name))
    return False


def _supported(fmt: Format) -> bool:
    if fmt.pil == "HEIF":
        return HEIF_AVAILABLE
    feat = _FEATURE_FOR.get(fmt.pil)
    if feat and not _has_feature(feat):
        return False
    if fmt.pil == "WMF":
        return sys.platform == "win32"  # Pillow only renders WMF on Windows
    Image.init()
    return fmt.pil in Image.OPEN or fmt.pil == "XPM"


def available_formats() -> list[Format]:
    """Formats this machine's Pillow can open."""
    return [f for f in FORMATS if _supported(f)]


def writable_formats() -> list[Format]:
    Image.init()
    return [f for f in available_formats()
            if f.writable and (f.pil in Image.SAVE or f.pil == "HEIF")]


def format_for_path(path: str) -> Format | None:
    ext = os.path.splitext(path)[1].lower()
    for f in FORMATS:
        if ext in f.exts:
            return f
    return None


def format_by_pil(pil_name: str | None) -> Format | None:
    for f in FORMATS:
        if f.pil == pil_name:
            return f
    return None


def open_extensions() -> list[str]:
    return [e for f in available_formats() for e in f.exts]


# --------------------------------------------------------------------------
# Loading

@dataclass
class LoadedImage:
    path: str
    image: Image.Image          # first frame, upright (EXIF orientation applied)
    format: Format | None
    n_frames: int = 1
    animated: bool = False
    info: dict = field(default_factory=dict)

    @property
    def size(self) -> tuple[int, int]:
        return self.image.size

    def describe(self) -> str:
        w, h = self.size
        kind = self.format.name if self.format else "image"
        extra = ""
        if self.n_frames > 1:
            extra = f", {self.n_frames} {'frames' if self.animated else 'pages'}"
        return f"{kind}, {w} × {h} px{extra}"


def _upright(frame: Image.Image) -> Image.Image:
    return ImageOps.exif_transpose(frame) or frame


def load(path: str) -> LoadedImage:
    """Open an image for display. Raises OSError/ValueError if unreadable."""
    with Image.open(path) as im:
        fmt = format_by_pil(im.format) or format_for_path(path)
        n = getattr(im, "n_frames", 1)
        animated = bool(getattr(im, "is_animated", False))
        im.seek(0)
        first = _upright(im)
        first.load()
        if first is im:
            first = im.copy()
        info = dict(im.info)
    return LoadedImage(path, first, fmt, n, animated and n > 1, info)


# --------------------------------------------------------------------------
# Cropping and saving

def clamp_box(box, size) -> tuple[int, int, int, int]:
    """box is (left, top, right, bottom); return it rounded and inside size."""
    w, h = size
    l, t, r, b = (int(round(v)) for v in box)
    l, r = sorted((max(0, min(w, l)), max(0, min(w, r))))
    t, b = sorted((max(0, min(h, t)), max(0, min(h, b))))
    if r - l < 1 or b - t < 1:
        raise ValueError("The crop area is empty.")
    return l, t, r, b


def _flatten(img: Image.Image, background=(255, 255, 255)) -> Image.Image:
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, background)
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img


def convert_for(img: Image.Image, fmt: Format) -> Image.Image:
    """Return img in a colour mode fmt can write."""
    if img.mode in fmt.modes:
        return img
    has_alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
    if not fmt.alpha or not has_alpha:
        img = _flatten(img)
        if img.mode in fmt.modes:
            return img
        gray = img.mode in ("L", "1", "I", "I;16", "F")
        target = "L" if gray and "L" in fmt.modes else "RGB"
        return img.convert(target if target in fmt.modes else fmt.modes[0])
    target = "RGBA" if "RGBA" in fmt.modes else ("LA" if "LA" in fmt.modes else fmt.modes[0])
    return img.convert(target)


# TIFF tags that describe the old pixel layout rather than the photo.
_LAYOUT_TAGS = (254, 255, 256, 257, 258, 259, 262, 266, 273, 277, 278, 279, 284,
                317, 320, 322, 323, 324, 325, 338, 339, 530, 532)


def _square(img: Image.Image) -> Image.Image:
    """Icons must be square: centre img on a transparent square."""
    side = max(img.size)
    if img.size == (side, side):
        return img
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    return canvas


def _frames(path: str, box) -> tuple[list[Image.Image], list[int], dict]:
    """Every frame/page of the file at path, upright and cropped."""
    frames, durations = [], []
    with Image.open(path) as im:
        info = dict(im.info)
        # Icons hold one picture at several sizes: Pillow opens the largest.
        seq = [im] if im.format in ("ICO", "ICNS") else ImageSequence.Iterator(im)
        exif = im.getexif()
        orientation = exif.get(0x0112, 1)
        for frame in seq:
            durations.append(frame.info.get("duration", info.get("duration", 100)))
            f = frame.copy()
            if orientation != 1 and f.getexif().get(0x0112, 1) == 1:
                # later frames don't always carry the EXIF of the first
                f.getexif()[0x0112] = orientation
            f = _upright(f)
            frames.append(f.crop(clamp_box(box, f.size)))
        icc = im.info.get("icc_profile")
        if icc:
            info["icc_profile"] = icc
        if exif:
            for tag in _LAYOUT_TAGS:  # a TIFF's own layout, wrong after cropping
                exif.pop(tag, None)
            exif[0x0112] = 1  # pixels are now upright
            info["exif_obj"] = exif
    return frames, durations, info


def crop_file(src: str, box, dest: str, quality: int = 92,
              all_frames: bool = True) -> str:
    """Crop src to box (left, top, right, bottom, in upright pixels) and save
    to dest; the output format comes from dest's extension. Returns dest."""
    fmt = format_for_path(dest)
    if fmt is None or not fmt.writable:
        raise ValueError(f"Can't save {os.path.splitext(dest)[1] or 'files without an extension'}"
                         " - pick a format such as .png or .jpg.")
    if fmt not in writable_formats():
        raise ValueError(f"{fmt.name} saving isn't available on this computer"
                         + (" (install pillow-heif)." if fmt.pil == "HEIF" else "."))

    frames, durations, info = _frames(src, box)
    if not (all_frames and fmt.multi):
        frames, durations = frames[:1], durations[:1]
    frames = [convert_for(f, fmt) for f in frames]
    if fmt.pil in ("ICO", "ICNS"):
        frames = [_square(f) for f in frames]
    ext = os.path.splitext(dest)[1].lower()
    if ext == ".pgm":
        frames = [f.convert("L") for f in frames]
    elif ext == ".pbm":
        frames = [f.convert("1") for f in frames]

    opts: dict = {}
    if info.get("icc_profile") and fmt.pil in ("JPEG", "PNG", "WEBP", "TIFF", "AVIF",
                                                "HEIF", "JPEG2000"):
        if frames[0].mode not in ("P", "1", "L", "LA") or fmt.pil != "PNG":
            opts["icc_profile"] = info["icc_profile"]
    if fmt.exif and info.get("exif_obj"):
        opts["exif"] = info["exif_obj"].tobytes()
    if fmt.pil in ("JPEG", "WEBP", "AVIF", "HEIF", "JPEG2000"):
        if fmt.pil == "JPEG2000":
            opts["quality_mode"] = "dB"
            opts["quality_layers"] = [30 + quality * 0.3]
        else:
            opts["quality"] = quality
    if fmt.pil == "JPEG":
        opts.update(optimize=True, subsampling=0 if quality >= 90 else 2)
        if info.get("progressive") or info.get("progression"):
            opts["progressive"] = True
    if fmt.pil == "PNG":
        opts["optimize"] = len(frames) == 1
    if fmt.pil == "TIFF":
        opts["compression"] = "tiff_lzw" if frames[0].mode not in ("1",) else "group4"
    if fmt.pil == "ICO":
        side = min(256, max(frames[0].size))
        opts["sizes"] = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256) if s <= side] \
            or [frames[0].size]
    if fmt.pil == "GIF" and "transparency" in info and frames[0].mode == "P":
        opts["transparency"] = info["transparency"]

    if len(frames) > 1:
        opts.update(save_all=True, append_images=frames[1:])
        if fmt.pil in ("GIF", "PNG", "WEBP", "AVIF"):
            opts["duration"] = durations
            opts["loop"] = info.get("loop", 0)
        if fmt.pil == "GIF":
            opts["disposal"] = 2  # frames are full pictures, not patches
        if fmt.pil == "PNG":
            opts["disposal"] = 1  # APNG: clear to transparent between frames
        if fmt.pil == "WEBP":
            opts["lossless"] = info.get("lossless", False)

    tmp = dest + ".partial"
    try:
        frames[0].save(tmp, format=fmt.pil, **opts)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


def default_output_path(src: str, ext: str | None = None) -> str:
    base, src_ext = os.path.splitext(src)
    fmt = format_for_path(src)
    if ext is None:
        ext = src_ext if fmt and fmt.writable and fmt in writable_formats() else ".png"
    candidate = f"{base}-cropped{ext}"
    n = 2
    while os.path.exists(candidate):
        candidate = f"{base}-cropped-{n}{ext}"
        n += 1
    return candidate


# --------------------------------------------------------------------------
# Command line

def _parse_box(text: str, size) -> tuple[int, int, int, int]:
    """'x,y,w,h' (pixels) or 'x%,y%,w%,h%'."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("--box needs four numbers: x,y,width,height")
    vals = []
    for i, p in enumerate(parts):
        dim = size[i % 2]
        vals.append(float(p[:-1]) * dim / 100 if p.endswith("%") else float(p))
    x, y, w, h = vals
    return clamp_box((x, y, x + w, y + h), size)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Crop images of any common format.")
    ap.add_argument("inputs", nargs="*", help="image file(s)")
    ap.add_argument("--box", help="x,y,width,height in pixels or percent, e.g. 10%%,10%%,80%%,80%%")
    ap.add_argument("-o", "--output", help="output file (one input) or folder (several)")
    ap.add_argument("--to", metavar="EXT", help="save as this format, e.g. png, jpg, webp")
    ap.add_argument("-q", "--quality", type=int, default=92, help="JPEG/WebP/AVIF quality 1-100")
    ap.add_argument("--formats", action="store_true", help="list supported formats and exit")
    args = ap.parse_args(argv)

    if args.formats:
        avail, write = available_formats(), writable_formats()
        for f in FORMATS:
            status = "read+write" if f in write else ("read only" if f in avail else "not available")
            print(f"{f.name:30} {' '.join(f.exts):28} {status}")
        if not HEIF_AVAILABLE:
            print("\nHEIC/HEIF: pip install pillow-heif")
        return 0
    if not args.inputs or not args.box:
        ap.error("give one or more images and --box (or use the GUI: image_cropper_gui.py)")

    ext = None
    if args.to:
        ext = "." + args.to.lower().lstrip(".")
    status = 0
    for src in args.inputs:
        try:
            size = load(src).size
            box = _parse_box(args.box, size)
            if args.output and len(args.inputs) == 1 and not os.path.isdir(args.output):
                dest = args.output
            else:
                dest = default_output_path(src, ext)
                if args.output:
                    os.makedirs(args.output, exist_ok=True)
                    dest = os.path.join(args.output, os.path.basename(dest))
            crop_file(src, box, dest, quality=args.quality)
            print(f"{src} -> {dest}")
        except (OSError, ValueError, argparse.ArgumentTypeError) as e:
            print(f"{src}: {e}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
