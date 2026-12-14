#!/usr/bin/env python3
"""Thumbnail grid + full-size image viewer for herdr panes (Kitty graphics)."""

import base64
import fcntl
import hashlib
import json
import os
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import tty
import unicodedata

import registry

EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".bmp", ".tif", ".tiff"}
STATE_DIR = os.environ.get("HERDR_PLUGIN_STATE_DIR") or os.path.expanduser("~/.cache/herdr-image-viewer")
CACHE_DIR = os.path.join(STATE_DIR, "cache")
LAST_FILE = os.path.join(STATE_DIR, "last.json")

THUMB_PX = 480
SRC_PX = 6000          # max side of the zoom source image (only larger images are shrunk)
THUMB_TARGET_COLS = 30

# Zoom (k = cells per source pixel)
AUTO_MAX_K = 1 / 8     # when auto-fitting to width, never show 8 source px larger than 1 cell
MAX_K = 1.0            # max zoom (1 source px = 1 cell)
ZOOM_STEP = 1.5
KEY_STEP = 0.3         # scroll per arrow key (fraction of the visible area)
WHEEL_STEP = 0.15

# how much to shrink a split pane for the grid (opens at 0.5, so 0.2 gives 30% width)
SPLIT_SHRINK = float(os.environ.get("HERDR_IMG_SPLIT_SHRINK", "0.2"))

ESC = "\x1b"
CLEAR_IMAGES = "\x1b_Ga=d,d=A,q=2\x1b\\"
SYNC_BEGIN = "\x1b[?2026h"  # synchronized output: never show a half-drawn frame
SYNC_END = "\x1b[?2026l"

# Zoomed view: send the image once and, when scrolling, only change the source rectangle (Kitty x,y,w,h).
# If the view looks broken, HERDR_IMG_CROP=sips falls back to cropping with sips every time.
USE_SRC_RECT = os.environ.get("HERDR_IMG_CROP", "rect") != "sips"
FULL_IMAGE_ID = 4242


# ---------------------------------------------------------------- input files

def list_images(d):
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    return [
        os.path.join(d, n)
        for n in names
        if not n.startswith(".") and os.path.splitext(n)[1].lower() in EXTS
    ]


def resolve_input():
    raw = os.environ.get("HERDR_IMG_PATHS", "")
    args = [line for line in raw.split("\n") if line.strip()]
    if not args:
        try:
            with open(LAST_FILE) as f:
                data = json.load(f)
            files = [p for p in data["files"] if os.path.exists(p)]
            if files:
                return files, min(data.get("index", 0), len(files) - 1), "grid"
        except Exception:
            pass
        args = [os.getcwd()]

    if len(args) == 1 and os.path.isfile(args[0]):
        target = args[0]
        files = list_images(os.path.dirname(target))
        if target not in files:
            files.insert(0, target)
        return files, files.index(target), "full"

    files = []
    for a in args:
        if os.path.isdir(a):
            files += list_images(a)
        elif os.path.isfile(a):
            files.append(a)
    return files, 0, "grid"


def save_last(files, index):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(LAST_FILE, "w") as f:
            json.dump({"files": files, "index": index}, f)
    except OSError:
        pass


# ---------------------------------------------------------------- image prep

def png_size(path):
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


_prep_cache = {}
_b64_cache = {}


def prepare(path, max_px):
    """Return (png_path, (w, h)) of a PNG no larger than max_px, or None."""
    key = (path, max_px)
    if key in _prep_cache:
        return _prep_cache[key]
    result = None
    size = png_size(path)
    if size and max(size) <= max_px:
        result = (path, size)
    else:
        try:
            st = os.stat(path)
            h = hashlib.sha1(f"{path}|{st.st_mtime}|{st.st_size}|{max_px}".encode()).hexdigest()
            out = os.path.join(CACHE_DIR, h + ".png")
            if not os.path.exists(out):
                os.makedirs(CACHE_DIR, exist_ok=True)
                cmd = ["sips", "-s", "format", "png"]
                if not size or max(size) > max_px:
                    cmd += ["-Z", str(max_px)]
                subprocess.run(cmd + [path, "--out", out], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=True)
            osize = png_size(out)
            if osize:
                result = (out, osize)
        except Exception:
            result = None
    _prep_cache[key] = result
    return result


