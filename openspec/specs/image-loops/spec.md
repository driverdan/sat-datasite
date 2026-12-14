# image-loops Specification

## Purpose
Plays a product's most recent images as an animated loop in the browser, for GOES imagery (bands, composites, derived products) and for EMWIN and LRIT images, so visitors can see weather move instead of stepping through single frames.

## Requirements

### Requirement: Loop pages
The system SHALL serve a loop page for each product with visible images: `/{sat}/{sector}/{key}/loop/` for GOES products and `/emwin/{key}/loop/` for EMWIN and LRIT products. A product with no visible images, or an unknown satellite or sector, SHALL return 404. A loop page path SHALL never be taken for an image page.

#### Scenario: GOES loop page
- **WHEN** a visitor opens `/goes-19/full-disk/band-13/loop/` and Band 13 has visible images
- **THEN** the page loads with a loop of GOES-19 Full Disk Band 13

#### Scenario: EMWIN loop page
- **WHEN** a visitor opens `/emwin/radallak/loop/` and `RADALLAK` has visible images
- **THEN** the page loads with a loop of that radar product

#### Scenario: Unknown product
- **WHEN** a visitor opens the loop page of a product with no visible images
- **THEN** the response is 404

### Requirement: Loop frames are the last N images
A loop SHALL consist of the product's most recent N visible images at or before the loop's end, ordered oldest to newest. Images of other products SHALL NOT be included. For EMWIN, images sharing a timestamp SHALL be separate frames, ordered by sequence number. When fewer than N images exist, the loop SHALL hold all of them.

#### Scenario: Frames skip other products' scans
- **WHEN** a TPW loop of 3 frames is requested and TPW exists at 12:50, 14:00 and 15:00, with ACHA-only scans in between
- **THEN** the frames are TPW at 12:50, 14:00 and 15:00, in that order

#### Scenario: Fewer images than requested
- **WHEN** a loop of 24 frames is requested for a product with 5 visible images
- **THEN** the loop has those 5 frames

#### Scenario: EMWIN images at the same time
- **WHEN** `RADALLAK` has two visible images at `2026-11-20T21:15:29Z` with sequence numbers `002138` and `002141`
- **THEN** both are frames, `002138` before `002141`

### Requirement: Frame count
The number of frames N SHALL come from the `frames` query parameter, an integer from 1 to 48, defaulting to 24. Any other value SHALL be rejected with 422. The loop page SHALL offer a choice of 12, 24 and 48 frames, plus the current count when it is another valid value. Choosing one SHALL reload the loop with that count in the page URL, with or without JavaScript.

#### Scenario: Default count
- **WHEN** a visitor opens a loop page with no `frames` parameter and the product has 100 visible images
- **THEN** the loop has 24 frames

#### Scenario: Count out of range
- **WHEN** a client requests a loop with `frames=500`
- **THEN** the response is 422

#### Scenario: Picker changes the count
- **WHEN** a visitor viewing a 24-frame loop picks 48
- **THEN** the loop reloads with 48 frames and the address includes `frames=48`

#### Scenario: Count outside the presets
- **WHEN** a visitor opens a loop page with `frames=30`
- **THEN** the loop has up to 30 frames and the picker shows 30 as selected, alongside 12, 24 and 48

#### Scenario: Picker without JavaScript
- **WHEN** a browser with JavaScript disabled picks 12 and submits the picker
- **THEN** the loop page reloads with `frames=12`

### Requirement: Live loops
A loop page without an `end` parameter SHALL be live: it ends at the product's newest visible image. While the page is visible, it SHALL check the product's current last N frames at least once per minute, and at once when the page becomes visible again. A failed check SHALL be ignored and retried at the next interval. Any difference, such as a new, late-arriving, removed or replaced image, SHALL count as a change.

#### Scenario: New image found
- **WHEN** a live 24-frame Band 13 loop is open and a newer Band 13 image becomes visible
- **THEN** within one minute plus one loop cycle, the loop ends at the new image and still has 24 frames

#### Scenario: Late older image
- **WHEN** a live loop is open and an image older than its newest frame, but within its last N, becomes visible
- **THEN** that image joins the loop in time order at the next update

