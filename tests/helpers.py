"""Shared helpers for the tests: tiny PNG files, a fake terminal, a fake herdr binary."""

import os
import stat
import struct
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def write_png(path, w, h, rgb=(200, 80, 40)):
    """Write a solid-color RGB PNG without any image library."""
    row = b"\x00" + bytes(rgb) * w
    raw = row * h

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return path


class FakeTerm:
    """Collects what the viewer writes instead of sending it to a terminal."""

    def __init__(self, cols=80, lines=40, cell_ratio=2.0):
        self.cols, self.lines, self.cell_ratio = cols, lines, cell_ratio
        self.writes = []

    def size(self):
        return self.cols, self.lines

    def write(self, s):
        self.writes.append(s)

    def last(self):
        return self.writes[-1] if self.writes else ""


FAKE_HERDR = """#!/bin/sh
# Records every call, one line per call, arguments separated by tabs.
log="$FAKE_HERDR_LOG"
first=1
for a in "$@"; do
  if [ $first = 1 ]; then printf '%s' "$a" >> "$log"; first=0; else printf '\\t%s' "$a" >> "$log"; fi
done
printf '\\n' >> "$log"
"""


class FakeHerdr:
    """A stand-in herdr binary that only logs its arguments."""

    def __init__(self):
        self.dir = tempfile.TemporaryDirectory()
        self.bin = os.path.join(self.dir.name, "herdr")
        self.log = os.path.join(self.dir.name, "calls.log")
        with open(self.bin, "w") as f:
            f.write(FAKE_HERDR)
        os.chmod(self.bin, os.stat(self.bin).st_mode | stat.S_IXUSR)
        open(self.log, "w").close()

    def env(self):
        return {"HERDR_BIN_PATH": self.bin, "FAKE_HERDR_LOG": self.log}

    def calls(self):
        with open(self.log) as f:
            return [line.rstrip("\n").split("\t") for line in f if line.strip()]

    def cleanup(self):
        self.dir.cleanup()
