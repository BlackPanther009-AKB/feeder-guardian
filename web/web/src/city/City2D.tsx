// Top-down canvas of the simulated district: the 2D view and the fallback when WebGL is missing or slow.
import { HOME, STATUS_VARS } from "../lib/colours";
import { useCallback, useEffect, useMemo, useRef } from "react";
import type { DecodedScenario } from "../data/load";
import type { Layout, Side } from "../data/types";
import { getState, subscribe } from "../store";
import { cssVar, useInView, useReducedMotion, useSize } from "../lib/util";
import { cityBounds, HomeIndex } from "./geometry";

export interface CityProps {
  layout: Layout;
  decoded?: DecodedScenario;
  /** single view: the side shown; compare view: the left side */
  side: Side;
  /** compare view only: the side right of the divider */
  rightSide?: Side;
  /** 0..1 position of the divider (compare view) */
  divider?: number;
  highlight?: number[];
  onHover?: (home: number | null, x: number, y: number) => void;
  onPick?: (home: number, x: number, y: number) => void;
  label: string;
  /** hero: everything lit, slow drift */
  hero?: boolean;
  /** 3D only: show the camera preset buttons */
  showPresets?: boolean;
}

const STATUS_TOKENS = STATUS_VARS;

export default function City2D({ layout, decoded, side, rightSide, divider = 0.5, highlight, onHover, onPick, label, hero }: CityProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [wrapRef, size] = useSize<HTMLDivElement>();
  const [viewRef, inView] = useInView<HTMLDivElement>("100px");
  const reduced = useReducedMotion();
  const bounds = useMemo(() => cityBounds(layout), [layout]);
  const index = useMemo(() => new HomeIndex(layout), [layout]);
  const frameA = useRef(new Uint8Array(layout.n_homes));
  const frameB = useRef(new Uint8Array(layout.n_homes));
  const colours = useRef<string[]>([]);
  const xf = useRef({ s: 1, ox: 0, oy: 0 });

  const draw = useCallback(
    (time: number) => {
      const cv = canvasRef.current;
      if (!cv || size.width === 0) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const W = Math.round(size.width * dpr);
      const H = Math.round(size.height * dpr);
      if (cv.width !== W || cv.height !== H) {
        cv.width = W;
        cv.height = H;
      }
      const ctx = cv.getContext("2d");
      if (!ctx) return;
      if (colours.current.length === 0) colours.current = STATUS_TOKENS.map(cssVar);
      const pad = 12 * dpr;
      const top = hero ? H * 0.5 : pad; // the hero keeps its upper half calm for the text
      const s = Math.min((W - 2 * pad) / (bounds.maxX - bounds.minX), (H - top - pad) / (bounds.maxZ - bounds.minZ));
      const ox = (W - s * (bounds.maxX - bounds.minX)) / 2 - bounds.minX * s;
      const oy = top + (H - top - pad - s * (bounds.maxZ - bounds.minZ)) / 2 - bounds.minZ * s;
      xf.current = { s: s / dpr, ox: ox / dpr, oy: oy / dpr };
      ctx.fillStyle = cssVar("--data-ground");
      ctx.fillRect(0, 0, W, H);

      // feeder lines
      ctx.strokeStyle = cssVar("--data-line");
      ctx.globalAlpha = 0.55;
      ctx.lineWidth = Math.max(1, 0.25 * s);
      ctx.beginPath();
      for (const f of layout.feeders) {
        f.trunk.forEach(([x, z], i) => (i ? ctx.lineTo(ox + x * s, oy + z * s) : ctx.moveTo(ox + x * s, oy + z * s)));
        for (const [x1, z1, x2, z2] of f.taps) {
          ctx.moveTo(ox + x1 * s, oy + z1 * s);
          ctx.lineTo(ox + x2 * s, oy + z2 * s);
        }
      }
      ctx.stroke();
      ctx.globalAlpha = 1;

      const minute = getState().minute;
      const h = layout.homes;
      const blinkOn = reduced || !getState().playing || Math.floor(time / 260) % 2 === 0;
      const paint = (frame: Uint8Array | null, clipX0: number, clipX1: number) => {
        ctx.save();
        ctx.beginPath();
        ctx.rect(clipX0, 0, clipX1 - clipX0, H);
        ctx.clip();
        for (let st = 0; st < 4; st++) {
          ctx.fillStyle = st === 2 && !blinkOn ? colours.current[1] : colours.current[st];
          for (let i = 0; i < layout.n_homes; i++) {
            if ((frame ? frame[i] : 0) !== st) continue;
            const w = Math.max(1, h.w[i] * s);
            const d = Math.max(1, h.d[i] * s);
            ctx.fillRect(ox + h.x[i] * s - w / 2, oy + h.z[i] * s - d / 2, w, d);
          }
        }
        ctx.restore();
      };
      const fa = decoded && !hero ? decoded.frame(side, minute, frameA.current) : null;
      if (rightSide && decoded && !hero) {
        const fb = decoded.frame(rightSide, minute, frameB.current);
        const xd = divider * W;
        paint(fa, 0, xd);
        paint(fb, xd, W);
      } else {
        paint(fa, 0, W);
      }

      // transformers with their load ring (share of rating)
      const loadA = decoded && !hero ? decoded.loadingRow(side, minute) : null;
      const loadB = decoded && rightSide && !hero ? decoded.loadingRow(rightSide, minute) : null;
      const r = Math.max(2.5 * dpr, 1.4 * s);
      for (let j = 0; j < layout.n_dts; j++) {
        const x = ox + layout.dts.x[j] * s;
        const y = oy + layout.dts.z[j] * s;
        const load = loadB && x > divider * W ? loadB[j] : loadA ? loadA[j] : 0;
        ctx.fillStyle = cssVar("--color-paper-3");
        ctx.fillRect(x - r * 0.45, y - r * 0.45, r * 0.9, r * 0.9);
        if (load > 0) {
          ctx.strokeStyle = load > 100 ? cssVar(HOME.over) : cssVar("--color-ink-2");
          ctx.lineWidth = Math.max(1, dpr * 1.2);
          ctx.beginPath();
          ctx.arc(x, y, r, -Math.PI / 2, -Math.PI / 2 + (Math.min(load, 100) / 100) * Math.PI * 2);
          ctx.stroke();
        }
      }
      // substation
      ctx.fillStyle = cssVar("--color-ink-2");
      const sx = ox + layout.substation.x * s;
      const sz = oy + layout.substation.z * s;
      ctx.fillRect(sx - 2.2 * s, sz - 1.4 * s, 4.4 * s, 2.8 * s);

      if (highlight?.length) {
        ctx.strokeStyle = cssVar("--color-ink");
        ctx.lineWidth = 1.5 * dpr;
        for (const i of highlight) {
          ctx.beginPath();
          ctx.arc(ox + h.x[i] * s, oy + h.z[i] * s, Math.max(5 * dpr, 2.2 * s), 0, Math.PI * 2);
          ctx.stroke();
        }
      }
    },
    [bounds, decoded, divider, highlight, hero, layout, reduced, rightSide, side, size.height, size.width],
  );

  // redraw on state changes; keep a frame loop only while tripped homes may blink on screen
  useEffect(() => {
    if (!inView) return;
    let raf = 0;
    const loop = (t: number) => {
      draw(t);
      if (getState().playing && !reduced) raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    const unsub = subscribe(() => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(loop);
    });
    return () => {
      cancelAnimationFrame(raf);
      unsub();
    };
  }, [draw, inView, reduced]);

  const toWorld = (e: React.PointerEvent) => {
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const { s, ox, oy } = xf.current;
    return { x: (e.clientX - rect.left - ox) / s, z: (e.clientY - rect.top - oy) / s };
  };

  return (
    <div ref={viewRef} className="city city--2d">
      <div ref={wrapRef} className="city__frame">
        <canvas
          ref={canvasRef}
          role="img"
          aria-label={label}
          onPointerMove={(e) => {
            if (!onHover) return;
            const p = toWorld(e);
            onHover(index.nearest(p.x, p.z, 1.6), e.clientX, e.clientY);
          }}
          onPointerLeave={() => onHover?.(null, 0, 0)}
          onClick={(e) => {
            if (!onPick) return;
            const p = toWorld(e as unknown as React.PointerEvent);
            const i = index.nearest(p.x, p.z, 1.6);
            if (i !== null) onPick(i, e.clientX, e.clientY);
          }}
        />
      </div>
    </div>
  );
}