#### Scenario: Hidden page
- **WHEN** a live loop's browser tab is hidden for ten minutes and then shown again
- **THEN** no checks are made while it is hidden, and one is made as soon as it is shown

#### Scenario: Check fails
- **WHEN** a check for new frames fails with a network error
- **THEN** the loop keeps playing its current frames and checks again at the next interval

### Requirement: Applying live updates
When a check finds a change, the loop SHALL become the product's current last N frames. While playing, the change SHALL take effect when playback next restarts from the first frame, never mid-cycle. While paused, including a single-frame or reduced-motion loop, it SHALL take effect at once: a loop paused on its last frame SHALL show the new last frame, and otherwise the shown image SHALL stay shown if it is still in the loop.

#### Scenario: No jump mid-loop
- **WHEN** a newer image is found while the loop is playing and showing frame 10 of 24
- **THEN** playback continues through frame 24 and the end hold unchanged, and the new frames apply from the restart

#### Scenario: Paused on the newest frame
- **WHEN** a live loop is paused on its last frame and a newer image is found
- **THEN** the new image is shown at once as the last frame, and the loop stays paused

#### Scenario: Paused mid-loop
- **WHEN** a live loop is paused on its 5th frame and a newer image is found
- **THEN** the same image stays shown, at its new position, and the loop stays paused

#### Scenario: Single frame gains frames
- **WHEN** a live loop has one frame and a second image of the product becomes visible
- **THEN** the loop has two frames and its playback controls become enabled

### Requirement: Anchored loops
A loop page with an `end` parameter SHALL end at that image and SHALL NOT change while open. For GOES products `end` SHALL be the scan time slug (`20261211T210020Z`), and for EMWIN products the image ID (`20261120T211529Z-002141`, or the bare timestamp for LRIT). An `end` that is malformed, or that names no visible image of the product, SHALL return 404.

#### Scenario: Loop ending at a chosen image
- **WHEN** a visitor opens `/goes-19/full-disk/band-13/loop/?end=20261211T100020Z` and newer Band 13 images exist
- **THEN** the last frame is Band 13 at 2026-12-11 10:00:20 UTC, and no newer frame is ever added

#### Scenario: End names no image
- **WHEN** a visitor opens a loop with an `end` at which the product has no visible image
- **THEN** the response is 404

#### Scenario: Malformed end
- **WHEN** a visitor opens a loop with `end=yesterday`
- **THEN** the response is 404

### Requirement: Frame preloading
The player SHALL use each frame's display image. It SHALL load all frames before starting playback, showing progress as frames loaded out of the total. A frame that fails to load SHALL be left out of playback, not stop it.

#### Scenario: Loading progress
- **WHEN** a visitor opens a 48-frame loop and 17 frames have loaded
- **THEN** the page shows loading progress of 17 of 48 and playback has not started

#### Scenario: One frame fails
- **WHEN** one of 24 frames fails to load
- **THEN** the loop plays the other 23 frames

### Requirement: Playback cycle
The player SHALL show frames in order at the selected speed and SHALL hold the last frame for about 3 seconds before starting again from the first, repeating until paused.

#### Scenario: Hold at the end
- **WHEN** playback reaches the last frame
- **THEN** that frame stays on screen for about 3 seconds, then the first frame is shown and playback continues

### Requirement: Playback controls
The player SHALL provide play/pause, first, previous, next and last frame controls, a scrubber with one position per frame, and a speed choice of slow, normal and fast. Stepping or scrubbing SHALL pause playback. Within the player, the space key SHALL toggle play and the left and right arrow keys SHALL step one frame. A key press on a focused control SHALL act once, through that control's own behavior only.

#### Scenario: Scrub to a frame
- **WHEN** a visitor drags the scrubber to frame 7 of 24
- **THEN** frame 7 is shown and playback is paused

#### Scenario: Change speed
- **WHEN** a visitor switches from normal to fast while playing
- **THEN** frames advance faster, and playback continues

#### Scenario: Keyboard step
- **WHEN** a visitor presses the right arrow key on frame 3
- **THEN** frame 4 is shown and playback is paused