_crop_cache = {}


def crop(src, x, y, cw, ch):
    """Crop a region of a PNG with sips. Returns (png_path, (w, h)) or None."""
    size = png_size(src)
    if not size:
        return None
    w, h = size
    # sips treats a --cropOffset of 0 as "not given" and crops the center, so use at least 1
    x, y = max(1, min(x, w - 2)), max(1, min(y, h - 2))
    cw, ch = max(1, min(cw, w - x)), max(1, min(ch, h - y))
    key = (src, x, y, cw, ch)
    if key in _crop_cache:
        return _crop_cache[key]
    os.makedirs(CACHE_DIR, exist_ok=True)
    name = "crop-%d-%s.png" % (os.getpid(), hashlib.sha1(repr(key).encode()).hexdigest()[:16])
    out = os.path.join(CACHE_DIR, name)
    try:
        subprocess.run(["sips", "-c", str(ch), str(cw), "--cropOffset", str(y), str(x), src, "--out", out],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        result = (out, png_size(out) or (cw, ch))
    except Exception:
        result = None
    if len(_crop_cache) > 40:  # drop old crops
        for old_key in list(_crop_cache)[:20]:
            old = _crop_cache.pop(old_key)
            if old:
                _b64_cache.pop(old[0], None)
                try:
                    os.remove(old[0])
                except OSError:
                    pass
    _crop_cache[key] = result
    return result


def cleanup_crops():
    for r in _crop_cache.values():
        if r:
            try:
                os.remove(r[0])
            except OSError:
                pass


def b64(path):
    if path not in _b64_cache:
        with open(path, "rb") as f:
            _b64_cache[path] = base64.standard_b64encode(f.read()).decode()
    return _b64_cache[path]


# ---------------------------------------------------------------- terminal

class Term:
    def __init__(self):
        self.fd = sys.stdin.fileno()
        self.old = termios.tcgetattr(self.fd)
        self.out = sys.stdout.buffer
        self.cell_ratio = 2.0  # cell height / cell width

    def __enter__(self):
        tty.setcbreak(self.fd)
        self.write("\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1006h")
        self.cell_ratio = self._detect_cell_ratio()
        return self

    def __exit__(self, *exc):
        self.write(CLEAR_IMAGES + "\x1b[?1006l\x1b[?1000l\x1b[2J\x1b[?25h\x1b[?1049l")
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)

    def write(self, s):
        self.out.write(s.encode())
        self.out.flush()

    def size(self):
        s = os.get_terminal_size()
        return s.columns, s.lines

    def _detect_cell_ratio(self):
        try:
            buf = fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8)
            rows, cols, xp, yp = struct.unpack("HHHH", buf)
            if xp and yp and rows and cols:
                return (yp / rows) / (xp / cols)
        except Exception:
            pass
        # Ask the terminal for its cell size in pixels: CSI 16 t -> CSI 6;h;w t
        self.write("\x1b[16t")
        data = b""
        while True:
            r, _, _ = select.select([self.fd], [], [], 0.3)
            if not r:
                break
            data += os.read(self.fd, 256)
            m = re.search(rb"\x1b\[6;(\d+);(\d+)t", data)
            if m:
                h, w = int(m.group(1)), int(m.group(2))
                if h and w:
                    return h / w
                break
        return 2.0

    def read_events(self, timeout):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return []
        data = os.read(self.fd, 4096)
        if data == b"\x1b":
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                data += os.read(self.fd, 4096)
        return parse_input(data.decode("utf-8", "replace"))


KEYMAP = {
    "A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end",
    "5~": "pgup", "6~": "pgdn", "1~": "home", "4~": "end",
}


