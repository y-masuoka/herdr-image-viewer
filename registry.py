"""Where the viewer panes are recorded, so they can be found and closed later.

    <root>/panes/<tab id>    -> viewer pane id   (one viewer per tab; herdr-img closes the old one)
    <root>/owners/<pane id>  -> viewer pane id   (the pane the viewer was opened next to)

The root is ~/.cache/herdr-image-viewer, or $HERDR_IMG_REGISTRY (used by the tests).
bin/herdr-img reads panes/<tab> directly, so keep that layout in sync with it.
"""

import os


def root():
    return os.environ.get("HERDR_IMG_REGISTRY") or os.path.expanduser("~/.cache/herdr-image-viewer")


def _path(kind, key):
    # pane / tab ids look like "w1:p1"; keep them as file names but never allow a path
    return os.path.join(root(), kind, key.replace("/", "_"))


def write(kind, key, viewer):
    try:
        os.makedirs(os.path.join(root(), kind), exist_ok=True)
        with open(_path(kind, key), "w") as f:
            f.write(viewer)
        return True
    except OSError:
        return False


def read(kind, key):
    try:
        with open(_path(kind, key)) as f:
            return f.read().strip() or None
    except OSError:
        return None


def remove(kind, key, only_if=None):
    """Remove an entry; with only_if, only when it still points at that viewer."""
    if only_if is not None and read(kind, key) != only_if:
        return
    try:
        os.remove(_path(kind, key))
    except OSError:
        pass


def entries(kind):
    d = os.path.join(root(), kind)
    try:
        names = os.listdir(d)
    except OSError:
        return []
    out = []
    for n in names:
        v = read(kind, n)
        if v:
            out.append((n, v))
    return out


def forget_viewer(viewer):
    """Drop every entry that points at this viewer pane."""
    for kind in ("panes", "owners"):
        for key, v in entries(kind):
            if v == viewer:
                remove(kind, key)
