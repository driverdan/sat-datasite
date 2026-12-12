# Tasks

## 1. Frame queries

- [x] 1.1 In `db.py`, add `loop_frames(conn, satellite, sector, key, *, end=None, limit)`. It returns visible images of one GOES product with `start_time <= end` (no bound when `end` is None), ordered `start_time DESC, p.id`, at most `limit` (design D3). Verify with `tests/test_db.py` cases seeded via `tests/dbseed.py`:
  - 30 band-13 images with `limit=24` return the 24 newest.
  - `end` at the 10th newest returns that image and the 23 before it.
  - Images of other products in the same scans are excluded, as are `pending`/`error` rows.
  - 5 images with `limit=24` return 5.
- [x] 1.2 In `db.py`, add `emwin_loop_frames(conn, key, *, end=None, limit)`, bounding by `(issued_time, seq) <= (end_time, end_seq)` and ordering `issued_time DESC, seq DESC` (design D3). Verify with `test_db.py` cases seeded via `dbseed`:
  - A same-time pair `002138`/`002141` with `end` at `002138` excludes `002141`; with no `end`, both are returned with `002141` first.
  - LRIT rows (`seq = ''`) are bounded and ordered correctly.
  - Non-visible rows are excluded.

## 2. Loop URLs and JSON API

- [x] 2.1 In `web/urls.py`, add the page builders `loop_url(row, end=None, frames=None)` and `emwin_loop_url(row, end=None, frames=None)`, and the API builders `loop_api_url(...)` / `emwin_loop_api_url(...)`. `end` is the URL slug or image ID string. The default `frames` (24) and a missing `end` are left out of the query string. Update the module docstring's URL map. Verify with new unit tests in `tests/test_urls.py`:
  - `/goes-19/full-disk/band-13/loop/`, `...?end=20261211T100020Z` and `...?frames=48`;
  - `/emwin/radallak/loop/?end=20261120T211529Z-002141`;
  - an LRIT `end` without a seq;
  - `frames=24` is omitted.
- [x] 2.2 In `web/app.py`, add the shared loop helpers (design D2–D3):
  - resolve `end`: malformed → 404; GOES via `ts_from_slug` + `db.get_product`, EMWIN via `parse_emwin_image_id` + `db.get_emwin_image`; not visible → 404;
  - fetch the frames and reverse them to oldest first;
  - map each to the common frame dict (`id`, `time`, `label` via `utc_label`, `page_url`, `width`, `height`, `thumb`, `display`).

  Validate `frames` with `Query(24, ge=1, le=48)`. Verify via the API tests in 2.3.
- [x] 2.3 Add `GET /api/{sat}/{sector}/products/{key}/loop` and `GET /api/emwin/products/{key}/loop`, with the EMWIN route registered among the existing `/api/emwin/` routes. Verify with `tests/test_web.py` cases:
  - **On the `client` fixture tree:**
    - Both endpoints return `product` and `frames`, and the frame dicts have identical key sets.
    - Live `radallak` has 3 frames, with IDs `…211529Z-002138`, `…211529Z-002141`, `…220000Z-002300` in that order. With `end=20261120T211529Z-002141` it has 2.
    - `frames=0` and `frames=49` give 422.
    - An unknown product gives 404, as do a malformed `end` (`end=yesterday`) and `end=20261211T102020Z` on band-13 (an error row).
  - **On a database seeded with `tests/dbseed.py`** (the fixture has only one visible image per GOES product): 30 band-13 images with `frames=12` and no `end` give the 12 newest, oldest first. With `end` at the 5th newest, it is the last frame.
- [x] 2.4 Add both API routes to the README routes table and to `ROUTE_EXAMPLES` in `tests/test_readme.py`. Verify that `uv run pytest tests/test_readme.py` passes.

## 3. Loop pages (server side)

- [x] 3.1 Add `GET /{sat}/{sector}/{key}/loop/` and `GET /emwin/{key}/loop/`, registered before `/{sat}/{sector}/{key}/{ts}/` and `/emwin/{key}/{image_id}/` and taking `end` and `frames` as in 2.2 (design D4). Both render one shared `loop.html` with a source-neutral context:
  - title, breadcrumbs and history URL;
  - live or anchored (with the end label);
  - the frames JSON in `<script type="application/json" id="loop-data">` via `|tojson`;
  - the server-built poll URL (live only).

  Verify with `test_web.py` cases:
  - Both pages give 200 on the fixture. Their embedded JSON parses and equals the API's `frames` for the same parameters.
  - An unknown product, `frames=500` and `end=yesterday` give 404/422/404.
  - `/goes-19/full-disk/band-13/loop/` is not handled as an image page.
  - A product display name containing `</script>` (seeded via `dbseed`) doesn't break the JSON block.
- [x] 3.2 In `loop.html`, render the no-JS fallback:
  - the last frame's display `<img>`, with `width`/`height` for its aspect ratio;
  - its label linked to its image page;
  - a link to the product history;
  - the span line ("N frames · first to last UTC");
  - a `live` or `ending <label>` marker.

  The player controls are rendered but hidden until `loop.js` reveals them. Include `<script src="/static/loop.js" defer>`. Verify with `test_web.py` assertions on the HTML for both modes: the newest frame's display URL, the history link, the span text and the marker.