#### Scenario: Space on a focused button
- **WHEN** the next-frame button has focus and the visitor presses space
- **THEN** the loop advances one frame, and play is not also toggled

#### Scenario: Arrow on the speed choice
- **WHEN** the speed choice has focus and the visitor presses an arrow key
- **THEN** only the speed changes, and the shown frame does not

### Requirement: Frame time and loop span
The player SHALL show the current frame's UTC time and its position (for example, frame 11 of 24), linked to that image's page. The page SHALL show the number of frames and the UTC times of the first and last frame, so a loop spanning a reception gap is visible as such. The count, span and scrubber SHALL always match the frames being played, after failed frames are dropped and after live updates.

#### Scenario: Span over a gap
- **WHEN** a 24-frame Meso loop's first frame is at 2026-12-10 03:00 UTC and its last at 2026-12-11 21:30 UTC
- **THEN** the page states 24 frames from 2026-12-10 03:00 to 2026-12-11 21:30 UTC

#### Scenario: Span after a live update
- **WHEN** a live update replaces the oldest frame with a new newest frame
- **THEN** the span shows the new first and last times, and the scrubber has one position per frame

#### Scenario: Open the shown frame
- **WHEN** a visitor follows the frame time link while frame 11 is shown
- **THEN** the image page of frame 11 opens

### Requirement: Reduced motion
When the visitor's browser requests reduced motion, the player SHALL load the loop but start paused on the last frame. The visitor SHALL be able to start playback with the play control.

#### Scenario: Reduced motion preferred
- **WHEN** a visitor whose browser prefers reduced motion opens a loop page
- **THEN** the last frame is shown, playback is paused and the play control starts it

### Requirement: Accessible controls
Every player control SHALL have an accessible name. The scrubber SHALL expose the shown frame's UTC time as its value. Loading progress SHALL be exposed as a progress indicator. The frame time SHALL NOT be announced to screen readers on every frame while playing.

#### Scenario: Scrubber value
- **WHEN** a screen reader user moves the scrubber to frame 7
- **THEN** the scrubber's value is announced as frame 7's UTC time

#### Scenario: Quiet playback
- **WHEN** the loop is playing
- **THEN** frame changes produce no screen-reader announcements

### Requirement: Single-frame loops
A loop with one frame SHALL show that frame without playing, with the playback controls disabled until the loop has more than one frame.

#### Scenario: Product with one image
- **WHEN** a visitor opens the loop of a product that has exactly one visible image
- **THEN** that image is shown and the play, step and scrubber controls are disabled

### Requirement: Loop page without JavaScript
Without JavaScript, the loop page SHALL show the loop's last frame as a display image, its UTC time, and a link to the product's history page.

#### Scenario: Scripts disabled
- **WHEN** a browser with JavaScript disabled opens `/emwin/radallak/loop/`
- **THEN** the newest `RADALLAK` display image is shown with its time and a link to `/emwin/radallak/`

### Requirement: Loop JSON API
The system SHALL provide `/api/{sat}/{sector}/products/{key}/loop` and `/api/emwin/products/{key}/loop`, taking the same `end` and `frames` parameters as the loop pages. Both SHALL return the product's key and name, and its frames oldest first. Each frame SHALL have the same fields from either source: an ID (the scan time slug, or the EMWIN image ID), UTC time, a display label of that time, image page URL, source width and height, and its thumbnail and display URLs.

#### Scenario: Same frame shape for both sources
- **WHEN** a client requests the loop of GOES-19 Full Disk Band 13 and the loop of `RADALLAK`
- **THEN** both responses list frames with the same field names, oldest first

#### Scenario: Live loop via API
- **WHEN** a client requests `/api/emwin/products/radallak/loop?frames=12` without `end`
- **THEN** the response holds the 12 newest visible `RADALLAK` images, oldest first

#### Scenario: Frames at the same time stay distinct
- **WHEN** the `RADALLAK` loop includes two images at `2026-11-20T21:15:29Z`
- **THEN** their IDs are `20261120T211529Z-002138` and `20261120T211529Z-002141`

