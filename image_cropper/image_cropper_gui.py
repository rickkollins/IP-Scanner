#!/usr/bin/env python3
"""Image Cropper - a small desktop window (Tkinter) around cropper.py.

Open an image, drag a box over it, and save. The box can be moved, resized
from its edges and corners, locked to an aspect ratio, or typed in exactly.

    python image_cropper_gui.py [image]

Keys: Ctrl/Cmd+O open, Ctrl/Cmd+S save, Ctrl/Cmd+A or Esc select all,
arrow keys nudge the box (Shift = 10 px), Shift+arrows with Alt resize it.
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageEnhance, ImageTk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cropper  # noqa: E402

try:  # optional drag-and-drop support: pip install tkinterdnd2
    from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore
except ImportError:
    TkinterDnD = None

MOD = "Command" if sys.platform == "darwin" else "Control"
MOD_LABEL = "⌘" if sys.platform == "darwin" else "Ctrl+"

RATIOS = {  # label: width / height (None = free, 0 = the image's own)
    "Free": None,
    "Original": 0,
    "1:1 (square)": 1.0,
    "4:3": 4 / 3,
    "3:2": 3 / 2,
    "16:9": 16 / 9,
    "21:9": 21 / 9,
    "5:4": 5 / 4,
    "4:5 (portrait)": 4 / 5,
    "3:4 (portrait)": 3 / 4,
    "2:3 (portrait)": 2 / 3,
    "9:16 (portrait)": 9 / 16,
}

CANVAS_BG = "#26282c"
HANDLE = 9          # handle size on screen, px
GRAB = 10           # how close to an edge counts as grabbing it, px
MIN_SIZE = 1        # smallest crop, image px

CURSORS = {
    "nw": "top_left_corner", "ne": "top_right_corner",
    "sw": "bottom_left_corner", "se": "bottom_right_corner",
    "n": "sb_v_double_arrow", "s": "sb_v_double_arrow",
    "w": "sb_h_double_arrow", "e": "sb_h_double_arrow",
    "move": "fleur", "new": "crosshair",
}


def checkerboard(size, cell=8) -> Image.Image:
    w, h = size
    tile = Image.new("RGB", (cell * 2, cell * 2), (204, 204, 204))
    tile.paste((240, 240, 240), (0, 0, cell, cell))
    tile.paste((240, 240, 240), (cell, cell, cell * 2, cell * 2))
    board = Image.new("RGB", size)
    for y in range(0, h, cell * 2):
        for x in range(0, w, cell * 2):
            board.paste(tile, (x, y))
    return board


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.doc: cropper.LoadedImage | None = None
        self.sel = [0.0, 0.0, 0.0, 0.0]   # crop box, image pixels (l, t, r, b)
        self.scale = 1.0
        self.ox = self.oy = 0              # where the image sits on the canvas
        self.view: Image.Image | None = None      # scaled image on its backdrop
        self.view_dim: Image.Image | None = None
        self._photos: list = []            # keep PhotoImages alive
        self._drag = None                  # (mode, anchor/start data)
        self._syncing = False
        self._resize_job = None

        root.title("Image Cropper")
        root.geometry("1100x760")
        root.minsize(640, 420)
        self._build()
        self._bind_keys()
        self._show_empty()

    # ------------------------------------------------------------------ UI
    def _build(self):
        style = ttk.Style()
        if sys.platform.startswith("linux"):
            style.theme_use("clam")

        bar = ttk.Frame(self.root, padding=(10, 8))
        bar.pack(side="top", fill="x")
        ttk.Button(bar, text="Open…", command=self.open_dialog).pack(side="left")
        self.save_btn = ttk.Button(bar, text="Save cropped…", command=self.save_dialog,
                                   state="disabled")
        self.save_btn.pack(side="left", padx=(6, 6))
        ttk.Label(bar, text="Quality").pack(side="left", padx=(4, 3))
        self.quality = tk.IntVar(value=92)
        ttk.Spinbox(bar, from_=1, to=100, textvariable=self.quality, width=3).pack(
            side="left", padx=(0, 18))

        ttk.Label(bar, text="Aspect").pack(side="left")
        self.ratio = tk.StringVar(value="Free")
        cb = ttk.Combobox(bar, textvariable=self.ratio, values=list(RATIOS),
                          state="readonly", width=13)
        cb.pack(side="left", padx=(4, 18))
        cb.bind("<<ComboboxSelected>>", lambda e: self.apply_ratio())

        self.fields: dict[str, tk.StringVar] = {}
        for key, label in (("x", "X"), ("y", "Y"), ("w", "W"), ("h", "H")):
            ttk.Label(bar, text=label).pack(side="left", padx=(6 if key != "x" else 0, 3))
            var = tk.StringVar()
            sp = ttk.Spinbox(bar, textvariable=var, from_=0, to=10 ** 6, width=5,
                             command=lambda k=key: self.fields_changed(k))
            sp.pack(side="left")
            sp.bind("<Return>", lambda e, k=key: self.fields_changed(k))
            sp.bind("<FocusOut>", lambda e, k=key: self.fields_changed(k))
            self.fields[key] = var


        self.canvas = tk.Canvas(self.root, bg=CANVAS_BG, highlightthickness=0, cursor="arrow")
        self.canvas.pack(side="top", fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Double-Button-1>", lambda e: self.open_dialog() if not self.doc else None)

        status = ttk.Frame(self.root, padding=(10, 4))
        status.pack(side="bottom", fill="x")
        self.status_left = ttk.Label(status, text="")
        self.status_left.pack(side="left")
        ttk.Button(status, text="Select all", command=self.select_all).pack(side="right",
                                                                           padx=(12, 0))
        self.status_right = ttk.Label(status, text="")
        self.status_right.pack(side="right")

        if TkinterDnD is not None and hasattr(self.root, "drop_target_register"):
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_drop)

    def _bind_keys(self):
        r = self.root
        r.bind(f"<{MOD}-o>", lambda e: self.open_dialog())
        r.bind(f"<{MOD}-s>", lambda e: self.save_dialog())
        r.bind(f"<{MOD}-a>", lambda e: self.select_all())
        r.bind("<Escape>", lambda e: self.select_all())
        for key, (dx, dy) in {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}.items():
            r.bind(f"<{key}>", lambda e, d=(dx, dy): self.nudge(*d, 1))
            r.bind(f"<Shift-{key}>", lambda e, d=(dx, dy): self.nudge(*d, 10))
            r.bind(f"<Alt-{key}>", lambda e, d=(dx, dy): self.grow(*d, 1))
            r.bind(f"<Alt-Shift-{key}>", lambda e, d=(dx, dy): self.grow(*d, 10))

    def _show_empty(self):
        self.canvas.delete("all")
        w = max(self.canvas.winfo_width(), 400)
        h = max(self.canvas.winfo_height(), 300)
        exts = sorted({f.exts[0].lstrip(".").upper() for f in cropper.available_formats()})
        self.canvas.create_text(w / 2, h / 2 - 14, fill="#d6d9de", font=("TkDefaultFont", 16),
                                text=f"Open an image to crop  ({MOD_LABEL}O)")
        self.canvas.create_text(w / 2, h / 2 + 16, fill="#8a9099", width=w - 80,
                                justify="center", text="Supports " + ", ".join(exts))
        self.status_left.config(text="No image open")
        self.status_right.config(text="")

    # ------------------------------------------------------------ files
    def _open_types(self):
        exts = cropper.open_extensions()
        pat = " ".join("*" + e for e in exts)
        if sys.platform != "darwin":  # Windows/Linux dialogs match case
            pat += " " + " ".join("*" + e.upper() for e in exts)
        types = [("All images", pat)]
        for f in cropper.available_formats():
            types.append((f.name, " ".join("*" + e for e in f.exts)))
        types.append(("All files", "*"))
        return types

    def open_dialog(self):
        initial = os.path.dirname(self.doc.path) if self.doc else os.path.expanduser("~")
        path = filedialog.askopenfilename(parent=self.root, title="Open image",
                                          initialdir=initial, filetypes=self._open_types())
        if path:
            self.open(path)

    def _on_drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        if paths:
            self.open(paths[0])

    def open(self, path: str):
        try:
            doc = cropper.load(path)
        except Exception as e:  # Pillow raises many kinds for bad files
            hint = ""
            if os.path.splitext(path)[1].lower() in (".heic", ".heif") and not cropper.HEIF_AVAILABLE:
                hint = "\n\nHEIC support needs:  pip install pillow-heif"
            messagebox.showerror("Can't open image", f"{os.path.basename(path)}\n\n{e}{hint}",
                                 parent=self.root)
            return
        self.doc = doc
        w, h = doc.size
        self.sel = [0.0, 0.0, float(w), float(h)]
        self.root.title(f"{os.path.basename(path)} — Image Cropper")
        self.save_btn.config(state="normal")
        self._fit()
        if RATIOS.get(self.ratio.get()) is not None:
            self.apply_ratio()
        self.redraw()

    def _save_types(self, first: cropper.Format | None):
        fmts = cropper.writable_formats()
        if first in fmts:
            fmts.remove(first)
            fmts.insert(0, first)
        return [(f.name, " ".join("*" + e for e in f.exts)) for f in fmts]

    def save_dialog(self):
        if not self.doc:
            return
        default = cropper.default_output_path(self.doc.path)
        first = cropper.format_for_path(default)
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Save cropped image",
            initialdir=os.path.dirname(default), initialfile=os.path.basename(default),
            defaultextension=os.path.splitext(default)[1],
            filetypes=self._save_types(first))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += os.path.splitext(default)[1]
        try:
            quality = max(1, min(100, int(self.quality.get())))
        except (tk.TclError, ValueError):
            quality = 92
        self.root.config(cursor="watch")
        self.root.update_idletasks()
        try:
            cropper.crop_file(self.doc.path, self.box(), path, quality=quality)
        except Exception as e:
            messagebox.showerror("Can't save", str(e), parent=self.root)
            return
        finally:
            self.root.config(cursor="")
        fmt = cropper.format_for_path(path)
        note = ""
        if self.doc.n_frames > 1 and fmt and not fmt.multi:
            note = f"  (only the first of {self.doc.n_frames} frames — {fmt.name} holds one)"
        self.status_left.config(text=f"Saved {os.path.basename(path)}{note}")

    # ------------------------------------------------------ selection model
    def box(self) -> tuple[int, int, int, int]:
        return cropper.clamp_box(self.sel, self.doc.size)

    def ratio_value(self) -> float | None:
        r = RATIOS.get(self.ratio.get())
        if r == 0 and self.doc:
            w, h = self.doc.size
            return w / h
        return r

    def select_all(self):
        if not self.doc:
            return
        w, h = self.doc.size
        self.sel = [0.0, 0.0, float(w), float(h)]
        if self.ratio_value():
            self.apply_ratio()
        self.redraw()

    def apply_ratio(self):
        """Largest box of the chosen ratio, centred on the current box."""
        r = self.ratio_value()
        if not self.doc or not r:
            self.redraw()
            return
        iw, ih = self.doc.size
        w, h = (iw, iw / r) if iw / r <= ih else (ih * r, ih)
        cx = (self.sel[0] + self.sel[2]) / 2
        cy = (self.sel[1] + self.sel[3]) / 2
        l = min(max(cx - w / 2, 0), iw - w)
        t = min(max(cy - h / 2, 0), ih - h)
        self.sel = [l, t, l + w, t + h]
        self.redraw()

    def nudge(self, dx, dy, step):
        if not self.doc or self._typing():
            return
        iw, ih = self.doc.size
        l, t, r, b = self.sel
        dx = max(-l, min(iw - r, dx * step))
        dy = max(-t, min(ih - b, dy * step))
        self.sel = [l + dx, t + dy, r + dx, b + dy]
        self.redraw()

    def grow(self, dx, dy, step):
        if not self.doc or self._typing():
            return
        iw, ih = self.doc.size
        l, t, r, b = self.sel
        r = max(l + MIN_SIZE, min(iw, r + dx * step))
        b = max(t + MIN_SIZE, min(ih, b + dy * step))
        ratio = self.ratio_value()
        if ratio:
            if dx:
                b = min(ih, t + (r - l) / ratio)
                r = l + (b - t) * ratio
            else:
                r = min(iw, l + (b - t) * ratio)
                b = t + (r - l) / ratio
        self.sel = [l, t, r, b]
        self.redraw()

    def _typing(self) -> bool:
        return isinstance(self.root.focus_get(), (ttk.Spinbox, ttk.Entry, tk.Entry))

    def fields_changed(self, key):
        if not self.doc or self._syncing:
            return
        try:
            x, y, w, h = (float(self.fields[k].get() or 0) for k in "xywh")
        except ValueError:
            self._sync_fields()
            return
        iw, ih = self.doc.size
        r = self.ratio_value()
        if r:
            if key == "h":
                w = h * r
            else:
                h = w / r
        w = max(MIN_SIZE, min(w, iw))
        h = max(MIN_SIZE, min(h, ih))
        if r:  # shrink both to fit while keeping the ratio
            k = min(1.0, iw / w, ih / h, (iw / r) / h if h else 1, (ih * r) / w if w else 1)
            w, h = w * k, h * k
        x = max(0, min(x, iw - w))
        y = max(0, min(y, ih - h))
        self.sel = [x, y, x + w, y + h]
        self.redraw()

    def _sync_fields(self):
        if not self.doc:
            return
        l, t, r, b = self.box()
        self._syncing = True
        for k, v in zip("xywh", (l, t, r - l, b - t)):
            if self.fields[k].get() != str(v):
                self.fields[k].set(str(v))
        self._syncing = False

    # ------------------------------------------------------------ drawing
    def _on_resize(self, event):
        if self._resize_job:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(60, self._after_resize)

    def _after_resize(self):
        self._resize_job = None
        if self.doc:
            self._fit()
            self.redraw()
        else:
            self._show_empty()

    def _fit(self):
        """Scale the image to fit the canvas and build the two backdrops."""
        cw = max(self.canvas.winfo_width(), 100) - 40
        ch = max(self.canvas.winfo_height(), 100) - 40
        iw, ih = self.doc.size
        self.scale = min(cw / iw, ch / ih, 16.0)
        vw, vh = max(1, round(iw * self.scale)), max(1, round(ih * self.scale))
        self.ox = (self.canvas.winfo_width() - vw) // 2
        self.oy = (self.canvas.winfo_height() - vh) // 2
        img = self.doc.image
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA")
        resample = Image.Resampling.NEAREST if self.scale >= 2 else Image.Resampling.LANCZOS
        small = img.resize((vw, vh), resample)
        if small.mode == "RGBA":
            board = checkerboard((vw, vh))
            board.paste(small, mask=small.getchannel("A"))
            small = board
        self.view = small
        self.view_dim = ImageEnhance.Brightness(small).enhance(0.38)
        self._photos = [ImageTk.PhotoImage(self.view_dim)]

    def to_canvas(self, x, y):
        return self.ox + x * self.scale, self.oy + y * self.scale

    def to_image(self, cx, cy):
        return (cx - self.ox) / self.scale, (cy - self.oy) / self.scale

    def redraw(self):
        if not self.doc or self.view is None:
            return
        c = self.canvas
        c.delete("all")
        c.create_image(self.ox, self.oy, anchor="nw", image=self._photos[0])
        l, t, r, b = self.box()
        x0, y0 = self.to_canvas(l, t)
        x1, y1 = self.to_canvas(r, b)
        vx0, vy0 = round(x0 - self.ox), round(y0 - self.oy)
        vx1, vy1 = round(x1 - self.ox), round(y1 - self.oy)
        if vx1 > vx0 and vy1 > vy0:
            bright = ImageTk.PhotoImage(self.view.crop((vx0, vy0, vx1, vy1)))
            self._photos[1:] = [bright]
            c.create_image(self.ox + vx0, self.oy + vy0, anchor="nw", image=bright)
        # rule-of-thirds guides
        for i in (1, 2):
            gx = x0 + (x1 - x0) * i / 3
            gy = y0 + (y1 - y0) * i / 3
            c.create_line(gx, y0, gx, y1, fill="#ffffff", dash=(3, 4))
            c.create_line(x0, gy, x1, gy, fill="#ffffff", dash=(3, 4))
        c.create_rectangle(x0, y0, x1, y1, outline="#000000", width=3)
        c.create_rectangle(x0, y0, x1, y1, outline="#ffffff", width=1)
        hs = HANDLE / 2
        for hx, hy in self._handle_points(x0, y0, x1, y1).values():
            c.create_rectangle(hx - hs, hy - hs, hx + hs, hy + hs,
                               fill="#ffffff", outline="#1d74c2")
        self._sync_fields()
        self._update_status()

    def _handle_points(self, x0, y0, x1, y1):
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        return {"nw": (x0, y0), "n": (mx, y0), "ne": (x1, y0), "e": (x1, my),
                "se": (x1, y1), "s": (mx, y1), "sw": (x0, y1), "w": (x0, my)}

    def _update_status(self):
        d = self.doc
        left = d.describe()
        if d.n_frames > 1:
            left += f" — all {d.n_frames} {'frames' if d.animated else 'pages'} are cropped"
        self.status_left.config(text=left)
        l, t, r, b = self.box()
        zoom = f"{self.scale * 100:.0f}%"
        self.status_right.config(text=f"Crop {r - l} × {b - t} px at ({l}, {t})    View {zoom}")

    # --------------------------------------------------------- mouse
    def _hit(self, cx, cy) -> str:
        x0, y0 = self.to_canvas(self.sel[0], self.sel[1])
        x1, y1 = self.to_canvas(self.sel[2], self.sel[3])
        for name, (hx, hy) in self._handle_points(x0, y0, x1, y1).items():
            if abs(cx - hx) <= GRAB and abs(cy - hy) <= GRAB:
                return name
        near_x = x0 - GRAB <= cx <= x1 + GRAB
        near_y = y0 - GRAB <= cy <= y1 + GRAB
        if near_y and abs(cx - x0) <= GRAB / 2:
            return "w"
        if near_y and abs(cx - x1) <= GRAB / 2:
            return "e"
        if near_x and abs(cy - y0) <= GRAB / 2:
            return "n"
        if near_x and abs(cy - y1) <= GRAB / 2:
            return "s"
        if x0 < cx < x1 and y0 < cy < y1:
            return "move"
        return "new"

    def _hover(self, event):
        if self.doc and not self._drag:
            mode = self._hit(event.x, event.y)
            if mode == "move" and self.box() == (0, 0, *self.doc.size):
                mode = "new"
            self.canvas.config(cursor=CURSORS[mode])

    def _press(self, event):
        if not self.doc:
            return
        self.canvas.focus_set()
        mode = self._hit(event.x, event.y)
        ix, iy = self._clamped_point(event.x, event.y)
        if mode == "new":
            self._drag = ("se", (ix, iy), None)
            self.sel = [ix, iy, ix, iy]
        elif mode == "move" and self.box() == (0, 0, *self.doc.size):
            # the box is the whole image, so it can't move: draw a new one
            self._drag = ("se", (ix, iy), None)
            self.sel = [ix, iy, ix, iy]
        elif mode == "move":
            self._drag = ("move", (ix, iy), list(self.sel))
        else:
            self._drag = (mode, None, list(self.sel))

    def _clamped_point(self, cx, cy):
        iw, ih = self.doc.size
        x, y = self.to_image(cx, cy)
        return max(0.0, min(iw, x)), max(0.0, min(ih, y))

    def _motion(self, event):
        if not self.doc or not self._drag:
            return
        mode, start, orig = self._drag
        px, py = self._clamped_point(event.x, event.y)
        if mode == "move":
            self._do_move(px - start[0], py - start[1], orig)
        elif start is not None:  # drawing a new box from the press point
            self._resize_from_anchor(start, px, py)
        else:
            self._resize_handle(mode, px, py, orig)
        self.redraw()

    def _release(self, event):
        if self._drag and self.doc:
            l, t, r, b = self.sel
            if r - l < MIN_SIZE or b - t < MIN_SIZE:  # a click, not a drag
                self.select_all()
        self._drag = None
        self._hover(event)

    def _do_move(self, dx, dy, orig):
        iw, ih = self.doc.size
        l, t, r, b = orig
        dx = max(-l, min(iw - r, dx))
        dy = max(-t, min(ih - b, dy))
        self.sel = [l + dx, t + dy, r + dx, b + dy]

    def _resize_from_anchor(self, anchor, px, py):
        """Box between a fixed corner and the pointer, honouring the ratio."""
        ax, ay = anchor
        iw, ih = self.doc.size
        w, h = abs(px - ax), abs(py - ay)
        sx = 1 if px >= ax else -1
        sy = 1 if py >= ay else -1
        ratio = self.ratio_value()
        if ratio:
            max_w = iw - ax if sx > 0 else ax
            max_h = ih - ay if sy > 0 else ay
            if h == 0 or w / max(h, 1e-9) > ratio:
                h = w / ratio
            else:
                w = h * ratio
            k = min(1.0, max_w / w if w else 1, max_h / h if h else 1)
            w, h = w * k, h * k
        x2, y2 = ax + sx * w, ay + sy * h
        self.sel = [min(ax, x2), min(ay, y2), max(ax, x2), max(ay, y2)]

    def _resize_handle(self, mode, px, py, orig):
        l, t, r, b = orig
        if len(mode) == 2:  # corner: the opposite corner stays put
            ax = r if "w" in mode else l
            ay = b if "n" in mode else t
            self._resize_from_anchor((ax, ay), px, py)
            return
        iw, ih = self.doc.size
        ratio = self.ratio_value()
        if mode in ("w", "e"):
            if mode == "w":
                l = min(px, r - MIN_SIZE)
            else:
                r = max(px, l + MIN_SIZE)
            if ratio:  # height follows, centred on the old middle
                h = (r - l) / ratio
                cy = (t + b) / 2
                if h > ih:
                    h = ih
                    w = h * ratio
                    l, r = (r - w, r) if mode == "w" else (l, l + w)
                t = min(max(cy - h / 2, 0), ih - h)
                b = t + h
        else:
            if mode == "n":
                t = min(py, b - MIN_SIZE)
            else:
                b = max(py, t + MIN_SIZE)
            if ratio:
                w = (b - t) * ratio
                cx = (l + r) / 2
                if w > iw:
                    w = iw
                    h = w / ratio
                    t, b = (b - h, b) if mode == "n" else (t, t + h)
                l = min(max(cx - w / 2, 0), iw - w)
                r = l + w
        self.sel = [l, t, r, b]


def self_test(report_path: str) -> int:
    """Check a packaged build without opening a window: every format it
    should save is cropped and read back. Writes a report; 0 means passed."""
    import tempfile

    lines = [f"Image Cropper {cropper.__version__} self-test",
             f"Python {sys.version.split()[0]}, Pillow {Image.__version__}, "
             f"Tk {tk.TkVersion}, HEIF {'yes' if cropper.HEIF_AVAILABLE else 'NO'}"]
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "src.png")
        Image.new("RGB", (64, 48), (0, 160, 0)).save(src)
        for fmt in cropper.writable_formats():
            out = os.path.join(tmp, "out" + fmt.exts[0])
            try:
                cropper.crop_file(src, (8, 8, 40, 40), out)
                got = cropper.load(out).size
                ok = got == (32, 32) or (fmt.pil in ("ICO", "ICNS") and got[0] == got[1])
                lines.append(f"{'ok  ' if ok else 'FAIL'} {fmt.name}: {got}")
            except Exception as e:  # report every failure, don't stop
                ok = False
                lines.append(f"FAIL {fmt.name}: {e}")
            failed += not ok
    expected = {"JPEG", "PNG", "GIF", "WEBP", "TIFF", "AVIF", "HEIF"}
    missing = expected - {f.pil for f in cropper.writable_formats()}
    if missing:
        lines.append("MISSING " + ", ".join(sorted(missing)))
        failed += 1
    lines.append("PASSED" if not failed else f"FAILED ({failed})")
    with open(report_path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return 0 if not failed else 1


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        sys.exit(self_test(sys.argv[2]))
    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    app = App(root)
    args = [a for a in sys.argv[1:] if not a.startswith("-psn")]  # macOS Finder arg
    if args:
        root.after(100, lambda: app.open(args[0]))
    # macOS: files dropped on the Dock icon or opened with "Open With"
    if sys.platform == "darwin":
        root.createcommand("::tk::mac::OpenDocument", lambda *paths: app.open(paths[0]))
    root.mainloop()


if __name__ == "__main__":
    main()
