// Keeps the cameras of the two side-by-side cities moving together, and carries preset requests.
import { Vector3 } from "three";
import type { Layout } from "../data/types";
import { cityBounds } from "./geometry";

export interface CamPose {
  pos: Vector3;
  target: Vector3;
}

export const camSync = {
  pos: new Vector3(),
  target: new Vector3(),
  rev: 0,
  owner: "",
  request: null as (CamPose & { rev: number }) | null,
  requestRev: 0,
};

export function requestPose(p: CamPose): void {
  camSync.requestRev += 1;
  camSync.request = { pos: p.pos.clone(), target: p.target.clone(), rev: camSync.requestRev };
}

export type PresetKey = "district" | `feeder-${number}`;

const TAN_HALF_FOV = Math.tan((36 * Math.PI) / 360);

/** A pose that fits a box of width w and depth d into a view of this aspect, looking down at about 47 degrees. */
function fit(cx: number, cz: number, w: number, d: number, aspect: number): CamPose {
  const el = (52 * Math.PI) / 180;
  if (aspect < 0.9) {
    // portrait (a phone): look along -x, so the district's long side runs down the screen
    const byWidth = d / 2 / (TAN_HALF_FOV * Math.max(0.4, aspect));
    const byDepth = (w * 0.72) / 2 / TAN_HALF_FOV;
    const dist = Math.max(byWidth, byDepth) * 0.92;
    return { pos: new Vector3(cx + dist * Math.cos(el), dist * Math.sin(el), cz), target: new Vector3(cx, 0, cz) };
  }
  const byWidth = w / 2 / (TAN_HALF_FOV * Math.max(0.4, aspect));
  const byDepth = (d * 0.72) / 2 / TAN_HALF_FOV;
  const dist = Math.max(byWidth, byDepth) * 0.97;
  return { pos: new Vector3(cx, dist * Math.sin(el), cz + dist * Math.cos(el)), target: new Vector3(cx, 0, cz) };
}

export function presetPose(layout: Layout, key: PresetKey, aspect: number): CamPose {
  if (key === "district") {
    const b = cityBounds(layout, 0);
    return fit((b.minX + b.maxX) / 2, (b.minZ + b.maxZ) / 2 + 1, b.maxX - b.minX, b.maxZ - b.minZ, aspect);
  }
  const f = layout.feeders[Number(key.split("-")[1])];
  return fit((f.bounds.min_x + f.bounds.max_x) / 2, (f.bounds.min_z + f.bounds.max_z) / 2, f.bounds.max_x - f.bounds.min_x + 6, f.bounds.max_z - f.bounds.min_z + 6, aspect);
}

export function heroPose(layout: Layout): CamPose {
  const b = cityBounds(layout, 0);
  const cx = (b.minX + b.maxX) / 2;
  const cz = (b.minZ + b.maxZ) / 2;
  const size = b.maxX - b.minX;
  return {
    pos: new Vector3(cx - size * 0.3, size * 0.2, cz + size * 0.62),
    target: new Vector3(cx + size * 0.04, 0, cz - size * 0.16),
  };
}