### Requirement: Links into loops
Each product history page SHALL link to the product's live loop. Each image page SHALL link to a loop of the same product ending at that image. This SHALL apply to GOES and EMWIN pages alike.

#### Scenario: Live loop from history
- **WHEN** a visitor opens `/goes-19/full-disk/tpw/`
- **THEN** the page links to `/goes-19/full-disk/tpw/loop/`

#### Scenario: Loop ending here
- **WHEN** a visitor opens `/emwin/radallak/20261120T211529Z-002141/`
- **THEN** the page links to `/emwin/radallak/loop/?end=20261120T211529Z-002141`

### Requirement: Video export
The loop player SHALL offer a control that exports the loop as a WebM video file, which the browser downloads. The video SHALL be built in the visitor's browser: an export SHALL NOT make the server encode, store or serve a video.

#### Scenario: Export a loop
- **WHEN** a visitor viewing a 24-frame loop of GOES-19 Full Disk Band 13 uses the export control
- **THEN** the browser downloads a WebM video of that loop

#### Scenario: No server work
- **WHEN** a visitor exports an anchored loop whose frames are all loaded
- **THEN** the export sends nothing to the server and fetches nothing from it

### Requirement: Exported frames
The video SHALL show the frames the player has loaded when the export starts, oldest first. A frame that failed to load SHALL be left out, as in playback. Nothing that happens in the player after the export starts SHALL change the video: not a live update, a speed change, a pause or a step.

#### Scenario: All frames loaded
- **WHEN** a visitor exports a loop with 24 loaded frames
- **THEN** the video shows those 24 images in order, oldest first

#### Scenario: A frame failed to load
- **WHEN** one of 24 frames failed to load and the visitor exports the loop
- **THEN** the video shows the other 23 images

#### Scenario: Live loop updates during an export
- **WHEN** a new image is added to a live loop while its export is running
- **THEN** the video holds the frames the loop had when the export started, and the page shows the new image

#### Scenario: Speed changed during an export
- **WHEN** a visitor starts an export at normal speed and picks fast before it finishes
- **THEN** the video has the normal speed's timing

### Requirement: Exported timing
The video SHALL have a constant frame rate that shows each frame, the last included, for about the interval of the speed selected when the export starts. The hold on the last frame that playback has SHALL NOT be in the video. The timing SHALL be approximate: it need not match playback exactly.

#### Scenario: Normal speed
- **WHEN** a visitor exports a 24-frame loop at normal speed
- **THEN** the video is about 7.2 seconds long at about 3.3 frames a second

#### Scenario: Fast speed
- **WHEN** a visitor picks the fast speed and exports the same loop
- **THEN** the video is about 3.6 seconds long at about 6.7 frames a second

#### Scenario: No hold on the last frame
- **WHEN** a visitor exports a loop at normal speed
- **THEN** the last image is shown for about 0.3 seconds, like every other, and the video ends

### Requirement: Exported picture
The video's size SHALL be that of the last frame's display image, with an odd width or height rounded up to the next even number. A frame of another size SHALL be scaled to fit inside it, centered. Transparent areas and any area a frame does not cover SHALL be black. Nothing SHALL be drawn over the imagery: no caption, time or logo.

#### Scenario: Transparent composite
- **WHEN** a visitor exports a loop of a composite with transparent areas
- **THEN** those areas are black in the video

#### Scenario: Derived product
- **WHEN** a visitor exports a loop of a derived product such as TPW
- **THEN** its no-data areas are black and no color scale or caption appears in the video

#### Scenario: Full Disk size
- **WHEN** a visitor exports a Full Disk loop whose display images are 2048 by 2048
- **THEN** the video is 2048 by 2048

#### Scenario: Odd height
- **WHEN** a visitor exports an EMWIN loop whose display images are 2048 by 1583
- **THEN** the video is 2048 by 1584, the image is not resampled and the added row is black

#### Scenario: Odd width and height
- **WHEN** a visitor exports a loop whose display images are 899 by 599
- **THEN** the video is 900 by 600, the image is not resampled, and the added row and column are black

