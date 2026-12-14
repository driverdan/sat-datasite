# Design

## Context

See `proposal.md` for the motivation and `specs/image-loops/spec.md` for the requirements.

What the player gives us to work with (`src/sat_datasite/web/static/loop.js`):

- `frames` is the active list, oldest first. Each entry has its decoded `<img>` (`el`) and its `id` (the time slug or EMWIN image ID). Failed frames are already left out.
- **An entry's `width` and `height` are the source's,** 5424 for Full Disk. The display image's size is only on the element: `el.naturalWidth` and `el.naturalHeight`.
- Playback shows each frame for `Number(speed.value)` ms (150, 300 or 600) and the last one for `HOLD_MS` (3000) in place of that interval. A loop of `n` frames lasts `(n - 1) * speed + 3000` ms.
- The stage is black (`.loop-stage { background: #000 }`) and fits each image inside the last frame's aspect ratio (`object-fit: contain`). So black behind transparent pixels is what the page already shows.
- `redraw()` sets `disabled` on every control and runs on each live update.
- Display images are same-origin WebPs with the longest edge at most `SATDS_DISPLAY_SIZE`, 2048 by default, for imagery and EMWIN alike. Sizes that occur: 2048 by 2048 (Full Disk), 500 by 500 (Mesoscale), about 2048 by 1583 (EMWIN) and about 2048 by 1325 (LRIT). Odd heights are common.
- The repo has no JS build step, no JS tests and one vendored script (htmx). Static files are linked through `urls.static_url()`.

Two facts about the browser:

- **`VideoEncoder` exists only in secure contexts:** HTTPS or `localhost`. The site is plain HTTP. For now the export is expected to be used on `localhost`; opened by another address, the page has no encoder and shows no control.
- Desktop Firefox has had `VideoEncoder` since version 130; this host has 161. Firefox for Android has none.

Measured in the first task group (results in `tasks.md`): Firefox 161 on this host encodes VP9 at every size above without dropping a frame, and a 48-frame Full Disk loop takes about 13 s and 5.5 MB.

## Goals / Non-Goals

**Goals:**

- A WebM file that plays in browsers and common desktop players, seeks properly and reports its duration.
- A small file with as few encoded frames as a constant frame rate allows.
- No work on the server, which shares its host with the live receiver.
- No new dependency and no build step.

**Non-Goals:**

- Exact timing. The video is approximately the loop.
- HTTPS for the site.
- A smaller-size fallback when the browser cannot encode at the loop's size. The control is then not offered. If the first task group shows Firefox is in that group at 2048 by 2048, stop and revisit this design before building anything.
- Cancelling an export in progress. It is at most 48 encodes.
- Audio, captions, a choice of quality or size.

## Decisions

### D1. Encode with WebCodecs `VideoEncoder`, not `MediaRecorder`

`VideoEncoder` takes frames with timestamps we set and runs faster than real time. `MediaRecorder` on a canvas stream needs almost no code, but it records in real time (a 31-second loop takes 31 seconds), takes its timing from the wall clock (a background tab throttles it) and usually writes a file with no duration and poor seeking.

The cost of `VideoEncoder` is that it produces bare encoded frames, so we need a container writer (D2).

### D2. A hand-written WebM writer in its own file, `static/webm.js`

A video-only WebM with one track is small. I expect about 200 lines. The layout, in file order:

```
 EBML header
 Segment
   SeekHead      -> Info, Tracks, Cues
   Info          TimestampScale (1 ms), Duration, MuxingApp, WritingApp
   Tracks        one TrackEntry: TrackNumber, TrackUID, TrackType (video),
                 CodecID, DefaultDuration, Video { PixelWidth, PixelHeight, Colour }
   Cues          one CuePoint per keyframe -> its Cluster
   Cluster ...   one per keyframe; SimpleBlocks for it and the frames after it
```

- **Built in memory, written once.** All encoded chunks are collected, then the file is laid out with known sizes. That lets Info carry the real duration and puts Cues before the first Cluster, with a SeekHead in front, which is what Matroska asks for in a seekable file. Cue positions are written at a fixed width, so the size of Cues is known before the Clusters are placed.
- **A Cluster starts at each keyframe.** A SimpleBlock's time is a signed 16-bit offset from its cluster, about 32 seconds at a 1 ms timescale, and the longest video is 48 × 600 ms = 28.8 seconds. With a keyframe every 12 frames (D4) a cluster spans at most 12 × 600 ms = 7.2 seconds.
- **`MuxingApp`, `WritingApp` and `TrackUID` are mandatory** and easy to forget, because lenient readers accept a file without them.
- **The file states its colour matrix twice:** in the VP9 keyframe headers, which `loop.js` sets (below), and in the Video element's `Colour`, which the writer takes as an argument. Players differ on which they read.
- **Times.** `VideoEncoder` gives chunk times in microseconds. The writer takes milliseconds; the export converts once.
- **Its own file,** separate from `loop.js`, because it is pure (encoded bytes in, a `Blob` out) and knows nothing about the player. It is a classic script that sets one name on `globalThis`, so `node` can load it for a check, and is loaded with `defer` before `loop.js` through `static_url()`.

