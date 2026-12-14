# Proposal

## Why

A loop can only be watched on the site. There is no way to keep one or send it to someone: the page plays a list of separate images, and no file holds the animation.

## What Changes

- The loop player gets an **Export video** control. It builds a WebM video of the loop in the browser and downloads it.
- The video holds the frames the player has loaded when the export starts, oldest first. Its frame rate is the selected speed's (about 3.3 frames a second at normal speed), the lowest that reproduces the loop: one video frame per loop frame. The page's 3-second hold on the last frame is not in the video. Timing is approximate, not exact.
- The picture is the display images at their own size, with transparent areas on black. Nothing is drawn over the imagery: no caption, time or logo.
- The control appears only when the browser can encode WebM at the loop's size. Other browsers, and pages without JavaScript, see the player as it is today.
- **Browsers offer the encoder only on HTTPS or `localhost`.** The site is served as plain HTTP, so for now the export works when the site is opened on `localhost` and is absent when it is opened by another address. Serving the site over HTTPS is outside this change.
- The file is named after the product and the loop's last frame, such as `goes-19-full-disk-band-13-20261211T100020Z.webm`.
- The server does no encoding and gets no new route or setting. The loop page only gains the control's markup, one more static script and a file name stem in its embedded data.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `image-loops`: adds requirements for exporting a loop as a video (what the video contains, its timing and picture, when the control is offered, progress and failure, and the file name). No existing requirement changes.

## Impact

- **Code:** `src/sat_datasite/web/static/loop.js` (the export), a new `src/sat_datasite/web/static/webm.js` (a small WebM writer), `templates/loop.html`, `static/style.css`, and `web/app.py` (the file name stem in the loop data).
- **Dependencies:** none added. The export uses the browser's WebCodecs API; the WebM writer is written for this project, not vendored.
- **Server load:** none. The receiver host does no extra work for an export.
- **Tests:** pytest covers the page markup and data. The export itself has no automated test, like the rest of the player. It is checked by hand in Firefox, and with `ffprobe` and `ffmpeg` on the downloaded file.
- **Docs:** the loop rows of the README route table, and the layout table in `AGENTS.md`.
- **Out of scope:** HTTPS for the site, MP4 or GIF output, server-side encoding, captions, choosing a size or quality, and a smaller-size fallback for browsers that cannot encode at the loop's size.