#### Scenario: Colors match the page
- **WHEN** a visitor exports a loop of a colorized product and plays the file
- **THEN** its colors match the page's, because the file states how its colors are encoded

### Requirement: Export availability
The export control SHALL be shown only when the visitor's browser can encode WebM video at the loop's size, which browsers allow only on a page served over HTTPS or from `localhost`. It SHALL NOT be shown without JavaScript, or before the loop's frames have loaded. A live loop whose size changes to one the browser can encode SHALL then show it. It SHALL be disabled for a loop with fewer than 2 loaded frames. Where it is not shown, the rest of the player SHALL work as before.

#### Scenario: Browser cannot encode WebM
- **WHEN** a visitor opens a loop page in a browser with no WebM encoder for the loop's size
- **THEN** no export control is shown and the loop plays as usual

#### Scenario: Plain HTTP from another host
- **WHEN** a visitor opens a loop page over plain HTTP by an address other than `localhost`
- **THEN** no export control is shown and the loop plays as usual

#### Scenario: Opened on localhost
- **WHEN** a visitor opens a loop page at `http://localhost:8000/` in a browser that can encode WebM
- **THEN** the export control is shown once the frames have loaded

#### Scenario: No JavaScript
- **WHEN** a browser with JavaScript disabled opens a loop page
- **THEN** no export control is shown

#### Scenario: Single-frame loop
- **WHEN** a visitor opens a loop with one frame in a browser that can encode WebM
- **THEN** the export control is disabled

### Requirement: Export progress and failure
While an export runs, the player SHALL show its progress as video frames encoded out of the total, and the export control SHALL stay disabled until it ends, so that only one export runs at a time. When an export finishes, the player SHALL say so. When an export fails, the player SHALL say so, download nothing, and let the visitor try again.

#### Scenario: Progress
- **WHEN** an export of 48 frames has encoded 17
- **THEN** the page shows progress of 17 of 48 and the export control is disabled

#### Scenario: Export completes
- **WHEN** an export finishes and the file is downloaded
- **THEN** the page says the video was exported and the export control is enabled again

#### Scenario: Live update during an export
- **WHEN** a live loop takes a new image while an export is running
- **THEN** the export control is still disabled

#### Scenario: Export fails
- **WHEN** the browser's encoder reports an error during an export
- **THEN** the page says the export failed, no file is downloaded and the export control is enabled again

#### Scenario: Size no longer supported
- **WHEN** a live loop's last frame has changed to a size the browser cannot encode and the visitor uses the export control
- **THEN** the page says the export failed and no file is downloaded

#### Scenario: Playback during an export
- **WHEN** a visitor pauses or steps the loop while an export is running
- **THEN** the player responds as usual

### Requirement: Accessible export
The export control SHALL have an accessible name. The start of an export, its completion and its failure SHALL be announced to screen readers without stealing focus. The frame count SHALL NOT be announced on every frame. Keyboard focus that was on the control when the export started SHALL be on it again when the export ends, unless the visitor moved it.

#### Scenario: Screen reader during an export
- **WHEN** a screen reader user exports a 48-frame loop
- **THEN** the start and the completion are announced, and the 48 progress steps are not

#### Scenario: Keyboard focus after an export
- **WHEN** a visitor starts an export with the keyboard and waits for it to finish
- **THEN** focus is on the export control again

### Requirement: Export file name
The downloaded file SHALL be named after the product and the video's last frame, ending in `.webm`: the satellite, sector and product key for a GOES product, or `emwin` and the product key for an EMWIN or LRIT product, followed by the last frame's time slug or image ID.

#### Scenario: GOES file name
- **WHEN** a visitor exports a loop of GOES-19 Full Disk Band 13 whose last frame is 2026-12-11 10:00:20 UTC
- **THEN** the file is named `goes-19-full-disk-band-13-20261211T100020Z.webm`

#### Scenario: EMWIN file name
- **WHEN** a visitor exports a loop of `RADALLAK` whose last frame has the ID `20261120T211529Z-002141`
- **THEN** the file is named `emwin-radallak-20261120T211529Z-002141.webm`
