import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  base64ToBytes,
  bytesPerFrame,
  countStatuses,
  decodeByteGrid,
  decodeStatusFrames,
  unpackFrame,
} from "./decode";
import type { Layout, Manifest, Scenario, Side } from "./types";

// A test-only packer, the same algorithm as fg/web_export.py: pack_status
function pack(frames: number[][]): string {
  const n = frames[0].length;
  const B = bytesPerFrame(n);
  const packed = frames.map((fr) => {
    const bytes = new Uint8Array(B);
    fr.forEach((v, i) => (bytes[i >> 2] |= v << ((i & 3) * 2)));
    return bytes;
  });
  const delta = packed.map((p, f) => (f === 0 ? p : p.map((b, i) => b ^ packed[f - 1][i])));
  let bin = "";
  delta.forEach((d) => d.forEach((b) => (bin += String.fromCharCode(b))));
  return btoa(bin);
}

describe("status frames", () => {
  it("round-trips random frames", () => {
    let seed = 7;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) % 4);
    for (const [F, N] of [[1, 1], [3, 5], [17, 103], [40, 9450]]) {
      const frames = Array.from({ length: F }, () => Array.from({ length: N }, rnd));
      const packed = decodeStatusFrames(pack(frames), F, N);
      for (let f = 0; f < F; f++) expect(Array.from(unpackFrame(packed, f, N))).toEqual(frames[f]);
    }
  });

  it("matches the bytes the Python packer writes", () => {
    // fg tests: frames [[1,2,3,0,1],[1,2,3,0,0]] -> raw delta bytes [1|2<<2|3<<4, 1, 0, 1]
    const raw = base64ToBytes(pack([[1, 2, 3, 0, 1], [1, 2, 3, 0, 0]]));
    expect(Array.from(raw)).toEqual([1 | (2 << 2) | (3 << 4), 1, 0, 1]);
  });

  it("rejects a wrong length", () => {
    expect(() => decodeStatusFrames(pack([[0, 1, 2]]), 2, 3)).toThrow();
  });
});

describe("byte grids", () => {
  it("decodes row-major uint8", () => {
    const bytes = Uint8Array.from({ length: 12 }, (_, i) => i * 20);
    let bin = "";
    bytes.forEach((b) => (bin += String.fromCharCode(b)));
    const g = decodeByteGrid(btoa(bin), 3, 4);
    expect(g[1 * 4 + 2]).toBe(6 * 20);
    expect(() => decodeByteGrid(btoa(bin), 4, 4)).toThrow();
  });
});

// Cross-check against the real export: every frame's decoded statuses must give the counters the engine wrote.
const DATA = resolve(__dirname, "../../public/data");
const haveData = existsSync(resolve(DATA, "manifest.json"));

describe.runIf(haveData)("exported data", () => {
  const manifest: Manifest = JSON.parse(readFileSync(resolve(DATA, "manifest.json"), "utf-8"));
  const layout: Layout = JSON.parse(readFileSync(resolve(DATA, "layout.json"), "utf-8"));

  it("is labelled as a simulated district", () => {
    expect(manifest.label).toBe("simulated district");
    expect(layout.n_homes).toBe(manifest.district.connections);
    expect(manifest.scenarios.map((s) => s.pct)).toEqual([10, 15, 20, 25, 30, 35, 40, 45, 50]);
  });

  it("decodes counters that match the engine for every frame and side", () => {
    const sc: Scenario = JSON.parse(readFileSync(resolve(DATA, "scenario_20.json"), "utf-8"));
    const N = layout.n_homes;
    const frame = new Uint8Array(N);
    for (const side of ["lifeline", "rotation", "poorest_first"] as Side[]) {
      const packed = decodeStatusFrames(sc.status[side], sc.minutes, N);
      for (let t = 0; t < sc.minutes; t++) {
        const [lit, trimmed, tripped, dark] = countStatuses(unpackFrame(packed, t, N, frame));
        const c = sc.counters[side];
        expect([lit, trimmed, tripped, dark]).toEqual([c.lit[t], c.trimmed[t], c.tripped[t], c.dark[t]]);
      }
    }
    expect(Math.max(...sc.counters.lifeline.dark)).toBe(0);
    const stage = decodeByteGrid(sc.dt_stage, sc.minutes, layout.n_dts);
    expect(stage.length).toBe(sc.minutes * layout.n_dts);
  });
});