Alternative: vendor a muxer library. Rejected: it adds a second vendored script and a licence notice for a job this narrow.

### D3. A constant frame rate of one frame per speed interval, with no hold

The frame rate is `1000 / speed`: 6.7, 3.3 or 1.7 frames a second. Each loop frame is encoded once; video frame `k` has the time `k * speed` ms. A loop of `n` frames gives `n` video frames, at most 48, and a duration of `n * speed` ms.

```
 normal speed, n = 24:   24 frames, 7.2 s
 loop frame:   0    1    2   ...  22   23
 time (ms):    0   300  600      6600 6900    end 7200
```

The track's `DefaultDuration` is `speed`, so every frame, the last included, has a stated length.

**The page's 3-second hold on the last frame is not in the video.** The first version repeated the last frame to fill it (20, 10 or 5 times). It was removed at the user's request after trying the export: the file then loops evenly in a player set to repeat. Playback on the page keeps its hold.

Alternative: one timestamp per loop frame with no frame rate. Rejected: a service that re-encodes may not accept uneven timing, and it gains nothing now that there is no hold.

### D4. VP9 first, VP8 second; a keyframe every 12 frames

The encoder configuration:

| Field | Value |
|---|---|
| `codec` | the first of `vp09.00.50.08` and `vp8` that `isConfigSupported()` accepts at the canvas size |
| `width`, `height` | the canvas size (D5) |
| `framerate` | `1000 / speed` |
| `bitrate` | bits per pixel per frame × width × height × `framerate` |
| `latencyMode` | `"quality"` |

- `vp09.00.50.08` is VP9 profile 0, level 5.0, 8-bit. Level 5.0 is needed because 2048 by 2048 is over level 4's picture size.
- **`framerate` must be set.** A rate controller budgets each frame from `bitrate / framerate`. Left at a default of 30, each frame would get about a tenth of the intended bits at 3.3 frames a second.
- **`latencyMode: "quality"`** because a realtime encoder may drop frames. The export counts chunks: fewer chunks out than frames in is a failure, not a shorter video.
- **A keyframe every 12 video frames** (`encode(frame, { keyFrame: true })`), inter frames between. Consecutive scans of one sector have fixed geometry and slowly moving cloud, which inter frames compress well. A player seeks to the keyframe before the time asked for and decodes forward, at most 11 frames.
- Bits per pixel per frame and the keyframe interval are two constants at the top of the export: **0.4** and **12**, set in the first task group from 48 real consecutive frames (the table is in `tasks.md`).

Alternative: every frame a keyframe. Simpler (one Cluster and one Cue per frame) but several times larger by my estimate. It stays as the fallback if the spike finds inter frames unusable in Firefox, for example dropped chunks or visible drift between keyframes.

**Colour.** Firefox converts the canvas to YUV with the BT.601 matrix but leaves the VP9 header's colour space as "unknown". A player then guesses, usually BT.709 for a picture this large, and hues shift. Measured in Firefox 161 on a colorized composite, comparing the played video with its source image: green is 13 levels low on average over the coloured pixels with the header unknown or set to BT.709, and 1.5 low with it set to BT.601.

- So for each VP9 keyframe whose header says "unknown", the export sets the three colour-space bits to BT.601 before the chunk goes to the writer. A header that already names a matrix is left alone. VP8 is BT.601 by definition.
- Two things that do not work in Firefox: its playback ignores the container's `Colour` element (the file still carries one, for other players), and the encoder's own `decoderConfig.colorSpace` says `bt709`, which is not what it does.
- "Unknown means BT.601" is measured in Firefox only. Another browser's encoder that also says nothing but converts with BT.709 would get the wrong label.

Not used: `bitrateMode: "quantizer"`. One report says Firefox accepts it and ignores the per-frame value.

### D5. Draw each frame onto one black canvas

One canvas with an opaque 2D context. Its size is the last frame's `el.naturalWidth` by `el.naturalHeight`, each rounded up to even; the extra row or column stays black. VP9 accepts odd sizes, but some players show them badly.

