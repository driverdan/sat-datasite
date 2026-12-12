# Design

## Context

See proposal.md for why. Requirements are in `specs/image-loops/spec.md`.

Current state that shapes this design:

- Every visible image already has an immutable `display.<mtime>.webp` (longest edge 2048) served with a one-year cache. Display sizes measured from the live cache on 2026-12-11: Full Disk False Color ~434 KB, Full Disk Band 13 ~143 KB, Meso Band 13 ~11 KB, Meso False Color ~283 KB, EMWIN radar ~50 KB.
- Frames arrive unevenly: GOES-19 Full Disk products about every 30 min, Meso about every 15 min in irregular pairs, radar about every 13 min, L2 hourly, SST/LST every 4 h. Reception gaps are normal.
- The site uses only htmx (2.0.4) for periodic refresh. There is no JS build step and no JS test setup.
- The existing frame-list APIs (`/api/{sat}/{sector}/products/{key}`, `/api/emwin/products/{key}`) page 48 at a time, newest first, filter by date only, and return different item shapes (`scan_time` vs `issued_time` + `id`).
- Route order matters: `/{sat}/{sector}/{key}/{ts}/` and `/emwin/{key}/{image_id}/` would otherwise capture `loop`. A malformed timestamp or ID gives 404 there.

## Goals / Non-Goals

**Goals:**

- One player for both sources, fed by one frame shape.
- No changes to ingest, workers, derivatives or schema. Web stays read-only.
- Playback stays smooth for the common cases (radar, Meso, Full Disk bands).

**Non-Goals:**

- No JS build tooling, framework or third-party player.
- No caching of loop JSON. Live responses change every few minutes, and the frames they list are already cached.
- No shared state between tabs, and no persistence of speed or frame count beyond the URL.

## Decisions

### 1. The browser builds loops from existing display derivatives

The browser preloads each frame's `display` URL and swaps them on a timer.

- **Why:** frames are already immutable and year-cached, so a repeat visit or a live loop that gains one frame costs one request. It adds nothing to the "only the main ingest process writes" and "ready means fully written" invariants.
- **Rejected:** server-rendered animated WebP/MP4/GIF. A live "last N" loop changes with every new frame, which doesn't fit versioning by source mtime. It also needs a new derivative kind, storage and invalidation when any frame changes.
- **Rejected:** thumbnails (400 px) as frames, which are too blurry when enlarged; and thumbnails first with a display upgrade, which adds player logic and makes frames visibly sharpen mid-loop.

### 2. Dedicated loop endpoints nested under products

`/api/{sat}/{sector}/products/{key}/loop` and `/api/emwin/products/{key}/loop` sit beside the existing product endpoints. Both return:

```json
{
  "product": {"key": "band-13", "name": "Band 13"},
  "frames": [
    {"id": "20261211T093020Z", "time": "2026-12-11T09:30:20Z",
     "label": "2026-12-11 09:30:20 UTC", "page_url": "...",
     "width": 5424, "height": 5424, "thumb": "/img/...", "display": "/img/..."}
  ]
}
```

- `id` is the natural key the URLs already use: the scan time slug, or the EMWIN image ID with its sequence number. `time` alone isn't unique for EMWIN (about 2% of images share a KWIN time). `label` is formatted by the server's `utc_label`, so the browser never formats times.
- `width`/`height` are the source dimensions stored in the index (e.g. 5424), not the display size. The player uses them only for the aspect ratio, to reserve the image box and avoid layout shift.
- **Why not extend the existing APIs:** they're paged newest-first lists with date filters, which is a different question. Adding `end`/`frames` there would mix two pagination models, and their item shapes differ by source.
- Nesting under `products/{key}` avoids new top-level path shapes. It can't collide with `/api/{sat}/{sector}/times/{ts}` (different literal segment) or with `/api/emwin/...` (registered first, as now).
- `frames` is validated with `Query(24, ge=1, le=48)`, so out-of-range values get FastAPI's 422, matching the existing `date` validation.

### 3. Frame queries: "at or before end, newest first, LIMIT N", reversed