def parse_input(s):
    events = []
    i = 0
    while i < len(s):
        c = s[i]
        if c == ESC:
            if i + 1 >= len(s):
                events.append(("key", "esc"))
                i += 1
                continue
            nxt = s[i + 1]
            if nxt == "[" and i + 2 < len(s) and s[i + 2] == "<":
                m = re.match(r"\x1b\[<(\d+);(\d+);(\d+)([Mm])", s[i:])
                if m:
                    b, x, y, kind = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
                    if kind == "M":
                        events.append(("mouse", b, x, y))
                    i += m.end()
                    continue
            if nxt in "[O":
                j = i + 2
                while j < len(s) and not ("\x40" <= s[j] <= "\x7e"):
                    j += 1
                seq = s[i + 2:j + 1]
                name = KEYMAP.get(seq[-1:] if not seq.endswith("~") else seq)
                if name:
                    events.append(("key", name))
                i = j + 1
                continue
            events.append(("key", "esc"))
            i += 1
            continue
        if c in "\r\n":
            events.append(("key", "enter"))
        elif c in "\x7f\b":
            events.append(("key", "back"))
        else:
            events.append(("key", c))
        i += 1
    return events


# ---------------------------------------------------------------- drawing

def disp_width(s):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def trunc(s, w):
    if disp_width(s) <= w:
        return s
    out, cur = "", 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if cur + cw > w - 1:
            break
        out += ch
        cur += cw
    return out + "…"


def at(row, col):
    return f"\x1b[{row};{col}H"


def fit(img_w, img_h, box_cols, box_rows, ratio):
    """Fit image into box (cells). Returns (cols, rows, use_cols)."""
    if box_cols < 1 or box_rows < 1:
        return 0, 0, True
    rows_if_full_width = box_cols * img_h / img_w / ratio
    if rows_if_full_width <= box_rows:
        return box_cols, max(1, round(rows_if_full_width)), True
    cols = max(1, min(box_cols, round(box_rows * ratio * img_w / img_h)))
    return cols, box_rows, False