For each video frame: fill black, draw the image fitted inside the last frame's own (unpadded) size and centered in it, at whole-pixel positions, make a `VideoFrame` from the canvas with its time in microseconds, encode it, close it.

- Frames are fed one at a time: after each `encode()`, wait for the encoder's queue to drain (`dequeue` event) before drawing the next. The encoder may still hold a few frames it is working on. A decoded 2048 by 2048 frame is about 17 MB, so queuing them all would hold about 800 MB.
- **Whole pixels only.** An image 1583 high on a 1584 canvas would otherwise sit half a pixel down, which blurs the whole picture and leaves the added row grey. Fitting inside the unpadded size matters too: fitted to the padded canvas, an image odd on both sides would be stretched by a pixel. A frame the size of the last one is drawn untouched at the top left, so the added row or column is the last one.
- The images are same-origin, so the canvas is never tainted.

### D6. The export works on a snapshot

At the click, the export copies the `frames` array and reads the speed. From then on it never looks at the player's state, so pausing, stepping, a speed change or a live update cannot affect the video. The copied entries keep their `<img>` elements alive even if a live update removes them from the stage.

Leaving the page during an export abandons it; nothing is downloaded and nothing needs cleaning up.

### D7. The control and its states

A button, **Export video**, in `.loop-controls`, with the `hidden` attribute in the template, and a status line next to it (`role="status"`, so it is announced politely and takes no focus).

- **Shown** by `loop.js` once frames are loaded (in `begin()`, and again after a live update while it is still hidden), if `VideoEncoder` exists and `isConfigSupported()` accepts a codec at the last frame's size. Without a secure context there is no `VideoEncoder`, so the button stays hidden.
- **Disabled** when `frames.length < 2` or an export is running. One function computes this, and both `redraw()` and the export call it. `redraw()` must not put the button in the list it enables directly: a live update during an export would then enable it. The click handler also returns at once while an export is running.
- **At the click** the codec check runs again at the snapshot's size, since a live loop's last frame may have changed size since `begin()`. No accepted codec is a failure.
- **Status line** (`role="status"`): `Exporting video`, then `Video exported` or `Export failed`. Three announcements for a screen reader, not one per frame.
- **Counter:** `17/48` next to it while running, counted from encoded chunks received, not frames submitted. It is `aria-hidden`, like the frame time during playback.
- **Focus:** disabling the button drops keyboard focus, so the export gives it back at the end if nothing else took it.
- **Download:** an object URL on an `<a download>` appended to the document, clicked, then removed, with the URL revoked after a delay. Revoking at once can cancel the download.

### D8. The server supplies the file name stem

`loop_page()` adds `export_name` to the data it embeds in `#loop-data`: `goes-19-full-disk-band-13` for a GOES product, `emwin-radallak` for an EMWIN or LRIT one, built from the same slugs and key the page's URL uses. `loop.js` appends `-`, the last exported frame's `id` and `.webm`.

Alternative: derive the stem from `location.pathname` in the script. Rejected: it makes the script parse URLs, and pytest can check a server-built value.

The loop JSON API is not changed; `export_name` is page data only.

## Risks / Trade-offs

- **The export is absent when the site is opened by LAN address** (secure contexts) → Accepted for now; the README says so. Fixing it means HTTPS, a separate change.
- **Firefox may refuse VP9 and VP8 at 2048 by 2048** → The first task tests exactly this before any other work. If it fails, stop and revisit (see Non-Goals).
- **Inter frames misbehave in Firefox's encoder** (dropped chunks, rate control that ignores `framerate`) → The spike encodes real consecutive frames both ways and records per-frame sizes; all-keyframe is the fallback (D4).
- **Firefox reports a different duration than the file states** → Task 5.2 records `video.duration` and where playback ends. With a constant rate and `DefaultDuration` the two should agree.
- **A very low frame rate plays badly somewhere** (1.7 to 6.7 frames a second) → Accepted. It is constant, which is the part re-encoders care about.
- **Phones:** Firefox for Android has no encoder, so no control. Elsewhere `isConfigSupported()` decides, and a later failure shows `Export failed`.
- **No automated test of the export** → pytest covers the markup and the embedded data. The rest is checked by hand in Firefox and by `ffprobe`, a full `ffmpeg` decode and a seek on a downloaded file.
- **A hand-written container has a bug a lenient player hides** → The writer's check reads packet times, keyframe flags and duration with `ffprobe`, seeks to a late frame with `ffmpeg -ss`, and runs `mkvalidator` or `mkvinfo` if the host has one. The file is also opened in VLC.
