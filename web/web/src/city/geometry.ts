// Geometry helpers shared by the 2D and 3D cities.
import type { Layout } from "../data/types";

export interface Bounds {
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

export function cityBounds(layout: Layout, margin = 4): Bounds {
  let minX = Infinity;
  let maxX = -Infinity;
  let minZ = Infinity;
  let maxZ = -Infinity;
  for (const f of layout.feeders) {
    minX = Math.min(minX, f.bounds.min_x);
    maxX = Math.max(maxX, f.bounds.max_x);
    minZ = Math.min(minZ, f.bounds.min_z);
    maxZ = Math.max(maxZ, f.bounds.max_z);
  }
  maxZ = Math.max(maxZ, layout.substation.z + 3);
  return { minX: minX - margin, maxX: maxX + margin, minZ: minZ - margin, maxZ: maxZ + margin };
}

/** Uniform grid for nearest-home lookups under the pointer. */
export class HomeIndex {
  private cells = new Map<number, number[]>();
  private readonly cell = 2.5;
  constructor(private layout: Layout) {
    const { x, z } = layout.homes;
    for (let i = 0; i < layout.n_homes; i++) {
      const k = this.key(Math.floor(x[i] / this.cell), Math.floor(z[i] / this.cell));
      const list = this.cells.get(k);
      if (list) list.push(i);
      else this.cells.set(k, [i]);
    }
  }
  private key(cx: number, cz: number) {
    return (cx + 1000) * 4000 + (cz + 2000);
  }
  nearest(px: number, pz: number, maxDist: number): number | null {
    const { x, z } = this.layout.homes;
    const cx = Math.floor(px / this.cell);
    const cz = Math.floor(pz / this.cell);
    let best: number | null = null;
    let bestD = maxDist * maxDist;
    for (let dx = -1; dx <= 1; dx++)
      for (let dz = -1; dz <= 1; dz++) {
        const list = this.cells.get(this.key(cx + dx, cz + dz));
        if (!list) continue;
        for (const i of list) {
          const d = (x[i] - px) ** 2 + (z[i] - pz) ** 2;
          if (d < bestD) {
            bestD = d;
            best = i;
          }
        }
      }
    return best;
  }
}

export const CLASS_WORDS: Record<string, string> = {
  low: "low-income home",
  mid: "middle-income home",
  upper: "upper-income home",
  shop: "shop",
};