Two new read functions in `db.py`:

- **GOES:** `products` JOIN `scans`, filtered on satellite, sector, key, `VISIBLE` and `s.start_time <= :end`, ordered `start_time DESC, p.id LIMIT :n`. `(sat, sector, key, ts)` names at most one product; the `p.id` tiebreak matches `list_product_images` and keeps the order deterministic regardless.
- **EMWIN:** `emwin_images` filtered on key and `EMWIN_VISIBLE`, with `(issued_time, seq) <= (:end_time, :end_seq)` as a row-value comparison, ordered `issued_time DESC, seq DESC LIMIT :n`. `seq` is a zero-padded 6-digit string, and `''` for LRIT, so string order is correct within one timestamp. The 10⁶ wrap only matters across days, where `issued_time` already orders. A same-second pair straddling the wrap would misorder, as it already does in `emwin_neighbor`; that is accepted.
- The web layer reverses the result so frames play oldest first.
- **Live:** `end` is omitted, which drops the bound.
- **Anchored:** the `end` image is first looked up with the existing `get_product` / `get_emwin_image`. A miss or a malformed value gives 404, so anchored loops always end exactly at a real image. A malformed `end` is 404 rather than the 422 used for a bad `date`, because `end` names an image, like the path timestamp on image pages, which also gives 404 when malformed.
- The existing indexes cover both queries: `scans_by_sector` + `products_by_key`, and `emwin_by_key (key, status, issued_time, seq)`.

### 4. Loop pages embed the initial frame list

The loop route renders `loop.html` with the frame list in `<script type="application/json" id="loop-data">`, plus the API URL for live polling. The block is written with Jinja's `|tojson`: autoescaping would break `JSON.parse`, and raw output would let a `</script>` in a product name end the block.

- **Why:** the player starts without an extra round trip. The server renders the last frame as a plain `<img>`, which is also the no-JS fallback (with its time and a history link). The player takes over that `<img>`.
- One template serves both sources. The route builds a source-neutral context: title, breadcrumbs, history URL, API URL, live/anchored flag and frames.
- Loop URLs are built in `web/urls.py` (`loop_url(row, end=None, frames=None)`, `emwin_loop_url(...)`), where `end` is the URL slug or image ID string. Default values are left out of the query string. The server also builds the live poll URL (including the current `frames`), and the player uses it unchanged, so no URL is assembled in JS.

### 5. Player: `static/loop.js`, plain JS, one module

