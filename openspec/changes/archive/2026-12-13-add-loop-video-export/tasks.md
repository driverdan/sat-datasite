# Tasks

Tasks marked **(needs the user)** need a person at a desktop Firefox: nothing on this host can drive a browser through clicks and downloads. Prepare everything else first, then hand over a short list of steps.

Every server and browser started for a task runs under `timeout` and is stopped by PID afterwards. All scratch files go in the scratchpad, never the repo.

## 1. Spike: can Firefox encode it

- [x] 1.1 Build the spike in the scratchpad: 48 consecutive real Full Disk Band 13 display WebPs (2048 by 2048), copied out of the deployment's cache volume read-only or fetched from the running site; one EMWIN display image with an odd height; one 500 by 500 Mesoscale image; a small Python server that serves the page and images on `localhost` and writes anything POSTed to it into the scratchpad; and a page that runs the cases below and POSTs a JSON result plus the encoded chunks of each run. Verify by fetching the page and one image from the server with `curl`.
  - **Result:** built in the scratchpad (`spike/`): 48 consecutive Full Disk Band 13 displays (2026-12-13 04:00 to 2026-12-14 03:30 UTC, 2048 by 2048, about 140 kB each) fetched from the running site, the `USHZTHRT` EMWIN display (2048 by 1583) and a Mesoscale 1 composite. The Mesoscale image is a 2000 by 2000 composite, not 500 by 500 (only bands are 500 wide), and was black (night), so it tests a size and nothing else. `curl` got the page and an image with 200 and a POST with 204.
- [x] 1.2 Run the spike in headless Firefox with a throwaway profile, waiting for the result file under `timeout`. If headless produces no result, hand the URL to the user **(needs the user)**. The cases: `isConfigSupported()` for `vp09.00.50.08` and `vp8` at 2048 by 2048, 2048 by 1584 and 500 by 500; then, with the accepted codec and the configuration of design D4, the 48 Full Disk frames as a real export would send them (drawn on a black canvas, times from design D3, one frame at a time) at each of the three speeds, once with a keyframe every 12 frames and once with every frame a keyframe, at three candidate bits-per-pixel values. Verify by recording under this task: the codecs accepted per size, and per run the encode time, chunks out against frames in, total bytes and the sizes of the keyframes, the inter frames and the hold's repeats. If neither codec is accepted at 2048 by 2048, stop here and report: the design must be revisited (design Non-Goals).
  - **Result (headless Firefox 161, no user needed):** `vp09.00.50.08` and `vp8` are both accepted at 2048 by 2048, 2048 by 1584, 2000 by 2000 and 500 by 500. VP9 was used for every run. Chunks out equalled frames in for all 22 runs, with every chunk at its frame's time. The receiver stayed locked throughout.
  - **Keyframe every 12** (48 frames; 57, 67 and 52 video frames at normal, fast and slow): 9.5 to 11.3 s to encode. Total bytes at 0.05 / 0.1 / 0.2 bits per pixel: about 2.1 / 2.4 / 3.6 MB at each speed. Keyframes about 155 to 160 kB whatever the bitrate, inter frames about 29 / 35 / 63 kB, each repeat of the last frame 66 to 190 bytes.
  - **Every frame a keyframe:** 14.4 to 22.7 s, and 8.7 / 9.5 / 11.1 MB at slow / normal / fast whatever the bitrate (about 165 kB a frame, repeats included).
  - **The bitrate steers only the inter frames.** Keyframes ignore it.
  - **Odd height:** the 2048 by 1583 image encoded at 2048 by 1584 without error.
