# Proposal

## Why

The viewer shows one image at a time. Weather is motion: a storm developing, clouds advecting, radar echoes moving. To see it now, you click "older"/"newer" one frame at a time. Animation and loops are open in `TODO.md` for both the GOES viewer and EMWIN radar.

Every frame a loop needs already exists as an immutable, year-cached WebP display derivative. Loops can be built entirely in the browser from those frames, with no new derivatives, no ingest or worker changes and no migration.

## What Changes

- **A loop page for every product,** GOES (bands, composites, derived) and EMWIN/LRIT alike:
  - `/{sat}/{sector}/{key}/loop/` and `/emwin/{key}/loop/`.
  - A loop is **the last N visible frames** of one product, played oldest to newest. There are no time-period windows.
  - **Live** without `?end=`: the loop ends at the newest frame and checks about once a minute while the page is visible. When the product's last N frames have changed, the loop becomes the new set: at the next restart while playing, or at once while paused.
  - **Anchored** with `?end=<ts>` (GOES) or `?end=<image id>` (EMWIN): the loop ends at that frame and never changes.
  - **Frame count** from `?frames=`, default 24, at most 48. The page has a 12 / 24 / 48 picker, which also works without JavaScript.
- **One shared browser player** (`static/loop.js`, plain JS, no dependencies):
  - preloads every frame's display derivative behind a "loading k/N" progress bar, then plays;
  - holds the last frame about 3 s before starting again;
  - standard controls: play/pause, first/previous/next/last frame, a scrubber with one tick per frame, and a slow/normal/fast speed picker;
  - keyboard: space toggles play, arrow keys step; controls have accessible names;
  - shows the current frame's UTC time (linked to its image page) and the span the loop covers, so gaps in reception are visible;
  - starts paused on the newest frame when the visitor prefers reduced motion.
  - Without JavaScript, the page shows the last frame and a link to the product's history.
- **JSON frame lists in one shape for both sources** (each frame has an ID, time, label, page URL and image URLs): `/api/{sat}/{sector}/products/{key}/loop` and `/api/emwin/products/{key}/loop`, with the same `end` and `frames` parameters. Frames come oldest first.
- **Entry points:**
  - each product history page (GOES and EMWIN) links to its live loop;
  - each image page (GOES and EMWIN) links to "loop ending here".

## Capabilities

### New Capabilities

- `image-loops`: playing a product's recent images as an animation, for both GOES imagery and EMWIN/LRIT images. Covers the loop pages and their URLs, frame selection (last N, live or anchored), the loop JSON API, player behavior and controls, and the links into loops from history and image pages.

### Modified Capabilities

None. History and image pages gain links, but their existing requirements don't change. The new links are specified in `image-loops`.

## Impact

- **Code:**
  - `db.py`: two read queries, "last N visible frames of a product at or before a time", for `products` and `emwin_images`. Existing indexes cover them. No migration.
  - `web/app.py`: two loop pages and two loop API routes, registered before the `{ts}` / `{id}` routes they would otherwise collide with.
  - `web/urls.py`: loop URL builders.
  - New template `loop.html` and new `static/loop.js`; style additions in `style.css`; links in `product.html`, `image.html`, `emwin_product.html` and `emwin_image.html`.
- **Docs:** the README routes table and `ROUTE_EXAMPLES` gain the four routes. `TODO.md` marks animations and loops done; the radar switcher stays open.
- **Data and load:** no new files on disk. A 48-frame Full Disk False Color loop transfers about 20 MB the first time it's opened; that's fine on the LAN and is noted for the public-hosting work in the TODO. Radar and Meso loops are a few MB at most.
- **Out of scope:** time-period windows, server-rendered animations (GIF/MP4/animated WebP), a size between thumbnail and display, rock mode, an adjustable end hold, and the regional radar switcher.