- [x] 3.3 Add the frame picker (design D5): a GET `<form>` with `<select name="frames">` (12/24/48, plus the current value when it's another valid count) and a submit button, with `end` as a hidden field when anchored. Verify with `test_web.py` assertions:
  - `frames=48` selects 48;
  - `frames=30` adds and selects a 30 option;
  - the submit button is present;
  - the hidden `end` field is present only when anchored;
  - submitting the form's fields (`GET …/loop/?frames=12`) gives 200 with 12 frames on a seeded database.
- [x] 3.4 Add both page routes to the README routes table and `ROUTE_EXAMPLES`. Verify that `uv run pytest tests/test_readme.py` passes.

## 4. Entry links

- [x] 4.1 Add a "Live loop" link to `product.html` and `emwin_product.html`, and a "Loop ending here" link to `image.html` and `emwin_image.html`, all built via `web/urls.py` (design D6). Verify with `test_web.py` cases:
  - `/goes-19/full-disk/tpw/` links to `/goes-19/full-disk/tpw/loop/`;
  - `/emwin/radallak/20261120T211529Z-002141/` links to `/emwin/radallak/loop/?end=20261120T211529Z-002141`;
  - `/goes-19/full-disk/band-13/20261211T100020Z/` links to `/goes-19/full-disk/band-13/loop/?end=20261211T100020Z`.

## 5. Player

- [x] 5.1 **Spike: choose the display strategy before writing the player** (design D5, Risks). Make a throwaway HTML page in the session scratchpad, not in the repo. It loads the display URLs of the newest 48 G19 Full Disk ABI False Color images and 48 radar images from the running deployment, read-only, and plays them at 150 ms per frame, with at most 4 decodes at a time. Compare (a) `src` swap on one `<img>`, (b) stacked `<img>` elements toggling visibility, and (c) canvas from `createImageBitmap`, in Firefox. Pass bar: no visible stutter after the first cycle, and the tab under about 1.5 GB (`about:memory` / `about:processes`). If none passes for Full Disk, retry the best one decoding at on-screen size. Verify by recording each strategy's result and the choice in this task's notes, and by updating design D5 if the choice isn't (b).
  - Notes (2026-12-11):
    - Method: headless Firefox 161, driven over WebDriver BiDi from Node with a throwaway profile. Frames are the 48 newest G19 Full Disk ABI False Color displays (2048²) and 48 `RADNTHES` displays, from the running deployment on :8000. Decodes were limited to 4 at a time, the stage was 1000×1000 CSS px, and playback ran 3 cycles at 150 ms/frame with the first cycle not counted.
    - "Stutter" was measured as `requestAnimationFrame` intervals over 50 ms during playback, plus the `decode()` wait after each swap. Memory was the peak RSS summed over the Firefox process tree, against a 495 MB empty-page baseline.
    - Results:
      - Radar: (a) 0 long frames, 653 MB; (b) 0, 692 MB; (c) 0, 673 MB.
      - Full Disk: (a) **25 long frames, worst 100 ms**, 723 MB; (b) 0, worst 17 ms, 693 MB; (c) 0, worst 18 ms, 666 MB. Load times were 1.0 s, 1.2 s and 1.5 s.
      - `decode()` waits stayed at 0–2 ms for all three, so only the animation-frame measure caught (a)'s jank.
    - Choice: **(b) stacked `<img>` elements, toggling opacity**, as planned in design D5. It is smooth and the simplest, and decoding at on-screen size wasn't needed.
    - The tab stayed far below the 1.5 GB bar: about 200 MB above baseline.
    - Limit: this is a headless measurement, not a check by eye. Task 5.4 is the visual check.
- [x] 5.2 Write `static/loop.js` with the chosen strategy (design D5):
  - read `#loop-data`;
  - keep a display-URL-keyed frame cache;
  - preload with 4 concurrent decodes, showing progress in a `<progress>` element and dropping frames that fail;
  - play with a `setTimeout` chain at 600/300/150 ms per frame, holding the last frame 3000 ms;
  - controls: play/pause, first/prev/next/last, a range scrubber with `aria-valuetext` and a speed select, all with accessible names; stepping or scrubbing pauses;
  - keys on the focusable player container, ignoring events from buttons, the range input and selects, with `preventDefault` on handled keys;
  - update the frame label link and "frame k of N" on every frame, with no `aria-live`;
  - redraw count, span and scrubber range whenever the frame list changes;
  - start paused on the last frame under `prefers-reduced-motion`;
  - with one frame, disable the controls and run no timer;
  - the frame picker submits on change and hides its button.

  Add player styles to `style.css`. Verify by hand in Firefox against the dev server, on a `dbseed`-seeded index or a copy of real data:
  - every control and key, including space on a focused button (one step only) and arrows on the speed select (speed only);
  - the end hold;
  - the reduced-motion start (`ui.prefersReducedMotion=1` in a throwaway profile);
  - a single-frame product;
  - a frame whose display URL 404s is dropped and the span updates.
  - Notes (2026-12-11): verified with a scripted suite in headless Firefox 161, not by hand. The suite sends real key input over WebDriver BiDi `input.performActions` and runs against the dev server on a scratch index seeded with real WebP frames. 26/26 checks pass. They cover:
    - load and play;
    - the span;
    - the ~3 s end hold (measured 2.8–3.6 s);
    - fast speed at ~150 ms/frame;
    - each button, and the frame link and `aria-valuetext` following the frame;
    - Space on a focused button and an arrow on the speed select leaving the player alone;
    - the arrows and Space on the player (no page scroll);
    - the scrubber;
    - the picker submitting on change with its button hidden;
    - a frame with a missing display file dropped, with count and scrubber updated;
    - a single-frame product with disabled controls;
    - reduced motion (`ui.prefersReducedMotion=1`) starting paused on the last frame.
  - Limit: headless Firefox's window never has focus, so it never natively activates a focused button on Space or Enter (a plain test page behaves the same). That a focused button clicks exactly once is ordinary browser behavior, and the player's handler ignores keys on controls (checked). It still needs a look in a real window.
- [x] 5.3 Add live polling to `loop.js` (design D5):
  - poll the server-built URL every 60 s while visible, and at once on becoming visible;
  - ignore failures;
  - detect a change by comparing display-URL lists, and preload only uncached frames into a pending list;
  - apply at the next restart while playing, or at once while paused (keep the shown `id`, or follow the last frame);
  - release unused cache entries.

  Verify by hand against the dev server with a seeded index:
  - add a newer frame while playing: it appears after the cycle with no mid-loop jump, and the count stays N;
  - add one while paused on the last frame: it shows at once;
  - add one while paused mid-loop: the same image stays shown;
  - add a frame older than the newest but within N: it joins in order;
  - a live single-frame loop gaining a frame enables its controls;
  - the network log shows no polls while the tab is hidden, a poll on return, and none for an anchored loop;
  - stop the server: playback continues, and polling resumes when it's back.
  - Notes (2026-12-11): verified in the same scripted suite. Polls were triggered by dispatching `visibilitychange`, and new rows were seeded between polls. All of these pass:
    - paused on last: the new image shows at once, the count stays 8 and the oldest is dropped;
    - paused mid-loop: the same image stays shown;
    - playing: no change mid-cycle, then the update applies at the restart from frame 1;
    - an older image within N joins in time order;
    - with `fetch` rejecting, playback continues;
    - no fetch while `visibilityState` is hidden, and one on becoming visible;
    - a live single-frame loop gaining a frame enables its controls and stays paused;
    - an anchored loop never fetches.
  - Not exercised: the 60 s `setInterval` itself, which only calls the same `poll()`. Stopping the real server was replaced by a rejecting `fetch`.
- [x] 5.4 Check the finished player on real data, read-only: a 48-frame G19 Full Disk ABI False Color loop and a 48-frame radar loop at fast speed in Firefox. Verify that both meet the 5.1 pass bar, and record the observations in this task's notes.

## 6. Docs and integration

  - Notes (2026-12-11): ran the finished player on the dev server against a read-only copy of the live index and the 96 display frames, copied out of the `web` container with `docker cp` / `tar` (no writes to the data or cache). Measured in headless Firefox 161 at fast speed, over two cycles after the first:
    - G19 Full Disk ABI False Color, 48 frames (2026-12-10 20:30 to 2026-12-11 22:00 UTC, a 25.5 h span): loaded in 1.2 s, 0 animation frames over 50 ms (worst 18 ms), peak RSS 683 MB.
    - `RADNTHES`, 48 frames (11:45 to 22:15 UTC): loaded in 0.5 s, 0 long frames (worst 18 ms), 669 MB.
    - Both meet the 5.1 bar. Screenshots show the header, live marker, span and frame rendering correctly. The receiver stayed locked (BER ~0.02–0.03).
    - Observation: at a 1300×1500 window the controls sit below the fold, because the stage uses the image page's 85vh cap.
    - Limit: this is measured, not watched. A by-eye look in a real window remains.
- [x] 6.1 Update `TODO.md`: tick "Animations and loops" under "Viewer features left out of v1", and in the EMWIN radar item, mark loops done while the regional switcher stays open. Mention the load cost of large loops under "Public hosting". Verify by reading the diff.
- [x] 6.2 Add a short note to AGENTS.md's layout table for `static/loop.js` and the loop routes' registration order. Verify by reading the diff.
- [x] 6.3 Run `uv run pytest` and `openspec validate add-image-loops --strict`. Verify that both pass. Render one GOES and one EMWIN loop page with headless Firefox (`--screenshot`, throwaway profile) to confirm the initial frame and controls render.

## Workflow follow-up

- Archive the change once implementation is reviewed, then verify that `openspec/specs/image-loops/spec.md` exists with its Purpose.
