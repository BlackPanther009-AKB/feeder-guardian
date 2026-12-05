// Lazy, cached loading of the exported data files, and the decoded form of a scenario.
import { useEffect, useState } from "react";
import { decodeByteGrid, decodeStatusFrames, unpackFrame } from "./decode";
import type { DepthSweep, Fix, Layout, Manifest, Results, Scenario, Side } from "./types";

const cache = new Map<string, Promise<unknown>>();

export function fetchJSON<T>(name: string): Promise<T> {
  let p = cache.get(name);
  if (!p) {
    p = fetch(`${import.meta.env.BASE_URL}data/${name}`).then((r) => {
      if (!r.ok) throw new Error(`could not load data/${name} (${r.status})`);
      return r.json();
    });
    p.catch(() => cache.delete(name));
    cache.set(name, p);
  }
  return p as Promise<T>;
}

export interface Loaded<T> {
  data?: T;
  error?: Error;
}

export function useJSON<T>(name: string | null): Loaded<T> {
  const [state, setState] = useState<Loaded<T>>({});
  useEffect(() => {
    if (!name) return;
    let live = true;
    fetchJSON<T>(name).then(
      (data) => live && setState({ data }),
      (error: Error) => live && setState({ error }),
    );
    return () => {
      live = false;
    };
  }, [name]);
  return state;
}

export const useManifest = () => useJSON<Manifest>("manifest.json");
export const useLayout = (on = true) => useJSON<Layout>(on ? "layout.json" : null);
export const useResults = () => useJSON<Results>("results.json");
export const useDepth = () => useJSON<DepthSweep>("depth_sweep.json");
export const useFix = () => useJSON<Fix>("fix.json");

// ---------------------------------------------------------------------------
// A scenario, decoded once
// ---------------------------------------------------------------------------
export class DecodedScenario {
  readonly packed: Record<Side, Uint8Array>;
  readonly dtStage: Uint8Array;
  readonly dtLoading: Record<Side, Uint8Array>;
  constructor(
    readonly sc: Scenario,
    readonly nHomes: number,
    readonly nDts: number,
  ) {
    const sides: Side[] = ["lifeline", "rotation", "poorest_first"];
    this.packed = Object.fromEntries(sides.map((s) => [s, decodeStatusFrames(sc.status[s], sc.minutes, nHomes)])) as Record<
      Side,
      Uint8Array
    >;
    this.dtLoading = Object.fromEntries(
      sides.map((s) => [s, decodeByteGrid(sc.dt_loading_pct[s], sc.minutes, nDts)]),
    ) as Record<Side, Uint8Array>;
    this.dtStage = decodeByteGrid(sc.dt_stage, sc.minutes, nDts);
  }
  frame(side: Side, minute: number, out?: Uint8Array): Uint8Array {
    const t = Math.max(0, Math.min(this.sc.minutes - 1, Math.floor(minute)));
    return unpackFrame(this.packed[side], t, this.nHomes, out);
  }
  stageRow(minute: number): Uint8Array {
    const t = Math.max(0, Math.min(this.sc.minutes - 1, Math.floor(minute)));
    return this.dtStage.subarray(t * this.nDts, (t + 1) * this.nDts);
  }
  loadingRow(side: Side, minute: number): Uint8Array {
    const t = Math.max(0, Math.min(this.sc.minutes - 1, Math.floor(minute)));
    return this.dtLoading[side].subarray(t * this.nDts, (t + 1) * this.nDts);
  }
}

const decoded = new Map<number, Promise<DecodedScenario>>();

export function loadScenario(pct: number, nHomes: number, nDts: number): Promise<DecodedScenario> {
  let p = decoded.get(pct);
  if (!p) {
    p = fetchJSON<Scenario>(`scenario_${pct}.json`).then((sc) => new DecodedScenario(sc, nHomes, nDts));
    p.catch(() => decoded.delete(pct));
    decoded.set(pct, p);
  }
  return p;
}

/** The decoded scenario for `pct`; keeps showing the previous one while the next loads. */
export function useScenario(pct: number, layout: Layout | undefined): Loaded<DecodedScenario> & { loading: boolean } {
  const [state, setState] = useState<Loaded<DecodedScenario> & { pct?: number }>({});
  useEffect(() => {
    if (!layout) return;
    let live = true;
    loadScenario(pct, layout.n_homes, layout.n_dts).then(
      (data) => live && setState({ data, pct }),
      (error: Error) => live && setState((s) => ({ ...s, error })),
    );
    return () => {
      live = false;
    };
  }, [pct, layout]);
  return { data: state.data, error: state.error, loading: state.pct !== pct };
}
