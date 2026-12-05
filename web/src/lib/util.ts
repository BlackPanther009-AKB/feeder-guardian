// Formatting, theme tokens and small browser hooks.
import { useEffect, useRef, useState, type RefObject } from "react";

// ---------------------------------------------------------------------------
// Numbers (every value comes from the data files; these only format it)
// ---------------------------------------------------------------------------
/**
 * Round half to even, the way Python's report formats numbers, so the site shows the same
 * figure as README.md and results/REPORT.md (a median of 1,000 summers is often x.5).
 */
export function roundHalfEven(n: number, d = 0): number {
  const f = 10 ** d;
  const x = n * f;
  const r = Math.round(x);
  return (Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r) / f;
}
const intFmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
export const int = (n: number | null | undefined): string =>
  n == null || !Number.isFinite(n) ? "n/a" : intFmt.format(roundHalfEven(n));
export const dec = (n: number | null | undefined, d = 1): string =>
  n == null || !Number.isFinite(n)
    ? "n/a"
    : new Intl.NumberFormat("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }).format(roundHalfEven(n, d));
/** share (0..1) as a percentage */
export const pct = (share: number | null | undefined, d = 0): string =>
  share == null || !Number.isFinite(share) ? "n/a" : `${dec(share * 100, d)}%`;
/** a ratio above 1 as "+x%" (e.g. 1.017 -> +1.7%) */
export const overPct = (ratio: number, d = 1): string => `${ratio >= 1 ? "+" : ""}${dec((ratio - 1) * 100, d)}%`;
export const signedPct = (share: number, d = 1): string => `${share >= 0 ? "+" : ""}${dec(share * 100, d)}%`;

// ---------------------------------------------------------------------------
// Theme tokens (colours live only in styles/tokens.css)
// ---------------------------------------------------------------------------
export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

let probe: CanvasRenderingContext2D | null = null;
const rgbCache = new Map<string, [number, number, number]>();
/** A colour token as linear-free sRGB 0..1 (for WebGL), read through a 1 px canvas. */
export function tokenRGB(name: string): [number, number, number] {
  const hit = rgbCache.get(name);
  if (hit) return hit;
  if (!probe) {
    const c = document.createElement("canvas");
    c.width = c.height = 1;
    probe = c.getContext("2d", { willReadFrequently: true });
  }
  if (!probe) return [1, 1, 1];
  probe.clearRect(0, 0, 1, 1);
  probe.fillStyle = cssVar(name) || "transparent";
  probe.fillRect(0, 0, 1, 1);
  const d = probe.getImageData(0, 0, 1, 1).data;
  const rgb: [number, number, number] = [d[0] / 255, d[1] / 255, d[2] / 255];
  rgbCache.set(name, rgb);
  return rgb;
}

// ---------------------------------------------------------------------------
// Hooks
// ---------------------------------------------------------------------------
export function useMedia(query: string): boolean {
  const [m, setM] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setM(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return m;
}

export const useReducedMotion = () => useMedia("(prefers-reduced-motion: reduce)");

/** true while the element is within `margin` of the viewport */
export function useInView<T extends Element>(margin = "200px"): [RefObject<T | null>, boolean] {
  const ref = useRef<T>(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setInView(e.isIntersecting), { rootMargin: margin });
    io.observe(el);
    return () => io.disconnect();
  }, [margin]);
  return [ref, inView];
}

/** Becomes true the first time the element comes near the viewport, then stays true. */
export function useSeen<T extends Element>(margin = "600px"): [RefObject<T | null>, boolean] {
  const [ref, inView] = useInView<T>(margin);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (inView) setSeen(true);
  }, [inView]);
  return [ref, seen];
}

export function useSize<T extends Element>(): [RefObject<T | null>, { width: number; height: number }] {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => {
      const r = e.contentRect;
      setSize((s) => (s.width === r.width && s.height === r.height ? s : { width: r.width, height: r.height }));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, size];
}

let webglOk: boolean | null = null;
/** WebGL is available and the device is not obviously too weak for two 9,450-building scenes. */
export function canUse3D(): boolean {
  if (webglOk !== null) return webglOk;
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    webglOk = !!gl;
    const nav = navigator as Navigator & { deviceMemory?: number };
    if (webglOk && nav.deviceMemory !== undefined && nav.deviceMemory < 2) webglOk = false;
  } catch {
    webglOk = false;
  }
  return webglOk;
}
