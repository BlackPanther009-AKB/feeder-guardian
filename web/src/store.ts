// One small store for the page's shared state (the evening being watched, the household story).
// Components subscribe to the slice they need, so the playback clock does not re-render the page.
import { useSyncExternalStore } from "react";
import type { Baseline } from "./data/types";
import { onLocation, pageForPath, type PageKey } from "./router";

export type View = "split" | "compare";
export type Render = "3d" | "2d";
export type Lang = "en" | "hi";
export type MeterKey = "spec" | "tuned";

export interface State {
  pct: number; // shortfall, percent (10..50 step 5)
  baseline: Baseline;
  minute: number; // simulation minute, float (0 = 18:30); the scrubber covers 0..MAX_MINUTE
  playing: boolean;
  speed: number; // evening minutes per real second
  view: View;
  render: Render;
  home: string; // example household key
  lang: Lang;
  meter: MeterKey; // proof section
  hoverHome: number | null;
}

export const MAX_MINUTE = 210; // 22:00 (minute 0 is 18:30)
export const SPEEDS = [2, 6, 15];
export const PCTS = [10, 15, 20, 25, 30, 35, 40, 45, 50];

const initial: State = {
  pct: 20,
  baseline: "rotation",
  minute: 60,
  playing: false,
  speed: 6,
  view: "split",
  render: "3d",
  home: "bungalow_ignores_stage",
  lang: "en",
  meter: "tuned",
  hoverHome: null,
};

let state: State = readUrl(initial);
const listeners = new Set<() => void>();

export function getState(): State {
  return state;
}

export function setState(patch: Partial<State> | ((s: State) => Partial<State>)): void {
  const p = typeof patch === "function" ? patch(state) : patch;
  let changed = false;
  for (const k in p) {
    if (!Object.is((state as unknown as Record<string, unknown>)[k], (p as Record<string, unknown>)[k])) changed = true;
  }
  if (!changed) return;
  state = { ...state, ...p };
  listeners.forEach((l) => l());
  scheduleUrl();
}

export function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useStore<T>(select: (s: State) => T): T {
  return useSyncExternalStore(
    subscribe,
    () => select(state),
    () => select(initial),
  );
}

// ---------------------------------------------------------------------------
// Deep links: /?gap=30&base=poorest_first&t=19:45&view=compare, /household?gap=20&home=low_income_home&lang=hi
// The shortfall (gap) is in every address so it carries from page to page; the rest only where it is used.
// ---------------------------------------------------------------------------
export function minuteToClock(m: number): string {
  const t = 18 * 60 + 30 + Math.floor(m);
  return `${String(Math.floor(t / 60) % 24).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}

function clockToMinute(c: string): number | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(c);
  if (!m) return null;
  const v = Number(m[1]) * 60 + Number(m[2]) - (18 * 60 + 30);
  return v >= 0 && v <= MAX_MINUTE ? v : null;
}

function readUrl(s: State): State {
  if (typeof window === "undefined") return s;
  const q = new URLSearchParams(window.location.search);
  const out = { ...s };
  const pct = Number(q.get("gap") ?? q.get("pct"));
  if (PCTS.includes(pct)) out.pct = pct;
  const base = q.get("base");
  if (base === "rotation" || base === "poorest_first") out.baseline = base;
  const t = q.get("t");
  const m = t ? clockToMinute(t) : null;
  if (m !== null) out.minute = m;
  const view = q.get("view");
  if (view === "split" || view === "compare") out.view = view;
  if (q.get("render") === "2d") out.render = "2d";
  const home = q.get("home");
  if (home && /^[a-z_]+$/.test(home)) out.home = home;
  if (q.get("lang") === "hi") out.lang = "hi";
  const meter = q.get("meter");
  if (meter === "spec" || meter === "tuned") out.meter = meter;
  return out;
}

let urlTimer: number | undefined;
function scheduleUrl(): void {
  if (typeof window === "undefined") return;
  window.clearTimeout(urlTimer);
  urlTimer = window.setTimeout(() => {
    const page: PageKey = pageForPath(window.location.pathname)?.key ?? "home";
    const keep = new URLSearchParams(window.location.search);
    const q = new URLSearchParams();
    q.set("gap", String(state.pct));
    if (page === "home" && state.baseline !== initial.baseline) q.set("base", state.baseline);
    if ((page === "home" || page === "household") && !state.playing && Math.floor(state.minute) !== initial.minute) q.set("t", minuteToClock(state.minute));
    if (page === "home" && state.view !== initial.view) q.set("view", state.view);
    if (state.render === "2d") q.set("render", "2d");
    if (page === "household" && state.home !== initial.home) q.set("home", state.home);
    if (page === "household" && state.lang !== initial.lang) q.set("lang", state.lang);
    if (page === "results" && state.meter !== initial.meter) q.set("meter", state.meter);
    if (keep.get("perf") === "off") q.set("perf", "off"); // testing switch, kept as typed
    const qs = q.toString();
    const url = `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`;
    window.history.replaceState(window.history.state, "", url);
  }, 400);
}

/** The address of another page, carrying the chosen shortfall. */
export function pageHref(path: string, extra?: Record<string, string>): string {
  const q = new URLSearchParams({ gap: String(state.pct), ...extra });
  if (state.render === "2d") q.set("render", "2d");
  if (typeof window !== "undefined" && new URLSearchParams(window.location.search).get("perf") === "off") q.set("perf", "off");
  const [p, hash] = path.split("#");
  return `${p}?${q.toString()}${hash ? `#${hash}` : ""}`;
}

/** Hook: the same, re-computed when the shortfall changes. */
export function usePageHref(path: string, extra?: Record<string, string>): string {
  useStore((s) => s.pct);
  useStore((s) => s.render);
  return pageHref(path, extra);
}

// back and forward: the address is the truth again (e.g. ?gap=30 on an earlier page)
if (typeof window !== "undefined") {
  onLocation(() => {
    const next = readUrl(state);
    state = { ...next, playing: state.playing, hoverHome: null };
    listeners.forEach((l) => l());
    scheduleUrl();
  });
}

/** The hero's action: rewind to 18:30, play, and bring the split evening into view. */
export function jumpToEvening(reduced: boolean): void {
  setState({ minute: 0, playing: true });
  document.getElementById("evening")?.scrollIntoView({ behavior: reduced ? "auto" : "smooth" });
}
