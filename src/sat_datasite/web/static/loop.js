// Loop player (OpenSpec change add-image-loops, design D5). Plain JS, no dependencies.
//
// Reads the frame list the server embedded in #loop-data (oldest first), preloads every
// frame's display image (at most DECODES decodes at once), stacks the decoded <img>
// elements and shows one at a time by toggling a class: swapping one <img>'s src
// re-decodes large frames and drops animation frames, while stacked elements stay decoded.
// Live loops poll the server-built URL and apply a changed frame list at the next restart
// while playing, or at once while paused (including when the visitor pauses or steps while
// an update waits). Frames that failed to load are retried at each poll. The page works without this script: it then
// shows the last frame, its time and a link to the history.
//
// Video export (OpenSpec change add-loop-video-export): the Export video button encodes the
// loaded frames to a WebM file in the browser (WebCodecs VideoEncoder, written out by
// webm.js) and downloads it. Nothing is sent to the server. The button stays hidden unless
// the browser has an encoder for the loop's size, which it only has on HTTPS or localhost.
(() => {
  "use strict";

  const HOLD_MS = 3000; // last frame held before the loop restarts
  const POLL_MS = 60000; // live loops check for changes this often while visible
  const DECODES = 4; // concurrent image decodes
  const LOAD_TIMEOUT_MS = 60000; // a frame still loading after this is left out
  // Video export. Both numbers were measured on 48 Full Disk frames in Firefox: about 5.7 MB
  // and 13 s. Keyframes ignore the bitrate; it only sets how close the others stay to them.
  const EXPORT_BITS_PER_PIXEL = 0.4; // per video frame
  const EXPORT_KEY_EVERY = 12; // video frames from one keyframe to the next
  const EXPORT_CODECS = [
    ["vp09.00.50.08", "V_VP9"], // profile 0, level 5.0 (2048 x 2048 is over level 4), 8-bit
    ["vp8", "V_VP8"],
  ];
  const REVOKE_MS = 60000; // a download's object URL is kept this long: revoking at once can cancel it

  const dataEl = document.getElementById("loop-data");
  const player = document.querySelector(".loop-player");
  if (!dataEl || !player) return;
  const data = JSON.parse(dataEl.textContent);

  const q = (sel, root = player) => root.querySelector(sel);
  const stage = q(".loop-stage");
  const fallback = q(".loop-fallback");
  const timeLink = q(".loop-time");
  const pos = q(".loop-pos");
  const loading = q(".loop-loading");
  const progress = q(".loop-progress");
  const progressText = q(".loop-progress-text");
  const controls = q(".loop-controls");
  const playBtn = q(".loop-play");
  const scrub = q(".loop-scrub");
  const speed = q(".loop-speed");
  const buttons = {
    first: q(".loop-first-btn"),
    prev: q(".loop-prev"),
    next: q(".loop-next"),
    last: q(".loop-last-btn"),
  };
  const countEl = q(".loop-count", document);
  const firstEl = q(".loop-first", document);
  const lastEl = q(".loop-last", document);
  const endEl = q(".loop-end", document); // "ending …" in the heading of an anchored loop
  const picker = q(".loop-picker", document);
  const exportBtn = q(".loop-export");
  const exportStatus = q(".loop-export-status");
  const exportProgress = q(".loop-export-progress");

  // ------------------------------------------------------------ loading

  const cache = new Map(); // display URL -> Promise<HTMLImageElement | null>
  let decoding = 0;
  const waiting = [];

  function limited(task) {
    return new Promise((resolve) => {
      const start = () => {
        decoding++;
        task()
          .then(resolve)
          .finally(() => {
            decoding--;
            if (waiting.length) waiting.shift()();
          });
      };
      if (decoding < DECODES) start();
      else waiting.push(start);
    });
  }

  // Decode one frame's display image; null if it fails or stalls.
  function decodeFrame(frame) {
    const img = new Image();
    img.alt = `${data.product.name}, ${frame.label}`;
    img.decoding = "async";
    img.src = frame.display;
    let timeout;
    const expired = new Promise((resolve) => {
      timeout = setTimeout(() => {
        img.src = ""; // stop a stalled download
        resolve(null);
      }, LOAD_TIMEOUT_MS);
    });
    const decoded = img.decode().then(
      () => img,
      () => null, // a frame that fails to load is left out
    );
    return Promise.race([decoded, expired]).finally(() => clearTimeout(timeout));
  }

  function load(frame) {
    if (!cache.has(frame.display)) {
      const entry = limited(() => decodeFrame(frame)).then((el) => {
        // Forget a failure so the next poll retries it.
        if (!el && cache.get(frame.display) === entry) cache.delete(frame.display);
        return el;
      });
      cache.set(frame.display, entry);
    }
    return cache.get(frame.display);
  }

  // Frames of `list` with their decoded element; failures are dropped.
  async function resolveFrames(list, onProgress) {
    let settled = 0;
    const els = await Promise.all(
      list.map((f) =>
        load(f).then((el) => {
          if (onProgress) onProgress(++settled, list.length);
          return el;
        }),
      ),
    );
    return list.map((f, i) => ({ ...f, el: els[i] })).filter((f) => f.el);
  }

  // ------------------------------------------------------------ state and display

  let frames = []; // active frames, each with its decoded `el`
  let index = 0;
  let playing = false;
  let timer = null;
  let pendingList = null; // frame data being loaded for a live update
  let pendingReady = null; // loaded live update waiting for the next restart

  function show(k) {
    const prev = frames[index];
    if (prev) prev.el.classList.remove("shown");
    index = k;
    const f = frames[k];
    f.el.classList.add("shown");
    timeLink.href = f.page_url;
    timeLink.textContent = f.label;
    pos.textContent = `frame ${k + 1} of ${frames.length}`;
    scrub.value = String(k);
    scrub.setAttribute("aria-valuetext", f.label);
  }

  // Count, span and scrubber always describe the active frames.
  function redraw() {
    const n = frames.length;
    countEl.textContent = String(n);
    firstEl.textContent = frames[0].label;
    firstEl.dateTime = frames[0].time;
    lastEl.textContent = frames[n - 1].label;
    lastEl.dateTime = frames[n - 1].time;
    if (endEl) {
      endEl.textContent = frames[n - 1].label;
      endEl.dateTime = frames[n - 1].time;
    }
    scrub.max = String(n - 1);
    const single = n < 2;
    for (const el of [playBtn, scrub, ...Object.values(buttons)]) el.disabled = single;
    updateExportBtn(); // not in the list above: a live update must not enable it mid-export
    if (single) pause();
  }

  // Drop cached frames that are neither active nor part of a pending update.
  function prune() {
    const keep = new Set(frames.map((f) => f.display));
    for (const f of pendingList || []) keep.add(f.display);
    for (const f of pendingReady || []) keep.add(f.display);
    for (const url of cache.keys()) if (!keep.has(url)) cache.delete(url);
  }

  // Make `list` the active frames. "restart" shows the first frame; "paused" follows the
  // last frame if it was shown, and otherwise keeps the shown image when it is still there.
  function apply(list, mode) {
    const shownId = frames[index] && frames[index].id;
    const wasLast = index === frames.length - 1;
    const keepEls = new Set(list.map((f) => f.el));
    for (const f of frames) {
      if (!keepEls.has(f.el)) f.el.remove();
      f.el.classList.remove("shown");
    }
    for (const f of list) if (!f.el.isConnected) stage.appendChild(f.el);
    frames = list;
    let k = frames.length - 1;
    if (mode === "restart") k = 0;
    else if (!wasLast) {
      const same = frames.findIndex((f) => f.id === shownId);
      if (same >= 0) k = same;
    }
    index = k;
    redraw();
    show(k);
    prune();
    // A live loop's size can change to one the browser can encode.
    if (started && exportBtn && exportBtn.hidden) offerExport();
  }

  // ------------------------------------------------------------ playback

  function schedule() {
    clearTimeout(timer);
    if (!playing) return;
    const atEnd = index === frames.length - 1;
    timer = setTimeout(step, atEnd ? HOLD_MS : Number(speed.value));
  }

  function step() {
    if (index === frames.length - 1) {
      if (!takePending("restart")) show(0);
    } else {
      show(index + 1);
    }
    schedule();
  }

  function play() {
    if (frames.length < 2) return;
    playing = true;
    playBtn.textContent = "❚❚"; // pause bars
    playBtn.setAttribute("aria-label", "Pause");
    playBtn.title = "Pause";
    if (index === frames.length - 1) {
      // Play from the end starts over, with any waiting update.
      if (!takePending("restart")) show(0);
    }
    schedule();
  }

  function pause() {
    playing = false;
    clearTimeout(timer);
    playBtn.textContent = "▶";
    playBtn.setAttribute("aria-label", "Play");
    playBtn.title = "Play";
  }

  // Apply a waiting live update; returns whether there was one.
  function takePending(mode) {
    if (!pendingReady) return false;
    const list = pendingReady;
    pendingReady = null;
    apply(list, mode);
    return true;
  }

  // Pausing by the visitor: a waiting update applies at once, as it would have while paused.
  function stop() {
    pause();
    takePending("paused");
  }

  function goTo(k) {
    pause();
    show(Math.max(0, Math.min(frames.length - 1, k)));
    takePending("paused"); // after show, so it keeps the chosen frame (or follows the last)
  }

  playBtn.addEventListener("click", () => (playing ? stop() : play()));
  buttons.first.addEventListener("click", () => goTo(0));
  buttons.prev.addEventListener("click", () => goTo(index - 1));
  buttons.next.addEventListener("click", () => goTo(index + 1));
  buttons.last.addEventListener("click", () => goTo(frames.length - 1));
  scrub.addEventListener("input", () => goTo(Number(scrub.value)));
  speed.addEventListener("change", () => schedule());

  // Space and arrows act on the player, except on its own controls, which already handle
  // these keys (a focused button clicks, the scrubber moves, the speed select changes).
  player.addEventListener("keydown", (e) => {
    if (e.target.closest("button, input, select, textarea")) return;
    if (e.altKey || e.ctrlKey || e.metaKey || frames.length < 2) return;
    if (e.key === " ") playing ? stop() : play();
    else if (e.key === "ArrowLeft") goTo(index - 1);
    else if (e.key === "ArrowRight") goTo(index + 1);
    else return;
    e.preventDefault();
  });

  // The frame picker submits on change; its button is only needed without JS.
  if (picker) {
    const select = picker.querySelector("select");
    const submit = picker.querySelector("button");
    if (submit) submit.hidden = true;
    if (select) select.addEventListener("change", () => picker.submit());
  }

  // ------------------------------------------------------------ video export

  let exporting = false;

  // The one place that decides whether the export button can be used.
  function updateExportBtn() {
    if (exportBtn) exportBtn.disabled = exporting || frames.length < 2;
  }

  // The video's size: the last frame's display image (`picture`), odd sides rounded up to
  // even (some players show odd sizes badly). A frame's `width`/`height` are the source's,
  // not this.
  function exportSize(list) {
    const last = list[list.length - 1].el;
    const even = (n) => n + (n % 2);
    return {
      width: even(last.naturalWidth),
      height: even(last.naturalHeight),
      picture: { width: last.naturalWidth, height: last.naturalHeight },
    };
  }

  // Make a keyframe say which colour matrix it was encoded with, and return that matrix as
  // Matroska's number (6: BT.601, 1: BT.709), or null when it can't be told.
  //
  // Firefox converts the canvas with BT.601 but leaves the VP9 header saying "unknown", and
  // players then guess BT.709 for a picture this large: greens come out visibly darker.
  // Measured in Firefox 161, where playback ignores the container's Colour element and the
  // encoder's own decoderConfig.colorSpace wrongly says bt709. So an unknown header is set
  // to BT.601 here. A header that already names a matrix is left alone.
  //
  // VP9 keyframe, profile 0: byte 0 is the frame marker, profile and flags, bytes 1 to 3 the
  // sync code, and the top 3 bits of byte 4 the colour space (0 unknown, 1 BT.601, 2 BT.709).
  function stateColorMatrix(bytes, codecId) {
    if (codecId !== "V_VP9") return 6; // VP8 is BT.601 by definition
    const keyHeader =
      bytes.length > 4 &&
      (bytes[0] & 0xfc) === 0x80 &&
      bytes[1] === 0x49 &&
      bytes[2] === 0x83 &&
      bytes[3] === 0x42;
    if (!keyHeader) return null;
    if (bytes[4] >> 5 === 0) bytes[4] |= 1 << 5;
    return { 1: 6, 2: 1 }[bytes[4] >> 5] || null;
  }

  function encoderConfig(codec, { width, height }, speedMs) {
    const framerate = 1000 / speedMs;
    return {
      codec,
      width,
      height,
      // Must be set: the encoder budgets each frame from bitrate / framerate.
      framerate,
      bitrate: Math.round(EXPORT_BITS_PER_PIXEL * width * height * framerate),
      latencyMode: "quality", // "realtime" may drop frames
    };
  }

  // The first codec the browser can encode at this size, or null. VideoEncoder only exists
  // in a secure context (HTTPS or localhost).
  async function pickCodec(size, speedMs) {
    if (typeof VideoEncoder === "undefined" || !globalThis.SatdsWebm) return null;
    for (const [codec, id] of EXPORT_CODECS) {
      try {
        const { supported } = await VideoEncoder.isConfigSupported(
          encoderConfig(codec, size, speedMs),
        );
        if (supported) return { codec, id };
      } catch {
        // an unknown codec string rejects; try the next
      }
    }
    return null;
  }

  async function offerExport() {
    if (!exportBtn || !frames.length) return;
    if (await pickCodec(exportSize(frames), Number(speed.value))) exportBtn.hidden = false;
  }

  // Encode `list` (a snapshot of frames) as a constant-rate video: one video frame per loop
  // frame, `speedMs` apart. The page's hold on the last frame is left out, so the file loops
  // evenly in a player set to repeat. Returns a WebM Blob.
  async function encodeVideo(list, speedMs, onProgress) {
    const size = exportSize(list);
    const picked = await pickCodec(size, speedMs); // again: the size may have changed
    if (!picked) throw new Error("no WebM encoder for this size");

    const canvas = document.createElement("canvas");
    canvas.width = size.width;
    canvas.height = size.height;
    const ctx = canvas.getContext("2d", { alpha: false });

    const chunks = [];
    let matrix = null;
    let failure = null;
    let wake = () => {};
    const encoder = new VideoEncoder({
      output: (chunk) => {
        const bytes = new Uint8Array(chunk.byteLength);
        chunk.copyTo(bytes);
        if (chunk.type === "key") matrix = stateColorMatrix(bytes, picked.id);
        // Chunk times are in microseconds; the writer takes milliseconds.
        chunks.push({
          data: bytes,
          ms: Math.round(chunk.timestamp / 1000),
          key: chunk.type === "key",
        });
        onProgress(chunks.length, list.length);
      },
      error: (e) => {
        failure = e;
        wake();
      },
    });
    encoder.addEventListener("dequeue", () => wake());
    try {
      encoder.configure(encoderConfig(picked.codec, size, speedMs));
      for (let k = 0; k < list.length; k++) {
        const img = list[k].el;
        // Black behind transparency and around a frame of another shape, as on the stage.
        ctx.fillStyle = "#000";
        ctx.fillRect(0, 0, size.width, size.height);
        // Fit inside the last frame's own size, not the padded canvas: a frame of that size
        // is then drawn untouched at the top left, and the padding stays the last row and
        // column. Whole pixels only: half a pixel of offset would blur the entire picture.
        const { picture } = size;
        const scale = Math.min(
          picture.width / img.naturalWidth,
          picture.height / img.naturalHeight,
        );
        const w = Math.round(img.naturalWidth * scale);
        const h = Math.round(img.naturalHeight * scale);
        const x = Math.floor((picture.width - w) / 2);
        const y = Math.floor((picture.height - h) / 2);
        ctx.drawImage(img, x, y, w, h);
        const frame = new VideoFrame(canvas, {
          timestamp: k * speedMs * 1000,
          duration: speedMs * 1000,
        });
        try {
          encoder.encode(frame, { keyFrame: k % EXPORT_KEY_EVERY === 0 });
        } finally {
          frame.close();
        }
        // Wait until the encoder has taken it, so frames don't pile up: a 2048 x 2048 frame
        // is about 17 MB. The encoder may still hold a few it is working on.
        while (encoder.encodeQueueSize > 0 && !failure) {
          await new Promise((resolve) => {
            wake = resolve;
          });
        }
        if (failure) throw failure;
      }
      await encoder.flush();
      if (failure) throw failure;
    } finally {
      if (encoder.state !== "closed") encoder.close();
    }
    // A dropped frame would shorten the video without anyone noticing.
    if (chunks.length !== list.length) {
      throw new Error(`encoder returned ${chunks.length} of ${list.length} frames`);
    }
    return globalThis.SatdsWebm.write({
      codec: picked.id,
      width: size.width,
      height: size.height,
      frameMs: speedMs,
      chunks,
      // Limited range, BT.709 primaries and transfer: an sRGB canvas, as encoders convert it.
      color: matrix ? { matrix, range: 1, transfer: 1, primaries: 1 } : null,
    });
  }

  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.hidden = true;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), REVOKE_MS);
  }

  // Works on a snapshot taken at the click: nothing the player does afterwards (a live
  // update, a speed change, a pause or a step) reaches the video.
  async function exportVideo() {
    if (exporting || frames.length < 2) return;
    const list = frames.slice();
    const speedMs = Number(speed.value);
    const hadFocus = document.activeElement === exportBtn;
    exporting = true;
    updateExportBtn();
    // The status line is announced to screen readers, so it only says that the export
    // started and how it ended. The counter next to it changes every frame and is not.
    exportStatus.textContent = "Exporting video";
    try {
      const blob = await encodeVideo(list, speedMs, (done, total) => {
        exportProgress.textContent = `${done}/${total}`;
      });
      const name = `${data.export_name || "loop"}-${list[list.length - 1].id}.webm`;
      download(blob, name.replace(/[^A-Za-z0-9._-]/g, "_"));
      exportStatus.textContent = "Video exported";
    } catch (e) {
      console.error("Loop export failed:", e);
      exportStatus.textContent = "Export failed";
    } finally {
      exportProgress.textContent = "";
      exporting = false;
      updateExportBtn();
      // A disabled button drops keyboard focus; give it back if nothing else took it.
      const active = document.activeElement;
      if (hadFocus && (!active || active === document.body)) exportBtn.focus();
    }
  }

  if (exportBtn) exportBtn.addEventListener("click", exportVideo);

  // ------------------------------------------------------------ live updates

  const key = (list) => list.map((f) => f.display).join("\n");
  let pollSeq = 0;

  async function poll() {
    if (document.visibilityState !== "visible") return;
    const seq = ++pollSeq; // a newer poll supersedes this one, so a late reply can't win
    let json;
    try {
      const resp = await fetch(data.poll_url, { cache: "no-store" });
      if (!resp.ok) return; // ignored; retried at the next interval
      json = await resp.json();
    } catch {
      return;
    }
    if (seq !== pollSeq) return;
    const current = () => key(pendingReady || frames);
    // Differs when the server's frames changed or a frame failed to load before (retried).
    if (key(json.frames) === current()) {
      pendingList = null;
      return;
    }
    pendingList = json.frames;
    const ready = await resolveFrames(json.frames);
    if (seq !== pollSeq) return;
    pendingList = null;
    if (!ready.length || key(ready) === current()) {
      prune();
      return;
    }
    if (!started) begin(ready);
    else if (playing) {
      pendingReady = ready; // applied when playback next restarts
      prune();
    } else {
      pendingReady = null;
      apply(ready, "paused");
    }
  }

  // ------------------------------------------------------------ start

  let started = false;

  // First frames are ready: replace the server-rendered image with the player.
  function begin(list) {
    started = true;
    apply(list, "paused"); // shows the last frame
    fallback.remove();
    controls.hidden = false;
    pos.hidden = false;
    offerExport();
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reduce) play();
  }

  async function start() {
    loading.hidden = false;
    progress.max = data.frames.length;
    const onProgress = (done, total) => {
      progress.value = done;
      progressText.textContent = `loading ${done}/${total}`;
    };
    onProgress(0, data.frames.length);
    if (data.live && data.poll_url) {
      // Registered first, so a live loop whose frames all failed still recovers.
      setInterval(poll, POLL_MS);
      document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") poll();
      });
    }
    const ready = await resolveFrames(data.frames, onProgress);
    loading.hidden = true;
    if (ready.length && !started) begin(ready); // otherwise keep the server-rendered frame
  }

  start();
})();