- [x] 1.3 Choose the two constants (design D4). Wrap each run's chunks in an IVF file with a short scratchpad script, decode a late keyframe and the inter frame just before the next keyframe to PNG with `ffmpeg`, and compare each with its display WebP flattened on black: the SSIM from `ffmpeg`, and full-size crops of cloud texture viewed side by side. Take the lowest bits-per-pixel value with no visible smearing, and the keyframe interval 12 unless a run dropped chunks or the inter frames drift visibly, in which case every frame is a keyframe. Verify by recording the two values, the reason, and the projected size of a 48-frame Full Disk export at each speed under this task. The user confirms the quality by eye in 5.2.
  - **Result:** bits per pixel per frame **0.4**, keyframe interval **12**. A second run added 0.4 and 0.8 at normal speed. PSNR against the source frame (luma, all 48 frames), with a keyframe every 12:

    | Bits per pixel | Size | Encode | Keyframes | Inter frames (mean / worst) |
    |---|---|---|---|---|
    | 0.05 | 2.1 MB | 9.6 s | 46.5 dB | 40.3 / 39.4 dB |
    | 0.1 | 2.4 MB | 9.5 s | 46.5 dB | 40.8 / 39.5 dB |
    | 0.2 | 3.6 MB | 10.5 s | 46.5 dB | 42.8 / 40.2 dB |
    | 0.4 | 5.7 MB | 12.8 s | 46.5 dB | 45.3 / 40.3 dB |
    | 0.8 | 7.5 MB | 14.3 s | 46.5 dB | 46.6 / 42.1 dB |
    | all keyframes | 9.5 MB | 19.0 s | 47.1 dB | |

  - **Reason:** in full-size crops of cloud texture, 0.1 smears fine texture and 0.2 is still visibly softer than the source; 0.4 is close to it. 0.8 buys little for a third more bytes. Inter frames showed no drift and no dropped chunks, so the interval stays 12.
  - **Projected 48-frame Full Disk export:** about 5.7 MB and 13 s at each speed (the bitrate scales with the frame rate, and the hold's repeats cost almost nothing).
  - **Deviation:** PSNR was used, not SSIM. My `ffmpeg` SSIM pipeline paired frames wrongly and its numbers were discarded.

## 2. WebM writer

- [x] 2.1 Add `src/sat_datasite/web/static/webm.js` (design D2): a classic script that sets one name on `globalThis`, a function taking the codec ID (`V_VP9` or `V_VP8`), pixel width and height, the frame duration in ms and a list of encoded chunks (bytes, time in ms, keyframe flag), and returning a `video/webm` `Blob` laid out as in D2: EBML header, then a Segment with SeekHead, Info (with Duration, MuxingApp, WritingApp), Tracks (with TrackUID and DefaultDuration), Cues before the first Cluster, and a Cluster starting at each keyframe. Start the file with a header comment in the style of `loop.js`. Verify with a scratchpad `node` script that loads the file and writes WebMs from two of the spike's chunk sets (one with a keyframe every 12, one all keyframes), and for each: `ffprobe -show_entries packet=pts_time,flags -show_entries format=duration -show_entries stream=codec_name,width,height,avg_frame_rate` lists every packet at `k * speed`, keyframes where they were given, the duration `frames * speed` and the frame rate `1000 / speed`; `ffmpeg -v error -i <file> -f null -` prints nothing; `ffmpeg -v error -ss <a time in the last cluster> -i <file> -frames:v 1 <png>` writes a frame that matches the source image for that time; and `mkvalidator` or `mkvinfo`, if installed, reports no error (note under this task which was used, or that neither is installed).
  - **Result:** `webm.js` muxed four spike chunk sets under `node` (keyframe every 12 at normal and fast speed, all keyframes at slow, and the 2048 by 1584 EMWIN case). For each, `ffprobe` listed every packet at `k * speed` with the keyframe flags as given, the duration `frames * speed` (17.1 s, 10.05 s, 31.2 s, 4.5 s) and the frame rate `1000 / speed` (10/3, 20/3, 5/3); the full `ffmpeg` decode printed nothing. `ffmpeg -ss 12.0` on the keyframe-every-12 file returned loop frame 40 (RMS difference 1.15 against its source, 5.7 to 5.8 against its neighbours).
  - **Deviation:** neither `mkvalidator` nor `mkvinfo` is installed. In their place a scratchpad Python script walked the element tree: SeekHead, Info, Tracks, Cues, then Clusters, in that order; every SeekHead position lands on the element it names; every CuePoint lands on a Cluster with the same time; `MuxingApp`, `WritingApp`, `TrackUID` and `DefaultDuration` are present.
- [x] 2.2 Link `webm.js` from `templates/loop.html` through `static_url()`, with `defer`, before `loop.js`. Add it to the static-asset checks in `tests/test_web.py` (the loop page test that asserts the `loop.js` script tag, and the list of names that must be linked and served). Verify `uv run pytest tests/test_web.py` passes.

## 3. Page data and markup

- [x] 3.1 In `web/app.py`, add `export_name` to the data `loop_page()` embeds (design D8), passed in by the two page routes: satellite slug, sector slug and key joined by `-` for GOES, `emwin-` and the key for EMWIN and LRIT. Leave the loop JSON API unchanged. Verify with new tests in `tests/test_web.py` that `#loop-data` holds `goes-19-full-disk-band-13` for the Band 13 loop and `emwin-radallak` for the `RADALLAK` loop, and that neither API loop response has the field.
- [x] 3.2 In `templates/loop.html`, add the **Export video** button (with `hidden` and an accessible name) and a `role="status"` line to `.loop-controls`; style both in `static/style.css` with the existing control rules. Verify with a pytest that the loop page has the button with `hidden` and the status line, and that the existing loop page tests still pass.

## 4. Export in the player

- [x] 4.1 In `loop.js`, add the availability check and the control's states (design D7): show the button in `begin()` when `VideoEncoder` exists and a codec is accepted at the last frame's `naturalWidth` by `naturalHeight` rounded up to even; one function that sets `disabled` from `frames.length < 2 || exporting`, called from `redraw()` and from the export, with the button left out of the list `redraw()` enables directly; a click handler that returns while an export is running. Verify by reading the diff against D7, and in headless Firefox with a throwaway profile against a scratch instance on `localhost` (5.1) that a screenshot of a loop page shows the button.
- [x] 4.2 In `loop.js`, add the export itself (design D3 to D6): the snapshot of frames and speed at the click; the second codec check at the snapshot's size; the black canvas with fit-and-center drawing; the encoder configured as in D4 with the two constants from 1.3; one frame at a time, waiting on `dequeue`; the last frame repeated `round(3000 / speed)` times; chunk times converted from microseconds; a chunk count that differs from the frame count treated as a failure; progress counted from chunks received; `Export failed` on any error, with the encoder closed and the button enabled again; and the download (anchor appended, clicked, removed, URL revoked after a delay) named from `export_name` and the last snapshot frame's `id`. Update the header comment of `loop.js`. Verify by reading the diff against D3 to D7; the behaviour is checked in group 5.
- [x] 4.3 Update `README.md`: the two loop page rows of the route table say the loop can be exported as a WebM video, in a browser that can encode one, when the page is opened over HTTPS or on `localhost`. Update `AGENTS.md`: the `loop.js` row of the layout table (the export, `webm.js`, the secure-context rule, that an entry's `width` and `height` are the source's, and that the check is by hand in Firefox plus `ffprobe`). Verify `uv run pytest tests/test_readme.py` passes.

## 5. Integration checks

- [x] 5.1 Run `uv run pytest`, `uv run pre-commit run --all-files` and `openspec validate add-loop-video-export --strict`; all pass. Then build the scratch instance for the checks below: a scratch data directory with a copied subset of real data (at least 49 Full Disk Band 13 scans, of which the newest is held back for 5.3; one transparent composite; one TPW; one EMWIN product with an odd display height), its own cache, `ingest --once`, and web on a spare port with its access log kept. Never the live deployment's cache. Verify the loop pages of each product return 200.
  - **Result:** `uv run pytest`, `uv run pre-commit run --all-files` and `openspec validate add-loop-video-export --strict` pass. The scratch instance is in the scratchpad (`inst/`): 50 Full Disk Band 13 scans (2026-12-13 02:30 to 2026-12-14 03:00 UTC, the newest held back until 5.3), 8 scans of the Clean Longwave IR (Transparent) composite, 6 TPW, 6 `USHZTHRT` (2048 by 1583 displays) and 6 `RADALLAK`. All 64 products and 12 EMWIN images are ready, and every loop page returns 200. `inst/start.sh` starts its web on `localhost:8011`.
- [x] 5.2 **(needs the user)** In Firefox on `localhost`, export a 48-frame Full Disk loop and one colorized product (TPW or a composite). Play both files in Firefox and in VLC and confirm by eye: the quality and the colors match the page, transparent and no-data areas are black, nothing is drawn over the imagery, the last frame shows for one interval like the others (there is no hold since 6.1), the video loops evenly when set to repeat, and seeking works. Also confirm the button and its status text look right in the controls row. The agent's own checks are recorded below; their frame counts and durations include the hold that 6.1 removed.
  - **User's check (2026-12-13):** the user reviewed an exported video from the deployed site and reported that everything is good.
  - **Done by the agent, in headless Firefox 161.** A test proxy added one script to the loop page to click the real button and hand back the file the page would download; `loop.js` and `webm.js` were served untouched. Every file decoded with no error, and the page fetched nothing during any anchored export (the browser's resource timing list was empty).

    | Loop | Frames | Speed | Video frames | Duration | Rate | Size | File | Export time |
    |---|---|---|---|---|---|---|---|---|
    | Full Disk Band 13 | 48 | normal | 57 | 17.1 s | 10/3 | 2048 by 2048 | 5.5 MB | 12.4 s |
    | Full Disk Band 13 | 48 | fast | 67 | 10.05 s | 20/3 | 2048 by 2048 | 5.7 MB | 13.1 s |
    | Full Disk Band 13 | 48 | slow | 52 | 31.2 s | 5/3 | 2048 by 2048 | 5.7 MB | 12.3 s |
    | Clean Longwave IR (Transparent) | 8 | normal | 17 | 5.1 s | 10/3 | 2048 by 2048 | 2.0 MB | 3.3 s |
    | TPW | 6 | normal | 15 | 4.5 s | 10/3 | 1086 by 1086 | 1.8 MB | 2.1 s |
    | `USHZTHRT` | 6 | normal | 15 | 4.5 s | 10/3 | 2048 by 1584 | 456 kB | 2.0 s |
    | `RADALLAK` | 6 | fast | 25 | 3.75 s | 20/3 | 600 by 550 | 158 kB | 0.8 s |

  - File names were as specified, for example `goes-19-full-disk-band-13-20261214T023020Z.webm` and `emwin-ushzthrt-20261213T204549Z-591740.webm`.
  - A decoded frame of the composite and of TPW has black where the source is transparent or has no data, and nothing drawn over it.
  - **Bug found and fixed here:** the 1583-high EMWIN image was drawn half a pixel down on the 1584 canvas, which blurred the picture and left the added row grey. Frames are now placed at whole pixels (design D5). After the fix the added row decodes to 0 to 21 of 255 (chroma bleed from the row above, which 4:2:0 cannot avoid) and the rest differs from the source by an RMS of about 2.
  - **Firefox playback** (a `<video>` element in headless Firefox): `video.duration` is 16.8 s for a 16.8 s file and 10.05 s for a 10.05 s file, playback ends at exactly that time, and the last 2.5 s take 2.6 s to play. Once the file is buffered the whole length is seekable and a seek to 12.1 s lands there.
  - **Access log:** the scratch web's log has no timestamps, so "no request during the export" rests on the browser's resource list, not on the log.
  - **Still needs the user:** a real click and download in a desktop Firefox, and the by-eye checks (quality against the page, the 3-second hold, seeking) in Firefox and VLC. The exported files above are in `inst/exports/` for a first look.
- [x] 5.3 **(needs the user)** Check the snapshot and failure scenarios, each with steps written out for the user:
  - **Failed frame:** delete one display derivative from the scratch cache, reload a 24-frame loop, export; the file has the frames of 23 images.
  - **Speed change, pause and step during an export:** start a 48-frame export at normal speed, then pick fast, pause and step; the player responds and the file has the normal speed's timing.
  - **Live update during an export:** open the live Full Disk loop, add the held-back scan to the scratch data and run `ingest --once`, click Export, then switch to another tab and back at once (which makes the page poll). The file ends at the old last frame, the page shows the new one, and the button stayed disabled until the download.
  - **Encoder error:** in the console, replace `VideoEncoder.prototype.encode` with a function that throws, then export; the page says `Export failed`, nothing downloads and the button is enabled.

  Verify each by `ffprobe` on the file where there is one, and by the user's report otherwise; note the results under this task.
  - **Result (done by the agent with the same headless setup; no user needed):**
    - **Failed frame:** with one display derivative deleted, a 24-frame loop loaded 23 frames and exported 32 video frames (22 + 10), 9.6 s.
    - **Speed change, pause and step during an export:** the player paused and stepped (`frame 2 of 48`), a second click on the button did nothing, and the file has 57 frames at 10/3: the normal speed's timing, not the fast one picked mid-export.
    - **Live update during an export:** the held-back scan was copied in and ingested with `ingest --once` after the page loaded; the export was clicked and a poll forced. The file is named for and ends at the old last frame (02:30:20), the page moved to 03:00:20, and the button was never enabled while the export ran. A second run with the loop paused, so that the update is applied at once, showed the page already on the new frame when the download happened, with the same result. (That run made the new image visible by flipping its row's status in the scratch database, not by a second ingest.)
    - **Encoder error:** with `VideoEncoder.prototype.encode` replaced by a function that throws, the status read `Export failed`, nothing was downloaded and the button was enabled again.
- [x] 5.4 **(needs the user)** Check the unavailable cases: a single-frame loop shows the button disabled; the scratch web bound to the host's LAN address and opened by that address over plain HTTP shows no button and plays the loop; with `dom.media.webcodecs.enabled` off in a throwaway profile the button never appears; with JavaScript off the page shows the last frame and no button. Note the results under this task.
  - **Result (done by the agent in headless Firefox; no user needed):**
    - **Single frame** (`frames=1`): the button is shown and disabled.
    - **LAN address over plain HTTP:** `isSecureContext` is false, `VideoEncoder` is undefined, the button stays hidden and the loop loads its frames.
    - **`dom.media.webcodecs.enabled` off:** no `VideoEncoder`, the button stays hidden, the loop loads.
    - **JavaScript off:** a screenshot shows the last frame, its time, the frame picker and the history link, and no button.

## 6. Remove the hold from the video

Asked for by the user after the first deploy. Results recorded in groups 1 to 5 predate this: their frame counts and durations include the hold's repeats.

- [x] 6.1 In `loop.js`, encode each snapshot frame once and drop the repeats of the last frame (design D3); update the comment. Update the spec's "Exported timing" requirement and scenarios, the proposal, design D3 and the `AGENTS.md` row. Verify with a headless export of the 48-frame Full Disk loop from the scratch instance at normal and fast speed: `ffprobe` shows 48 packets, durations of 14.4 s and 7.2 s, and frame rates of 10/3 and 20/3; the full `ffmpeg` decode prints nothing; `uv run pytest`, `uv run pre-commit run --all-files` and `openspec validate add-loop-video-export --strict` pass.

## 7. Fixes from the code review

- [x] 7.1 In `loop.js`, fit each frame inside the last frame's unpadded size, so an image odd on both sides is not stretched (design D5); drop the `order` alias; offer the export again after a live update while the button is hidden; return keyboard focus to the button after an export. Verify by reading the diff, and with a node calculation of the placement for 1583 by 1325, 899 by 599, 2048 by 1583 and 2048 by 2048 last frames (each drawn at its own size at 0,0).
  - **Result:** placement for last frames of 1583 by 1325, 899 by 599, 2048 by 1583 and 2048 by 2048 is the image at its own size at 0,0 on the even canvas; a 600 by 550 frame inside a 2048 by 1583 last frame is 1727 by 1583 at 160,0. A new EMWIN export differs from its source by an RMS under 2, and its added row decodes to at most 21 of 255.
- [x] 7.2 Split the status line (design D7): `role="status"` says `Exporting video`, `Video exported` or `Export failed`; a separate `aria-hidden` counter shows `17/48`. Remove the two CSS rules the review found redundant or harmful. Update the page test. Verify `uv run pytest tests/test_web.py` passes and a headless export reports the three status texts.
  - **Result:** headless exports report `Exporting video` then `Video exported`, and `Exporting video` then `Export failed` with the encoder stubbed to throw; the button was never enabled mid-export. The requirement was split in two ("Export progress and failure", "Accessible export") to stay under the length limit. Focus return and screen reader output were not exercised: no assistive technology or key events in the headless setup.
- [x] 7.3 State the colour matrix in the file (design D4, "Colour"): `loop.js` sets BT.601 in each VP9 keyframe header that says "unknown", and `webm.js` writes a matching `Colour` element. Verify that `ffprobe` on a new export of the colorized composite shows `color_space=bt470bg` and `color_range=tv` and that the file decodes with no error; that in headless Firefox the played video's green differs from the source image by about 1.5 levels on average, not 13; and that the element-tree walk still finds every SeekHead and Cue position correct.
  - **Result:** new exports of Band 13, the composite, TPW and `USHZTHRT` show `color_space=bt470bg`, `color_range=tv` and decode with no error; all four keyframes of the 48-frame file carry the BT.601 bits. In headless Firefox the played composite's green is 1.45 levels low on average over coloured pixels (13.18 before). SeekHead and Cue positions are correct in the files checked.
  - **Changed during the task:** the first attempt wrote only the container's `Colour` element from the encoder's `decoderConfig.colorSpace`. Firefox playback ignored the element, and the encoder reported `bt709` while converting with BT.601, so the fix moved to the VP9 keyframe header.
- [x] 7.4 Bring `design.md` and task 5.2 up to date with the measured constants and the removal of the hold. Verify `openspec validate add-loop-video-export --strict`, `uv run pytest` and `uv run pre-commit run --all-files` pass.
  - **Result:** `openspec validate --strict`, `uv run pytest` and `uv run pre-commit run --all-files` pass.

## Workflow follow-up

- After merge, restart the deployment (`docker compose up -d --build`, never `down -v`). No `.env` change is needed.
- The export is absent when the site is opened by an address other than `localhost` until the site is served over HTTPS; that is a separate change.
- Archive the change after review.
