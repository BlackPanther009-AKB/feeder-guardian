// Decoders for the packed arrays in scenario_<pct>.json (mirror of fg/web_export.py).
//
// Status frames: 2 bits per home (home i in byte i >> 2, bits 2 * (i & 3)), one frame per minute,
// each packed frame XOR-ed with the previous one (frame 0 as is), then base64.
// Byte grids (DT loading, DT stage): row-major uint8 [frame][dt], base64.

export function base64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function bytesPerFrame(nHomes: number): number {
  return (nHomes + 3) >> 2;
}

/** Undo the XOR delta: returns all packed frames back to back (nFrames x bytesPerFrame). */
export function decodeStatusFrames(b64: string, nFrames: number, nHomes: number): Uint8Array {
  const B = bytesPerFrame(nHomes);
  const packed = base64ToBytes(b64);
  if (packed.length !== nFrames * B) {
    throw new Error(`status frames: expected ${nFrames * B} bytes, got ${packed.length}`);
  }
  for (let f = 1; f < nFrames; f++) {
    const cur = f * B;
    const prev = cur - B;
    for (let b = 0; b < B; b++) packed[cur + b] ^= packed[prev + b];
  }
  return packed;
}

/** One frame's status per home (0..3), written into `out` (allocated if missing). */
export function unpackFrame(packed: Uint8Array, frame: number, nHomes: number, out?: Uint8Array): Uint8Array {
  const B = bytesPerFrame(nHomes);
  const res = out ?? new Uint8Array(nHomes);
  const base = frame * B;
  for (let i = 0; i < nHomes; i++) {
    res[i] = (packed[base + (i >> 2)] >> ((i & 3) * 2)) & 3;
  }
  return res;
}

/** Row-major uint8 grid; row r is grid.subarray(r * nCols, (r + 1) * nCols). */
export function decodeByteGrid(b64: string, nRows: number, nCols: number): Uint8Array {
  const g = base64ToBytes(b64);
  if (g.length !== nRows * nCols) throw new Error(`byte grid: expected ${nRows * nCols} bytes, got ${g.length}`);
  return g;
}

/** Count homes per status in one unpacked frame (used only to cross-check the exported counters). */
export function countStatuses(frame: Uint8Array): [number, number, number, number] {
  const c: [number, number, number, number] = [0, 0, 0, 0];
  for (let i = 0; i < frame.length; i++) c[frame[i] as 0 | 1 | 2 | 3]++;
  return c;
}
