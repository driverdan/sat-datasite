# Spec Delta

## ADDED Requirements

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
