# herdr-image-viewer

[![Tests](https://github.com/y-masuoka/herdr-image-viewer/actions/workflows/tests.yml/badge.svg)](https://github.com/y-masuoka/herdr-image-viewer/actions/workflows/tests.yml)

English | [日本語](README.ja.md)

![Demo: a thumbnail grid opens next to the shell, then images are zoomed, switched and scrolled](docs/demo.gif)

An image viewer for [herdr](https://herdr.dev) panes, plus a Claude Code skill that teaches Claude how to show the images it creates to you.

- Shows a thumbnail grid in a narrow split pane on the right
- Click / Enter to zoom the pane to the whole tab, ←→ to move between images
- Tall screenshots can be scrolled and zoomed (↑↓ / wheel, +/-, `0` fit whole, `w` fit width)
- Click / Esc to go back to the grid, `q` to close
- Closing the pane the viewer was opened next to closes the viewer too

It uses the Kitty graphics protocol, so the outer terminal must support it (Ghostty, kitty, WezTerm, etc. — macOS Terminal.app does not).
Image conversion uses `sips`, so it is macOS only for now.

## Install

### 1. herdr plugin (the viewer)

```sh
herdr plugin install y-masuoka/herdr-image-viewer
```

If you install the Claude Code plugin below, Claude can use `herdr-img` automatically.
To use `herdr-img` from your own shell as well, put it on your PATH (optional):

```sh
ln -s "<install dir>/bin/herdr-img" ~/.local/bin/herdr-img
```

### 2. Claude Code plugin (the skill)

Run in Claude Code:

```
/plugin marketplace add y-masuoka/herdr-image-viewer
/plugin install herdr-image-viewer@herdr-image-viewer
```

This installs the `show-images` skill. When Claude creates a screenshot or other image, it will:

1. Show the image in the chat (so you can see it from the Claude mobile app)
2. When running inside herdr, also open the viewer in a neighboring pane

## Usage

```sh
herdr-img --split <dir>              # thumbnail grid of the images in a folder (split right)
herdr-img --split <image>            # open one image zoomed (←→ moves through the same folder)
herdr-img --split <a.png> <b.png>    # only the given images
herdr-img --down <dir>               # split below
herdr-img --last                     # reopen the last images
```

### Environment variables

| Variable | Description |
| --- | --- |
| `HERDR_IMG_PLACEMENT` | Default placement (`overlay` / `split`) |
| `HERDR_IMG_SPLIT_SHRINK` | How much to shrink the split pane in grid mode (default 0.2) |
| `HERDR_IMG_CROP=sips` | Crop the zoomed view with sips instead of Kitty source rectangles (for terminals where the view looks broken) |

## Development

```sh
herdr plugin link .                                        # use this checkout as the installed plugin
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```

The tests need no extra packages. They use a fake terminal and a fake `herdr` binary, so they never touch your running herdr session.

## License

MIT
