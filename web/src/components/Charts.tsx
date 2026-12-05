// Hand-built SVG charts: a line chart over x, interval (P10 to P90) rows, and their legends.
// Every chart has axis titles with units, a legend for more than one series, a caption (set by the
// section) and a hover or tap tooltip with the exact value. Colours come from CSS classes on the
// marks (tokens only); text stays ink or muted.
import { useState, type PointerEvent, type ReactNode } from "react";
import { int, useSize } from "../lib/util";

export interface Series {
  key: string;
  label: string;
  values: (number | null)[];
  cls: string; // stroke class, e.g. "mark--m-fg"
  step?: boolean;
  width?: number;
}

export interface Marker {
  x: number;
  label: string;
  cls?: string;
}

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

export function ticks(max: number, n = 4): number[] {
  const step = max / n;
  return Array.from({ length: n + 1 }, (_, k) => k * step);
}

export function LineChart({
  series,
  xLabels,
  height = 260,
  yMax,
  yMin = 0,
  yFormat = (v: number) => String(Math.round(v)),
  valueFormat,
  band,
  markers = [],
  playhead,
  label,
  xTitle,
  yTitle,
  xTicks,
}: {
  xTicks?: number[];
  series: Series[];
  xLabels: string[]; // one label per x index (clock times, or shortfall depths)
  height?: number;
  yMax?: number;
  yMin?: number;
  yFormat?: (v: number) => string; // tick labels
  valueFormat?: (v: number) => string; // the exact value in the tooltip (defaults to the tick format)
  band?: [number, number];
  markers?: Marker[];
  playhead?: number;
  label: string;
  xTitle: string;
  yTitle: string;
}) {
  const [ref, size] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const W = Math.max(280, size.width);
  const H = height;
  const m = { l: 60, r: 14, t: 30, b: 28 };
  const n = xLabels.length;
  const all = series.flatMap((s) => s.values.filter((v): v is number => v !== null && Number.isFinite(v)));
  const top = yMax ?? niceMax(Math.max(...all, 0) * 1.05);
  const X = (i: number) => m.l + (i / Math.max(1, n - 1)) * (W - m.l - m.r);
  const Y = (v: number) => m.t + (1 - (v - yMin) / (top - yMin)) * (H - m.t - m.b);
  const fmt = valueFormat ?? yFormat;
  const path = (s: Series) => {
    let d = "";
    let pen = false;
    s.values.forEach((v, i) => {
      if (v === null || !Number.isFinite(v)) {
        pen = false;
        return;
      }
      const x = X(i);
      const y = Y(v);
      if (!pen) d += `M${x.toFixed(1)},${y.toFixed(1)}`;
      else if (s.step) d += `H${x.toFixed(1)}V${y.toFixed(1)}`;
      else d += `L${x.toFixed(1)},${y.toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  const yt = ticks(top - yMin).map((t) => t + yMin);
  const xt: number[] = [];
  xLabels.forEach((c, i) => {
    if (c.endsWith(":00") || c.endsWith(":30")) xt.push(i);
  });
  const base = xTicks ?? xt;
  const thin = W < 560 && base.length > 6 ? base.filter((_, k) => k % 2 === 0) : base;
  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * W;
    if (x < m.l - 6 || x > W - m.r + 6) return setHover(null);
    setHover(Math.max(0, Math.min(n - 1, Math.round(((x - m.l) / (W - m.l - m.r)) * (n - 1)))));
  };
  const hx = hover === null ? 0 : X(hover);
  const marks = hover === null ? [] : markers.filter((mk) => mk.x === hover);
  return (
    <div ref={ref} className="chart">
      <svg
        width={W}
        height={H}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={label}
        onPointerMove={onMove}
        onPointerDown={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {band && <rect className="chart__band" x={X(band[0])} y={m.t} width={X(band[1]) - X(band[0])} height={H - m.t - m.b} />}
        {yt.map((t) => (
          <g key={t}>
            <line className="chart__grid" x1={m.l} x2={W - m.r} y1={Y(t)} y2={Y(t)} />
            <text className="chart__axis" x={m.l - 8} y={Y(t)} dy="0.32em" textAnchor="end">
              {yFormat(t)}
            </text>
          </g>
        ))}
        <text className="chart__title-axis" x={0} y={12}>
          {yTitle}
        </text>
        {thin.map((i) => (
          <g key={i}>
            <line className="chart__tick" x1={X(i)} x2={X(i)} y1={H - m.b} y2={H - m.b + 4} />
            <text className="chart__axis" x={X(i)} y={H - m.b + 17} textAnchor={i === 0 && X(i) < m.l + 16 ? "start" : i === n - 1 && X(i) > W - m.r - 16 ? "end" : "middle"}>
              {xLabels[i]}
            </text>
          </g>
        ))}
        <line className="chart__baseline" x1={m.l} x2={W - m.r} y1={H - m.b} y2={H - m.b} />
        {series.map((s) => (
          <path key={s.key} className={`chart__line ${s.cls}`} d={path(s)} style={s.width ? { strokeWidth: s.width } : undefined} />
        ))}
        {markers.map((mk, k) => {
          const right = X(mk.x) > W - m.r - 130;
          return (
            <g key={k} className={`chart__marker ${mk.cls ?? ""}`}>
              <line x1={X(mk.x)} x2={X(mk.x)} y1={m.t} y2={H - m.b} />
              <text x={X(mk.x) + (right ? -4 : 4)} y={m.t + 12 + (k % 2) * 14} textAnchor={right ? "end" : "start"}>
                {mk.label}
              </text>
            </g>
          );
        })}
        {playhead !== undefined && <line className="chart__playhead" x1={X(playhead)} x2={X(playhead)} y1={m.t} y2={H - m.b} />}
        {hover !== null && (
          <g className="chart__hover" aria-hidden="true">
            <line x1={hx} x2={hx} y1={m.t} y2={H - m.b} />
            {series.map((s) => {
              const v = s.values[hover];
              return v === null || v === undefined || !Number.isFinite(v) ? null : <circle key={s.key} className={`chart__dot ${s.cls}`} cx={hx} cy={Y(v)} r={4} />;
            })}
          </g>
        )}
      </svg>
      <p className="chart__xtitle" style={{ paddingLeft: `${m.l}px` }}>
        {xTitle}
      </p>
      {hover !== null && (
        <div className="chart__tip" role="status" style={{ left: `${Math.min(Math.max(hx, 90), W - 90)}px` }}>
          <strong className="num">{xLabels[hover]}</strong>
          {series.map((s) => {
            const v = s.values[hover];
            return (
              <span key={s.key} className="chart__tip-row">
                <svg width="14" height="8" aria-hidden="true">
                  <line className={`chart__line ${s.cls}`} x1="1" x2="13" y1="4" y2="4" />
                </svg>
                {s.label}: <span className="num">{v === null || v === undefined || !Number.isFinite(v) ? "n/a" : fmt(v)}</span>
              </span>
            );
          })}
          {marks.map((mk, k) => (
            <span key={k} className="chart__tip-row muted">
              {mk.label}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export type LegendItem = { cls: string; label: ReactNode; kind?: "line" | "band" | "marker" | "swatch" };

export function Legend({ items, label = "legend" }: { items: LegendItem[]; label?: string }) {
  return (
    <ul className="chart-legend" aria-label={label}>
      {items.map((it, k) => (
        <li key={k}>
          {it.kind === "band" ? (
            <span className={`chart-legend__band ${it.cls}`} aria-hidden="true" />
          ) : it.kind === "swatch" ? (
            <span className={`swatch ${it.cls}`} aria-hidden="true" />
          ) : it.kind === "marker" ? (
            <svg width="10" height="14" aria-hidden="true" className={`chart__marker ${it.cls}`}>
              <line x1="5" x2="5" y1="1" y2="13" />
            </svg>
          ) : (
            <svg width="18" height="10" aria-hidden="true">
              <line className={`chart__line ${it.cls}`} x1="1" x2="17" y1="5" y2="5" />
            </svg>
          )}
          {it.label}
        </li>
      ))}
    </ul>
  );
}

/** How to read the interval charts: the bar is P10 to P90, the dot is P50. */
export function IntervalKey({ summers }: { summers?: number }) {
  return (
    <figure className="interval-key">
      <svg width="190" height="34" viewBox="0 0 190 34" aria-hidden="true">
        <g className="interval__mark mark--m-key" transform="translate(0 22)">
          <line x1={30} x2={160} y1={0} y2={0} />
          <line className="interval__cap" x1={30} x2={30} y1={-6} y2={6} />
          <line className="interval__cap" x1={160} x2={160} y1={-6} y2={6} />
          <circle cx={88} cy={0} r={5} />
        </g>
        <text className="chart__axis" x={30} y={9} textAnchor="middle">
          P10
        </text>
        <text className="chart__axis" x={88} y={9} textAnchor="middle">
          P50
        </text>
        <text className="chart__axis" x={160} y={9} textAnchor="middle">
          P90
        </text>
      </svg>
      <figcaption>
        Each bar runs from P10 to P90 across {summers ? `the ${int(summers)}` : "the"} simulated summers: 8 summers in 10 fall inside it. The dot is P50, the median
        summer. Point at or tap a bar for the exact values.
      </figcaption>
    </figure>
  );
}

/** One metric: P10 to P90 bar and the median dot for each method, on a shared axis from zero. */
export function IntervalRow({
  title,
  caption,
  xTitle,
  rows,
  format,
  max,
}: {
  title: string;
  caption: string;
  xTitle: string;
  rows: { label: string; cls: string; q: { p10: number; p50: number; p90: number } | undefined }[];
  format: (v: number) => string;
  max?: number;
}) {
  const [ref, size] = useSize<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const W = Math.max(240, size.width);
  const narrow = W < 420;
  const labelW = narrow ? 0 : 118;
  const rowH = narrow ? 40 : 30;
  const top0 = 22; // room for the "method" title
  const plotH = rows.length * rowH;
  const H = top0 + plotH + 24;
  const top = max ?? niceMax(Math.max(...rows.map((r) => r.q?.p90 ?? 0), 0) * 1.02);
  const x0 = labelW + 10;
  const x1 = W - 12;
  const X = (v: number) => x0 + (Math.max(0, v) / (top || 1)) * (x1 - x0);
  const rowY = (k: number) => top0 + k * rowH + (narrow ? 26 : rowH / 2);
  const tip = hover === null ? null : rows[hover];
  return (
    <figure className="interval">
      <figcaption className="interval__head">
        <span className="interval__title">{title}</span>
        <span className="interval__caption">{caption}</span>
      </figcaption>
      <div className="interval__body">
        <div ref={ref} className="interval__plot">
          <svg
            width={W}
            height={H}
            viewBox={`0 0 ${W} ${H}`}
            role="img"
            aria-label={`${title}. ${rows.map((r) => (r.q ? `${r.label}: P50 ${format(r.q.p50)}, P10 ${format(r.q.p10)}, P90 ${format(r.q.p90)}` : `${r.label}: n/a`)).join("; ")}.`}
            onPointerLeave={() => setHover(null)}
          >
            <text className="chart__title-axis" x={0} y={12}>
              method
            </text>
            {ticks(top, 2).map((t) => (
              <g key={t}>
                <line className="chart__grid" x1={X(t)} x2={X(t)} y1={top0} y2={top0 + plotH} />
                <text className="chart__axis" x={X(t)} y={top0 + plotH + 16} textAnchor={t === 0 ? "start" : t === top ? "end" : "middle"}>
                  {format(t)}
                </text>
              </g>
            ))}
            {rows.map((r, k) => (
              <g key={r.label}>
                {/* a hit area the full row tall: easier to point at or tap than the mark itself */}
                <rect
                  className="interval__hit"
                  x={0}
                  y={top0 + k * rowH}
                  width={W}
                  height={rowH}
                  onPointerEnter={() => setHover(k)}
                  onPointerDown={() => setHover(k)}
                />
                {narrow ? (
                  <text className="interval__label" x={x0} y={rowY(k) - 11}>
                    {r.label}
                  </text>
                ) : (
                  <text className="interval__label" x={labelW} y={rowY(k)} dy="0.32em" textAnchor="end">
                    {r.label}
                  </text>
                )}
                {r.q ? (
                  <g className={`interval__mark ${r.cls}${hover === k ? " is-hover" : ""}`} transform={`translate(0 ${rowY(k)})`}>
                    <line x1={X(r.q.p10)} x2={Math.max(X(r.q.p90), X(r.q.p10) + 1)} y1={0} y2={0} />
                    <line className="interval__cap" x1={X(r.q.p10)} x2={X(r.q.p10)} y1={-6} y2={6} />
                    <line className="interval__cap" x1={X(r.q.p90)} x2={X(r.q.p90)} y1={-6} y2={6} />
                    <circle cx={X(r.q.p50)} cy={0} r={5} />
                  </g>
                ) : null}
              </g>
            ))}
          </svg>
          <p className="chart__xtitle" style={{ paddingLeft: `${x0}px` }}>
            {xTitle}
          </p>
          {tip && hover !== null && (
            <div className="chart__tip" role="status" style={{ left: `${Math.min(Math.max(tip.q ? X(tip.q.p50) : W / 2, 110), W - 110)}px`, top: `${rowY(hover) + 14}px`, bottom: "auto" }}>
              <strong>{tip.label}</strong>
              {tip.q ? (
                <>
                  <span className="chart__tip-row">
                    P10: <span className="num">{format(tip.q.p10)}</span>
                  </span>
                  <span className="chart__tip-row">
                    P50 (median): <span className="num">{format(tip.q.p50)}</span>
                  </span>
                  <span className="chart__tip-row">
                    P90: <span className="num">{format(tip.q.p90)}</span>
                  </span>
                </>
              ) : (
                <span>n/a</span>
              )}
            </div>
          )}
        </div>
        <dl className="interval__values">
          {rows.map((r) => (
            <div key={r.label}>
              <dt>
                <span className={`swatch swatch--${r.cls.replace("mark--", "")}`} aria-hidden="true" />
                {r.label}
              </dt>
              <dd className="num">{r.q ? `${format(r.q.p50)} (P10 ${format(r.q.p10)}, P90 ${format(r.q.p90)})` : "n/a"}</dd>
            </div>
          ))}
        </dl>
      </div>
    </figure>
  );
}
