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
(() => {
  "use strict";

  const HOLD_MS = 3000; // last frame held before the loop restarts
  const POLL_MS = 60000; // live loops check for changes this often while visible
  const DECODES = 4; // concurrent image decodes
  const LOAD_TIMEOUT_MS = 60000; // a frame still loading after this is left out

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