- **Frame cache:** preloaded frames are kept in a map keyed by display URL, so a live update loads only frames it hasn't seen. A replaced image has a new `src_mtime_ns`, so it gets a new URL and is loaded as a new frame.
- **Preload:** at most 4 decodes run at a time, to avoid a CPU and memory spike. A `<progress>` shows frames settled out of the total. Frames that fail are dropped from playback. Play starts when all have settled, or paused on the last frame under `prefers-reduced-motion`.
- **Display:** chosen by the spike in task 5.1, which compares, on real 48-frame Full Disk loops in Firefox:
  - (a) one visible `<img>` whose `src` is swapped among preloaded URLs;
  - (b) all frames as stacked `<img>` elements, toggling which is visible;
  - (c) a `<canvas>` drawn from `createImageBitmap` results.

  The pass bar is no visible stutter at fast speed (150 ms/frame) after the first cycle, with the tab staying under about 1.5 GB. Plan for (b), the simplest that keeps decoded surfaces attached to the document. If none passes for Full Disk, reduce the decode size (e.g. `createImageBitmap` with `resizeWidth` at the player's on-screen size). This doesn't change the spec.
- **Timing:** one `setTimeout` chain, not `setInterval`, so per-frame delay and the end hold come from one place. Speeds: slow 600 ms, normal 300 ms, fast 150 ms per frame. The last frame is held 3000 ms. Speed is page state only and not put in the URL.
- **Controls:**
  - Buttons, an `<input type="range">` scrubber (`min=0 max=N-1 step=1`) and a speed `<select>`. Stepping or scrubbing pauses.
  - Every control has an accessible name. The scrubber's `aria-valuetext` is the shown frame's `label`.
  - The frame-time link is not an `aria-live` region, so playback is silent to screen readers.
- **Keyboard:**
  - The player container is focusable (`tabindex="0"`) and handles space, ← and →.
  - The handler ignores events whose target is a button, the range input or a select, because those controls already act on the key themselves. So space on a focused button clicks once, arrows on the scrubber move it (which steps and pauses through its own input handler), and arrows on the speed select change only speed.
  - On keys it does handle, it calls `preventDefault`, so space doesn't scroll the page.
- **Frame picker:**
  - A GET `<form>` with `<select name="frames">` and a submit button, like the date filter on the history page, so it works without JS. When anchored, `end` is a hidden field.
  - With JS, the select submits on change and the button is hidden.
  - The options are 12, 24 and 48, plus the current value when it's another valid count.
  - Submitting always puts `frames=` in the URL, even for 24. That's accepted: the URL is still valid, and only server-built links leave out defaults.
- **Derived text:** the count, span line ("N frames · first to last") and scrubber range are redrawn by the player whenever the active frame list changes: after preload drops failures, and after a live update. They come from the frames' `label`s.
- **Live polling:**
  - Every 60 s while `document.visibilityState === "visible"`, and immediately on `visibilitychange` to visible, fetch the server-built poll URL.
  - A failed fetch or a non-200 response is ignored until the next interval.
  - A change means the list of display URLs differs from the active list. That catches new, late-arriving, removed and re-versioned frames; comparing only the newest frame would miss the last three.
  - On a change, the frames not yet cached are preloaded into a pending list. Once loaded, the pending list applies:
    - while playing: at the next restart from frame 1;
    - while paused: at once. If the shown frame was the last, the new last frame is shown. Otherwise the shown frame's `id` is looked up in the new list and kept if present, or the new last frame is shown.
  - Cache entries no longer in the active or pending list are released.
- **Single frame:** controls are disabled and no timer runs. A live update that brings more frames enables the controls (it applies at once, because the loop is paused).

### 6. Entry links

- `product.html` and `emwin_product.html` get a "Live loop" link.
- `image.html` and `emwin_image.html` get a "Loop ending here" link, which uses `?end=` with the page's own timestamp or image ID.
- All of these go through `web/urls.py`.

## Risks / Trade-offs

- **[Memory and stutter on large frames]** Every Full Disk display is 2048², about 16 MB decoded as RGBA, so any 48-frame Full Disk loop is about 800 MB if all frames stay decoded, not only False Color. Browsers may discard decoded bitmaps that aren't attached to the document and re-decode on swap, which stutters at fast speed. A CSS size cap doesn't help frames decoded at intrinsic size. → The display strategy is chosen by a spike (task 5.1) before the player is written, with a pass bar (D5). Decodes are limited to 4 at a time. The fallback is decoding at on-screen size.
- **[First-load transfer]** About 20 MB for a 48-frame Full Disk False Color loop. Fine on the LAN. → Noted for the public-hosting TODO (CDN, a middle-size derivative).
- **[Gaps hidden by "last N"]** A loop can span an outage. → The span (first to last frame time) is always shown, and each frame shows its own time.
- **[No automated JS tests]** → Keep `loop.js` small, with no hidden state beyond playing, paused, loading and one pending list. Server-side behavior (routes, ordering, 404/422, embedded JSON, links, no-JS fallback) is covered by pytest. Player behavior is checked by hand in Firefox. Headless screenshots only confirm the initial render.
- **[Route shadowing]** If a loop route is registered after the `{ts}` or `{image_id}` routes, `loop` returns 404. → Register loop routes first, and add tests that open both loop pages.

## Migration Plan

- No schema or cache changes. Deploy by rebuilding and restarting the `web` container. `ingest` is unaffected.
- **Rollback:** redeploy the previous image. The only links that break are loop URLs someone saved.

## Open Questions

- The exact speed values (600/300/150 ms) and the 3 s hold may want tuning after watching real radar and Meso loops. Both are constants in `loop.js` and don't affect the spec.
