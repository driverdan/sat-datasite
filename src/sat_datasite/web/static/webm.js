// WebM writer (OpenSpec change add-loop-video-export, design D2). Plain JS, no dependencies.
//
// Wraps already-encoded VP8 or VP9 frames of one constant-rate video track in a WebM file.
// It knows nothing about the loop player: encoded bytes in, a Blob out. The whole file is
// laid out in memory, so it can state its duration and put the seek index (Cues) before the
// first Cluster, with a SeekHead in front: both are what makes a player able to seek.
//
//   EBML header
//   Segment
//     SeekHead   -> Info, Tracks, Cues
//     Info       TimestampScale (1 ms), Duration, MuxingApp, WritingApp
//     Tracks     one video TrackEntry, with its colour matrix and range
//     Cues       one CuePoint per keyframe -> its Cluster
//     Cluster    one per keyframe: a SimpleBlock for it and for each frame up to the next
//
// A SimpleBlock's time is a signed 16-bit offset from its Cluster, about 32 s at 1 ms, so a
// Cluster also ends before that offset would overflow. Positions are written at a fixed
// width: the size of SeekHead and Cues is then known before anything after them is placed.
//
// Sets one name, `SatdsWebm`, on globalThis (so node can load this file for a check).
(() => {
  "use strict";

  const APP = "sat-datasite";
  const MAX_BLOCK_OFFSET = 32767; // largest SimpleBlock time relative to its Cluster, in ms

  const ID = {
    EBML: [0x1a, 0x45, 0xdf, 0xa3],
    EBMLVersion: [0x42, 0x86],
    EBMLReadVersion: [0x42, 0xf7],
    EBMLMaxIDLength: [0x42, 0xf2],
    EBMLMaxSizeLength: [0x42, 0xf3],
    DocType: [0x42, 0x82],
    DocTypeVersion: [0x42, 0x87],
    DocTypeReadVersion: [0x42, 0x85],
    Segment: [0x18, 0x53, 0x80, 0x67],
    SeekHead: [0x11, 0x4d, 0x9b, 0x74],
    Seek: [0x4d, 0xbb],
    SeekID: [0x53, 0xab],
    SeekPosition: [0x53, 0xac],
    Info: [0x15, 0x49, 0xa9, 0x66],
    TimestampScale: [0x2a, 0xd7, 0xb1],
    Duration: [0x44, 0x89],
    MuxingApp: [0x4d, 0x80],
    WritingApp: [0x57, 0x41],
    Tracks: [0x16, 0x54, 0xae, 0x6b],
    TrackEntry: [0xae],
    TrackNumber: [0xd7],
    TrackUID: [0x73, 0xc5],
    TrackType: [0x83],
    FlagLacing: [0x9c],
    CodecID: [0x86],
    DefaultDuration: [0x23, 0xe3, 0x83],
    Video: [0xe0],
    PixelWidth: [0xb0],
    PixelHeight: [0xba],
    Colour: [0x55, 0xb0],
    MatrixCoefficients: [0x55, 0xb1],
    Range: [0x55, 0xb9],
    TransferCharacteristics: [0x55, 0xba],
    Primaries: [0x55, 0xbb],
    Cues: [0x1c, 0x53, 0xbb, 0x6b],
    CuePoint: [0xbb],
    CueTime: [0xb3],
    CueTrackPositions: [0xb7],
    CueTrack: [0xf7],
    CueClusterPosition: [0xf1],
    Cluster: [0x1f, 0x43, 0xb6, 0x75],
    Timestamp: [0xe7],
    SimpleBlock: [0xa3],
  };

  // Unsigned integer, big-endian, in `width` bytes (the fewest that hold it by default).
  function uint(value, width) {
    let n = width;
    if (!n) for (n = 1; value >= 2 ** (8 * n); n++);
    const out = new Uint8Array(n);
    let v = value;
    for (let i = n - 1; i >= 0; i--) {
      out[i] = v % 256;
      v = Math.floor(v / 256);
    }
    return out;
  }

  function float64(value) {
    const out = new Uint8Array(8);
    new DataView(out.buffer).setFloat64(0, value);
    return out;
  }

  const ascii = (text) => Uint8Array.from(text, (ch) => ch.charCodeAt(0));

  // An element's data size. The all-ones value of each width means "unknown", so a size
  // that would be written that way takes one more byte.
  function sizeOf(length) {
    let n = 1;
    while (length >= 2 ** (7 * n) - 1) n++;
    const out = uint(length, n);
    out[0] |= 1 << (8 - n);
    return out;
  }

  const byteLength = (parts) => parts.reduce((sum, p) => sum + p.length, 0);

  // One element as a flat list of byte arrays: ID, size, then its payload parts.
  function el(id, ...payload) {
    const parts = payload.flat(Infinity);
    return [Uint8Array.from(id), sizeOf(byteLength(parts)), ...parts];
  }

  function seekHead(positions) {
    return el(
      ID.SeekHead,
      positions.map(([id, position]) =>
        el(ID.Seek, el(ID.SeekID, Uint8Array.from(id)), el(ID.SeekPosition, uint(position, 8))),
      ),
    );
  }

  function cues(points) {
    return el(
      ID.Cues,
      points.map(({ ms, position }) =>
        el(
          ID.CuePoint,
          el(ID.CueTime, uint(ms, 4)),
          el(
            ID.CueTrackPositions,
            el(ID.CueTrack, uint(1)),
            el(ID.CueClusterPosition, uint(position, 8)),
          ),
        ),
      ),
    );
  }

  function simpleBlock(chunk, clusterMs) {
    const head = new Uint8Array(4);
    head[0] = 0x81; // track 1
    new DataView(head.buffer).setInt16(1, chunk.ms - clusterMs);
    head[3] = chunk.key ? 0x80 : 0;
    return el(ID.SimpleBlock, head, chunk.data);
  }

  // A WebM Blob of one video track.
  //   codec    "V_VP9" or "V_VP8"
  //   width, height   in pixels
  //   frameMs  how long each frame is shown; the file's duration ends one frame after the last
  //   chunks   encoded frames in order: { data: Uint8Array, ms: whole number, key: boolean }
  //   color    optional { matrix, range, transfer, primaries }, as Matroska's numbers. Without
  //            it a player guesses the matrix from the picture size, and hues can shift.
  function write({ codec, width, height, frameMs, chunks, color }) {
    if (!chunks.length || !chunks[0].key) throw new Error("the first frame must be a keyframe");

    const groups = []; // one per Cluster
    for (const chunk of chunks) {
      const open = groups[groups.length - 1];
      if (chunk.key || chunk.ms - open.ms > MAX_BLOCK_OFFSET) {
        groups.push({ ms: chunk.ms, cue: chunk.key, chunks: [chunk] });
      } else {
        open.chunks.push(chunk);
      }
    }
    const clusters = groups.map((g) =>
      el(
        ID.Cluster,
        el(ID.Timestamp, uint(g.ms)),
        g.chunks.map((c) => simpleBlock(c, g.ms)),
      ),
    );

    const header = el(
      ID.EBML,
      el(ID.EBMLVersion, uint(1)),
      el(ID.EBMLReadVersion, uint(1)),
      el(ID.EBMLMaxIDLength, uint(4)),
      el(ID.EBMLMaxSizeLength, uint(8)),
      el(ID.DocType, ascii("webm")),
      el(ID.DocTypeVersion, uint(2)),
      el(ID.DocTypeReadVersion, uint(2)),
    );
    const info = el(
      ID.Info,
      el(ID.TimestampScale, uint(1000000)), // 1 ms, in ns
      el(ID.Duration, float64(chunks[chunks.length - 1].ms + frameMs)),
      el(ID.MuxingApp, ascii(APP)),
      el(ID.WritingApp, ascii(APP)),
    );
    const tracks = el(
      ID.Tracks,
      el(
        ID.TrackEntry,
        el(ID.TrackNumber, uint(1)),
        el(ID.TrackUID, uint(1)),
        el(ID.TrackType, uint(1)), // video
        el(ID.FlagLacing, uint(0)),
        el(ID.CodecID, ascii(codec)),
        el(ID.DefaultDuration, uint(Math.round(frameMs * 1000000))), // ns
        el(
          ID.Video,
          el(ID.PixelWidth, uint(width)),
          el(ID.PixelHeight, uint(height)),
          color
            ? el(
                ID.Colour,
                el(ID.MatrixCoefficients, uint(color.matrix)),
                el(ID.Range, uint(color.range)),
                el(ID.TransferCharacteristics, uint(color.transfer)),
                el(ID.Primaries, uint(color.primaries)),
              )
            : [],
        ),
      ),
    );

    // Positions count from the start of the Segment's data. SeekHead and Cues have a size
    // that doesn't depend on the positions in them, so measure them with zeros first.
    const keyed = groups.map((g, i) => ({ ...g, index: i })).filter((g) => g.cue);
    const infoAt = byteLength(seekHead([[ID.Info, 0], [ID.Tracks, 0], [ID.Cues, 0]]));
    const tracksAt = infoAt + byteLength(info);
    const cuesAt = tracksAt + byteLength(tracks);
    let at = cuesAt + byteLength(cues(keyed.map((g) => ({ ms: g.ms, position: 0 }))));
    const clusterAt = clusters.map((c) => {
      const here = at;
      at += byteLength(c);
      return here;
    });

    const body = [
      seekHead([[ID.Info, infoAt], [ID.Tracks, tracksAt], [ID.Cues, cuesAt]]),
      info,
      tracks,
      cues(keyed.map((g) => ({ ms: g.ms, position: clusterAt[g.index] }))),
      clusters,
    ];
    return new Blob([...header, ...el(ID.Segment, body)], { type: "video/webm" });
  }

  globalThis.SatdsWebm = { write };
})();
