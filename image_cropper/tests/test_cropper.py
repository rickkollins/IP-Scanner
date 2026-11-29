import os
import sys
import tempfile
import unittest

from PIL import Image, ImageSequence

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cropper  # noqa: E402


def quadrants(size=(80, 60), alpha=False):
    """Red/green/blue/white quadrants, so a crop's position is checkable."""
    w, h = size
    im = Image.new("RGBA" if alpha else "RGB", size)
    colours = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]
    for i, c in enumerate(colours):
        x, y = (i % 2) * w // 2, (i // 2) * h // 2
        im.paste(c + ((255,) if alpha else ()), (x, y, x + w // 2, y + h // 2))
    return im


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, name):
        return os.path.join(self.dir, name)


class EveryFormat(Base):
    def test_round_trip_every_writable_format(self):
        src = self.path("src.png")
        quadrants().save(src)
        box = (40, 0, 80, 30)  # the green quadrant
        for fmt in cropper.writable_formats():
            ext = fmt.exts[0]
            with self.subTest(fmt=fmt.name):
                # Re-crop from a file of this very format, too
                native = self.path("native" + ext)
                cropper.crop_file(src, (0, 0, 80, 60), native)
                out = self.path("out" + ext)
                cropper.crop_file(native, box, out)
                got = cropper.load(out).image
                if fmt.pil in ("ICO", "ICNS"):
                    self.assertEqual(got.size[0], got.size[1])  # icons are square
                    continue
                self.assertEqual(got.size, (40, 30))
                r, g, b = got.convert("RGB").getpixel((20, 15))
                self.assertTrue(g > 200 and r < 60 and b < 60, (fmt.name, r, g, b))


class Behaviour(Base):
    def test_exif_orientation_is_applied_and_reset(self):
        src = self.path("phone.jpg")
        im = quadrants((80, 60))
        exif = Image.Exif()
        exif[0x0112] = 6  # stored sideways; viewers rotate 90° clockwise
        im.save(src, exif=exif.tobytes(), quality=95)
        loaded = cropper.load(src)
        self.assertEqual(loaded.size, (60, 80))  # shown upright
        out = self.path("out.jpg")
        cropper.crop_file(src, (0, 0, 30, 40), out)  # upright top-left quarter
        with Image.open(out) as res:
            self.assertEqual(res.size, (30, 40))
            self.assertEqual(res.getexif().get(0x0112, 1), 1)
            # after rotating 90° cw, the stored bottom-left (blue) is top-left
            r, g, b = res.convert("RGB").getpixel((15, 20))
            self.assertTrue(b > 200 and r < 60, (r, g, b))

    def test_animated_gif_keeps_all_frames_and_timing(self):
        src = self.path("anim.gif")
        frames = [Image.new("RGB", (50, 50), c) for c in ("red", "lime", "blue")]
        frames[0].save(src, save_all=True, append_images=frames[1:],
                       duration=[100, 200, 300], loop=0)
        out = self.path("out.gif")
        cropper.crop_file(src, (10, 10, 30, 40), out)
        with Image.open(out) as res:
            self.assertEqual(res.n_frames, 3)
            self.assertEqual(res.size, (20, 30))
            got = [f.info["duration"] for f in ImageSequence.Iterator(res)]
            self.assertEqual(got, [100, 200, 300])

    def test_animated_webp_to_png_is_animated_png(self):
        src = self.path("anim.webp")
        frames = [Image.new("RGBA", (40, 40), c) for c in ("red", "blue")]
        frames[0].save(src, save_all=True, append_images=frames[1:], duration=150)
        out = self.path("out.png")
        cropper.crop_file(src, (0, 0, 20, 20), out)
        with Image.open(out) as res:
            self.assertEqual(res.n_frames, 2)
            self.assertEqual(res.size, (20, 20))

    def test_multipage_tiff(self):
        src = self.path("pages.tif")
        pages = [quadrants(), quadrants().transpose(Image.Transpose.ROTATE_180)]
        pages[0].save(src, save_all=True, append_images=pages[1:])
        out = self.path("out.tif")
        cropper.crop_file(src, (0, 0, 40, 30), out)
        with Image.open(out) as res:
            self.assertEqual(res.n_frames, 2)
            self.assertEqual(res.getpixel((5, 5)), (255, 0, 0))
            res.seek(1)
            self.assertEqual(res.getpixel((5, 5)), (255, 255, 255))

    def test_transparency_flattened_onto_white_for_jpeg(self):
        src = self.path("clear.png")
        Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(src)
        out = self.path("out.jpg")
        cropper.crop_file(src, (0, 0, 10, 10), out)
        with Image.open(out) as res:
            self.assertEqual(res.mode, "RGB")
            self.assertTrue(all(v > 245 for v in res.getpixel((5, 5))))

    def test_transparency_kept_for_png_and_webp(self):
        src = self.path("clear.png")
        quadrants(alpha=True).save(src)
        im = Image.open(src).convert("RGBA")
        im.putpixel((1, 1), (0, 0, 0, 0))
        im.save(src)
        for ext in (".png", ".webp"):
            out = self.path("out" + ext)
            cropper.crop_file(src, (0, 0, 10, 10), out)
            with Image.open(out) as res:
                self.assertEqual(res.convert("RGBA").getpixel((1, 1))[3], 0, ext)

    def test_icc_profile_kept(self):
        from PIL import ImageCms
        icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        src = self.path("icc.jpg")
        quadrants().save(src, icc_profile=icc)
        out = self.path("out.jpg")
        cropper.crop_file(src, (0, 0, 10, 10), out)
        with Image.open(out) as res:
            self.assertEqual(res.info.get("icc_profile"), icc)

    def test_box_is_clamped_and_empty_box_rejected(self):
        self.assertEqual(cropper.clamp_box((-5, -5, 500, 20.4), (100, 50)), (0, 0, 100, 20))
        self.assertEqual(cropper.clamp_box((30, 30, 10, 10), (100, 50)), (10, 10, 30, 30))
        with self.assertRaises(ValueError):
            cropper.clamp_box((10, 10, 10, 40), (100, 50))

    def test_unknown_or_read_only_extension_rejected(self):
        src = self.path("a.png")
        quadrants().save(src)
        for bad in ("out.xyz", "out.psd", "out"):
            with self.assertRaises(ValueError):
                cropper.crop_file(src, (0, 0, 5, 5), self.path(bad))
        self.assertFalse(any(n.endswith(".partial") for n in os.listdir(self.dir)))

    def test_default_output_path_never_overwrites(self):
        src = self.path("pic.jpg")
        quadrants().save(src)
        first = cropper.default_output_path(src)
        self.assertTrue(first.endswith("pic-cropped.jpg"))
        open(first, "w").close()
        self.assertTrue(cropper.default_output_path(src).endswith("pic-cropped-2.jpg"))
        # read-only formats default to PNG
        self.assertTrue(cropper.default_output_path(self.path("x.psd")).endswith(".png"))

    def test_command_line(self):
        src = self.path("cli.png")
        quadrants((100, 100)).save(src)
        out = self.path("cli.webp")
        rc = cropper.main([src, "--box", "50%,0,50%,50%", "-o", out])
        self.assertEqual(rc, 0)
        self.assertEqual(Image.open(out).size, (50, 50))
        self.assertEqual(cropper.main([self.path("missing.png"), "--box", "0,0,1,1"]), 1)


if __name__ == "__main__":
    unittest.main()
