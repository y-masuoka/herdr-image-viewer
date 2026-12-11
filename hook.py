#!/usr/bin/env python3
"""herdr event hook: keep viewer panes tied to the pane they were opened next to.

- pane.closed / pane.exited of an owner pane -> close its viewer pane
- pane.closed / pane.exited of a viewer pane -> forget it
- pane.moved -> follow the new pane id (herdr gives a moved pane a new id)
"""

import json
import os
import subprocess

import registry


def herdr(*args):
    try:
        subprocess.run([os.environ.get("HERDR_BIN_PATH", "herdr"), *args],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except Exception:
        pass


def pane_gone(pane_id):
    if not pane_id:
        return
    viewer = registry.read("owners", pane_id)
    if viewer:
        registry.remove("owners", pane_id)
        registry.forget_viewer(viewer)
        herdr("pane", "close", viewer)
    # the closed pane may itself be a viewer
    registry.forget_viewer(pane_id)


def pane_moved(old_id, new_id):
    if not old_id or not new_id or old_id == new_id:
        return
    viewer = registry.read("owners", old_id)
    if viewer:  # an owner moved
        registry.remove("owners", old_id)
        registry.write("owners", new_id, viewer)
    for kind in ("panes", "owners"):  # a viewer moved
        for key, v in registry.entries(kind):
            if v == old_id:
                registry.write(kind, key, new_id)


def handle(event, payload):
    data = (payload or {}).get("data") or {}
    if event in ("pane.closed", "pane.exited"):
        pane_gone(data.get("pane_id"))
    elif event == "pane.moved":
        pane_moved(data.get("previous_pane_id"), (data.get("pane") or {}).get("pane_id"))


def main():
    try:
        payload = json.loads(os.environ.get("HERDR_PLUGIN_EVENT_JSON") or "{}")
    except ValueError:
        return
    handle(os.environ.get("HERDR_PLUGIN_EVENT"), payload)


if __name__ == "__main__":
    main()
