---
name: show-images
description: Show images (screenshots, generated charts, rendered pages) to the user. Use whenever you create or capture an image the user should look at — it puts the image in the chat (visible on mobile) and, inside herdr, opens a thumbnail/zoom viewer in a side pane.
---

# Show images to the user

The user may be working in a terminal (herdr), where Claude Code cannot display images.
They may also follow the session from the Claude mobile app, where images do appear in the chat.
So whenever you create an image the user should see, do both of the following.

## 1. Show it in the chat (always)

Open each image with the Read tool so it is displayed in the chat.
If there are several images, read every one of them.

## 2. Show it in a herdr pane (only when `HERDR_ENV=1`)

Open the viewer in a split pane on the right with `herdr-img` (it ships in this plugin's `bin/` and is on PATH).

- Several images: `herdr-img --split <dir or image1 image2 ...>` (opens a thumbnail grid)
- A single image: `herdr-img --split <image>` (opens it zoomed; ←→ moves through the other images in the same folder)

Rules:

- Pass absolute paths. Keep captured images together in one folder when possible and pass the folder.
- One viewer per tab. `herdr-img` closes any previous viewer in the same tab before opening a new one.
- The user closes the viewer with `q`. Do not wait for it to be closed.
- After opening it, tell the user in the chat which images you showed, with their absolute paths.
- If `herdr-img` fails (for example, the herdr plugin `image-viewer` is not installed), run
  `chafa -f kitty <image>` in a neighboring pane instead. If neither works, showing the images in the chat (step 1) is enough.
