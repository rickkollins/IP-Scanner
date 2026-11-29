#!/usr/bin/env python3
"""Draws the Image Cropper app icon and writes icon.png, icon.icns and
icon.ico next to this file. Run again after changing the drawing:

    python make_icon.py
"""

import os

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def draw() -> Image.Image:
    # macOS icon grid: an 824 px rounded square centred on a 1024 canvas
    pad, radius = 100, 185
    body = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    top, bottom = (71, 160, 238), (26, 92, 178)
    for y in range(S):
        gd.line([(0, y), (S, y)], fill=lerp(top, bottom, y / S) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((pad, pad, S - pad, S - pad), radius, fill=255)
    body.paste(grad, mask=mask)

    # a little landscape "photo", the part being kept
    photo = (300, 300, 724, 724)
    pic = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pic)
    pd.rectangle(photo, fill=(214, 236, 255, 255))
    pd.ellipse((560, 350, 660, 450), fill=(255, 205, 64, 255))
    pd.polygon([(300, 724), (300, 600), (420, 470), (560, 640), (620, 580), (724, 680),
                (724, 724)], fill=(46, 160, 98, 255))
    body.alpha_composite(pic)

    # crop marks: two white L shapes that overlap at the photo's corners
    marks = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    md = ImageDraw.Draw(marks)
    w, white = 56, (255, 255, 255, 255)
    # top-left L: vertical bar runs down past the photo, horizontal bar to its right
    md.rectangle((244, 190, 244 + w, 724 + 0), fill=white)
    md.rectangle((244, 724 - 0, 834, 724 + w), fill=white)
    # bottom-right L
    md.rectangle((724, 300 - w, 724 + w, 834), fill=white)
    md.rectangle((190, 300 - w, 724 + w, 300), fill=white)
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow.paste((10, 40, 90, 110), mask=marks.getchannel("A"))
    shadow = shadow.filter(ImageFilter.GaussianBlur(10))
    body.alpha_composite(shadow, (0, 8))
    body.alpha_composite(marks)

    # keep everything inside the rounded square
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(body, mask=mask)
    return out


def main():
    icon = draw()
    icon.save(os.path.join(HERE, "icon.png"))
    icon.save(os.path.join(HERE, "icon.icns"))
    icon.save(os.path.join(HERE, "icon.ico"),
              sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    print("Wrote icon.png, icon.icns and icon.ico")


if __name__ == "__main__":
    main()