def place_image(prepped, row, col, box_cols, box_rows, ratio, outer=None):
    """Fit image into box_cols x box_rows, centered within outer (cols, rows) or the box."""
    oc, orr = outer or (box_cols, box_rows)
    if not prepped:
        return at(row + orr // 2, col + max(0, oc // 2 - 4)) + "\x1b[90m(no img)\x1b[0m"
    path, (w, h) = prepped
    c, r, use_cols = fit(w, h, box_cols, box_rows, ratio)
    if c == 0:
        return ""
    row += max(0, (orr - r) // 2)
    col += max(0, (oc - c) // 2)
    dim = f"c={c}" if use_cols else f"r={r}"
    data = b64(path)
    chunks = [data[k:k + 4096] for k in range(0, len(data), 4096)] or [""]
    parts = [at(row, col)]
    for n, chunk in enumerate(chunks):
        more = 1 if n < len(chunks) - 1 else 0
        head = f"a=T,f=100,q=2,C=1,{dim},m={more}" if n == 0 else f"m={more}"
        parts.append(f"\x1b_G{head};{chunk}\x1b\\")
    return "".join(parts)


def transmit(path, image_id):
    """Send a PNG to the terminal without displaying it."""
    data = b64(path)
    chunks = [data[k:k + 4096] for k in range(0, len(data), 4096)] or [""]
    parts = []
    for n, chunk in enumerate(chunks):
        more = 1 if n < len(chunks) - 1 else 0
        head = f"a=t,f=100,i={image_id},q=2,m={more}" if n == 0 else f"m={more}"
        parts.append(f"\x1b_G{head};{chunk}\x1b\\")
    return "".join(parts)


def place_region(image_id, rect, row, col, box_cols, box_rows, ratio, outer=None):
    """Show part (x, y, w, h in source px) of a transmitted image, fit in the box.

    The same placement id is reused, so the previous placement is replaced in place.
    """
    x, y, w, h = rect
    oc, orr = outer or (box_cols, box_rows)
    c, r, use_cols = fit(w, h, box_cols, box_rows, ratio)
    if c == 0:
        return ""
    row += max(0, (orr - r) // 2)
    col += max(0, (oc - c) // 2)
    dim = f"c={c}" if use_cols else f"r={r}"
    return (at(row, col)
            + f"\x1b_Ga=p,i={image_id},p=1,x={x},y={y},w={w},h={h},{dim},C=1,q=2\x1b\\")


class Viewer:
    def __init__(self, term, files, index, mode):
        self.t = term
        self.files = files
        self.sel = index
        self.mode = mode
        self.top = 0
        self.rects = []  # (row0, col0, row1, col1, index) for clicks in grid
        self.layout = None
        self.rev = 0  # bumped on every handled event that may change the view
        self.full_key = None  # (path, cols, lines) of the image currently on screen in full view
        self.reset_view()

    # -- layout
    def grid_layout(self):
        cols, lines = self.t.size()
        ncol = max(1, cols // THUMB_TARGET_COLS)
        tw = cols // ncol
        iw = max(4, tw - 3)
        bh = max(3, round(iw * 0.62 / self.t.cell_ratio))
        ih = bh + 3  # top border + image + bottom border + label
        nrow = max(1, (lines - 2) // ih)
        return cols, lines, ncol, tw, iw, bh, ih, nrow

    # -- drawing
    def draw(self):
        if self.mode == "grid":
            self.draw_grid()
        else:
            self.draw_full()

    def header_footer(self, title, help_text):
        cols, lines = self.t.size()
        title = trunc(title, cols - 2)
        pad = " " * max(0, cols - 1 - disp_width(title))
        return (at(1, 1) + "\x1b[2K\x1b[1;7m " + title + pad + "\x1b[0m"
                + at(lines, 1) + "\x1b[2K\x1b[90m " + trunc(help_text, cols - 2) + "\x1b[0m")

    def draw_grid(self):
        cols, lines, ncol, tw, iw, bh, ih, nrow = self.grid_layout()
        srow = self.sel // ncol
        if srow < self.top:
            self.top = srow
        if srow >= self.top + nrow:
            self.top = srow - nrow + 1
        self.full_key = None
        out = [SYNC_BEGIN, CLEAR_IMAGES, "\x1b[2J"]
        d = os.path.dirname(self.files[self.sel]) if self.files else ""
        out.append(self.header_footer(
            f"{len(self.files)} images  {d}",
            "←↑↓→ select   Enter/click zoom   PgUp/PgDn page   q/Esc close"))
        self.rects = []
        for r in range(nrow):
            for ci in range(ncol):
                idx = (self.top + r) * ncol + ci
                if idx >= len(self.files):
                    break
                y0 = 2 + r * ih
                x0 = 1 + ci * tw
                selected = idx == self.sel
                color = "\x1b[1;36m" if selected else "\x1b[90m"
                out.append(color + at(y0, x0) + "┌" + "─" * iw + "┐")
                for k in range(bh):
                    out.append(at(y0 + 1 + k, x0) + "│" + at(y0 + 1 + k, x0 + iw + 1) + "│")
                out.append(at(y0 + bh + 1, x0) + "└" + "─" * iw + "┘" + "\x1b[0m")
                name = trunc(os.path.basename(self.files[idx]), iw + 2)
                label = ("\x1b[1;7;36m" if selected else "") + name + "\x1b[0m"
                out.append(at(y0 + bh + 2, x0) + label)
                out.append(place_image(prepare(self.files[idx], THUMB_PX), y0 + 1, x0 + 1, iw, bh,
                                       self.t.cell_ratio))
                self.rects.append((y0, x0, y0 + ih - 1, x0 + tw - 1, idx))
        self.layout = (ncol, nrow)
        out.append(SYNC_END)
        self.t.write("".join(out))

    # -- full view (zoom / scroll)
    def reset_view(self):
        self.f = None  # zoom factor relative to fit-whole; None = auto
        self.ox = 0.0  # top-left of the visible region, in source pixels
        self.oy = 0.0
        self.metrics = None

    def view_metrics(self):
        """Compute (src, w, h, W, H, k0, k) for the current image and pane size.

        W/H: box size in cell-width units. k: cells (width) per source pixel.
        """
        cols, lines = self.t.size()
        src = prepare(self.files[self.sel], SRC_PX)
        if not src:
            return None
        path, (w, h) = src
        W = cols
        H = (lines - 2) * self.t.cell_ratio
        k0 = min(W / w, H / h)
        if self.f is None:
            # Fit to width by default so tall and wide images stay readable (but don't zoom in too far)
            k = max(k0, min(W / w, AUTO_MAX_K))
            if k0 >= k * 0.75:  # if it almost fits, show the whole image rather than scroll a little
                k = k0
        else:
            k = k0 * self.f
        k = max(k0, min(k, MAX_K))
        return path, w, h, W, H, k0, k

    def clamp_offsets(self, w, h, vw, vh):
        self.ox = max(0.0, min(self.ox, w - vw))
        self.oy = max(0.0, min(self.oy, h - vh))

    def draw_full(self):
        cols, lines = self.t.size()
        path = self.files[self.sel]
        m = self.view_metrics()
        self.metrics = m
        # Same image and pane size: only swap the source rectangle without clearing (no flicker)
        key = (path, cols, lines)
        incremental = USE_SRC_RECT and m is not None and self.full_key == key
        out = [SYNC_BEGIN]
        if not incremental:
            out += [CLEAR_IMAGES, "\x1b[2J"]
        zoom_txt = ""
        if m:
            src, w, h, W, H, k0, k = m
            vw, vh = min(w, W / k), min(h, H / k)
            self.clamp_offsets(w, h, vw, vh)
            box_rows = lines - 2
            dc = max(1, min(cols, round(vw * k)))
            dr = max(1, min(box_rows, round(vh * k / self.t.cell_ratio)))
            if USE_SRC_RECT:
                x, y = int(self.ox), int(self.oy)
                cw, ch = min(w - x, int(round(vw))), min(h - y, int(round(vh)))
                if not incremental:
                    out.append(transmit(src, FULL_IMAGE_ID))
                out.append(place_region(FULL_IMAGE_ID, (x, y, cw, ch), 2, 1, dc, dr,
                                        self.t.cell_ratio, outer=(cols, box_rows)))
            else:
                if vw >= w and vh >= h:
                    region = (src, (w, h))
                else:
                    region = crop(src, int(self.ox), int(self.oy), int(round(vw)), int(round(vh)))
                out.append(place_image(region, 2, 1, dc, dr, self.t.cell_ratio,
                                       outer=(cols, box_rows)))
            pct = round(k / k0 * 100)
            zoom_txt = f"  {pct}%"
            if vh < h:
                zoom_txt += f"  ↕{round(self.oy / max(1, h - vh) * 100)}%"
            if vw < w:
                zoom_txt += f"  ↔{round(self.ox / max(1, w - vw) * 100)}%"
        else:
            out.append(place_image(None, 2, 1, cols, lines - 2, self.t.cell_ratio))
        orig = png_size(path)
        dims = f"  {orig[0]}x{orig[1]}" if orig else ""
        out.append(self.header_footer(
            f"[{self.sel + 1}/{len(self.files)}] {os.path.basename(path)}{dims}{zoom_txt}",
            "↑↓/wheel scroll  ←→ prev/next  +/- zoom  0 fit  w width  click/Esc grid  q close"))
        out.append(SYNC_END)
        self.t.write("".join(out))
        self.full_key = key if m is not None else None

    def _visible(self):
        if not self.metrics:
            return None
        src, w, h, W, H, k0, k = self.metrics
        return w, h, W, H, k0, k, min(w, W / k), min(h, H / k)

    def zoom_to(self, new_k):
        v = self._visible()
        if not v:
            return
        w, h, W, H, k0, k, vw, vh = v
        new_k = max(k0, min(new_k, MAX_K))
        cx, cy = self.ox + vw / 2, self.oy + vh / 2
        nvw, nvh = min(w, W / new_k), min(h, H / new_k)
        self.f = new_k / k0
        self.ox, self.oy = cx - nvw / 2, cy - nvh / 2
        self.clamp_offsets(w, h, nvw, nvh)

    def scroll(self, dx, dy):
        """Scroll by fractions of the viewport. Returns False if nothing could scroll."""
        v = self._visible()
        if not v:
            return False
        w, h, W, H, k0, k, vw, vh = v
        before = (self.ox, self.oy)
        self.ox += dx * vw
        self.oy += dy * vh
        self.clamp_offsets(w, h, vw, vh)
        return (self.ox, self.oy) != before

    def can_scroll(self, axis):
        v = self._visible()
        if not v:
            return False
        w, h, W, H, k0, k, vw, vh = v
        return vh < h - 0.5 if axis == "y" else vw < w - 0.5

    # -- events
    def select(self, i):
        if not self.files:
            return
        i = max(0, min(len(self.files) - 1, i))
        if i != self.sel:
            self.sel = i
            self.reset_view()

    def move(self, delta):
        self.select(self.sel + delta)

    def handle(self, ev):
        """Return False to quit."""
        self.rev += 1  # assume something changed; main loop redraws
        if ev[0] == "key":
            k = ev[1]
            if k in ("q", "Q", "\x03"):
                return False
            if self.mode == "grid":
                ncol, nrow = self.layout or (1, 1)
                if k == "esc":
                    return False
                if k in ("left", "h"):
                    self.move(-1)
                elif k in ("right", "l"):
                    self.move(1)
                elif k in ("up", "k"):
                    self.move(-ncol)
                elif k in ("down", "j"):
                    self.move(ncol)
                elif k == "pgup":
                    self.move(-ncol * nrow)
                elif k == "pgdn":
                    self.move(ncol * nrow)
                elif k in ("home", "g"):
                    self.select(0)
                elif k in ("end", "G"):
                    self.select(len(self.files) - 1)
                elif k in ("enter", " "):
                    self.mode = "full"
                    self.reset_view()
                else:
                    self.rev -= 1
            else:
                self.handle_full_key(k)
        elif ev[0] == "mouse":
            _, b, x, y = ev
            if self.mode == "grid":
                ncol = (self.layout or (1,))[0]
                if b == 64:
                    self.move(-ncol)
                elif b == 65:
                    self.move(ncol)
                elif b == 0:
                    for (r0, c0, r1, c1, idx) in self.rects:
                        if r0 <= y <= r1 and c0 <= x <= c1:
                            self.select(idx)
                            self.mode = "full"
                            self.reset_view()
                            break
                else:
                    self.rev -= 1
            else:
                base = b & ~(4 | 8 | 16)  # strip shift/alt/ctrl
                ctrl, shift = bool(b & 16), bool(b & 4)
                if base in (64, 65):
                    up = base == 64
                    if ctrl:
                        self.zoom_by(ZOOM_STEP if up else 1 / ZOOM_STEP)
                    elif shift:
                        self.scroll(-WHEEL_STEP if up else WHEEL_STEP, 0)
                    elif self.can_scroll("y"):
                        self.scroll(0, -WHEEL_STEP if up else WHEEL_STEP)
                    else:
                        self.move(-1 if up else 1)
                elif base in (66, 67):  # horizontal wheel
                    self.scroll(-WHEEL_STEP if base == 66 else WHEEL_STEP, 0)
                elif b == 0:
                    self.mode = "grid"
                else:
                    self.rev -= 1
        return True

    def zoom_by(self, factor):
        if self.metrics:
            self.zoom_to(self.metrics[6] * factor)

    def handle_full_key(self, k):
        if k in ("esc", "enter", "back"):
            self.mode = "grid"
        elif k in ("+", "="):
            self.zoom_by(ZOOM_STEP)
        elif k in ("-", "_"):
            self.zoom_by(1 / ZOOM_STEP)
        elif k == "0":
            self.f = 1.0
            self.ox = self.oy = 0.0
        elif k == "w":
            m = self.metrics
            if m:
                src, w, h, W, H, k0, kk = m
                was_whole = min(h, H / kk) >= h - 0.5
                self.zoom_to(W / w)
                self.ox = 0.0
                if was_whole:
                    self.oy = 0.0
        elif k in ("n", "]"):
            self.move(1)
        elif k in ("p", "["):
            self.move(-1)
        elif k in ("up", "k"):
            if not self.scroll(0, -KEY_STEP) and not self.can_scroll("y"):
                self.move(-1)
        elif k in ("down", "j"):
            if not self.scroll(0, KEY_STEP) and not self.can_scroll("y"):
                self.move(1)
        elif k == "pgup":
            if not self.scroll(0, -0.9) and not self.can_scroll("y"):
                self.move(-1)
        elif k in ("pgdn", " "):
            if not self.scroll(0, 0.9) and not self.can_scroll("y"):
                self.move(1)
        elif k in ("left", "h"):
            if self.can_scroll("x"):
                self.scroll(-KEY_STEP, 0)
            else:
                self.move(-1)
        elif k in ("right", "l"):
            if self.can_scroll("x"):
                self.scroll(KEY_STEP, 0)
            else:
                self.move(1)
        elif k in ("home", "g"):
            self.select(0)
        elif k in ("end", "G"):
            self.select(len(self.files) - 1)
        else:
            self.rev -= 1


class PaneControl:
    """In a split pane: shrink for the grid, zoom to the whole tab for full view."""

    def __init__(self):
        self.bin = os.environ.get("HERDR_BIN_PATH", "herdr")
        self.pane = os.environ.get("HERDR_PANE_ID")
        self.enabled = bool(self.pane) and os.environ.get("HERDR_IMG_PLACEMENT") == "split"
        self.direction = os.environ.get("HERDR_IMG_DIRECTION", "right")
        self.zoomed = False

    def _run(self, *args):
        try:
            subprocess.run([self.bin, "pane", *args], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=3)
        except Exception:
            pass

    def shrink(self):
        if self.enabled and SPLIT_SHRINK > 0:
            self._run("resize", "--pane", self.pane, "--direction", self.direction,
                      "--amount", str(SPLIT_SHRINK))

    def sync(self, mode):
        if not self.enabled:
            return
        want = mode == "full"
        if want != self.zoomed:
            self._run("zoom", "--pane", self.pane, "--on" if want else "--off")
            self.zoomed = want


def main():
    files, index, mode = resolve_input()
    if not files:
        print("No images found. Press any key to close.")
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            os.read(fd, 1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        return

    resized = [True]
    signal.signal(signal.SIGWINCH, lambda *_: resized.__setitem__(0, True))

    pane = PaneControl()
    pane.shrink()
    pane.sync(mode)

    # Record this viewer: herdr-img closes it before opening the next one (panes/<tab>),
    # and hook.py closes it when the pane it was opened next to closes (owners/<pane>)
    tab = os.environ.get("HERDR_TAB_ID")
    owner = os.environ.get("HERDR_IMG_OWNER")
    if pane.pane:
        if tab:
            registry.write("panes", tab, pane.pane)
        if owner and owner != pane.pane:
            registry.write("owners", owner, pane.pane)

    with Term() as term:
        v = Viewer(term, files, index, mode)
        try:
            dirty = True
            while True:
                if resized[0]:
                    resized[0] = False
                    dirty = True
                if dirty:
                    v.draw()
                    dirty = False
                for ev in term.read_events(0.2):
                    before = (v.sel, v.mode, v.rev)
                    if not v.handle(ev):
                        return
                    if v.mode != before[1]:
                        pane.sync(v.mode)  # resize triggers SIGWINCH -> redraw
                    if (v.sel, v.mode, v.rev) != before:
                        dirty = True
        except KeyboardInterrupt:
            pass
        finally:
            cleanup_crops()
            save_last(v.files, v.sel)
            pane.sync("grid")
            if pane.pane:
                registry.forget_viewer(pane.pane)


if __name__ == "__main__":
    main()
