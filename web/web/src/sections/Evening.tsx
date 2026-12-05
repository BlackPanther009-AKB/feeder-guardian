// Section 2: the split evening. The same simulated district twice: today’s answer and Feeder Guardian.
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import City2D from "../city/City2D";
import { CLASS_WORDS } from "../city/geometry";
import { Segmented, Slider } from "../components/Controls";
import { useScenario, type DecodedScenario } from "../data/load";
import type { PresetKey } from "../city/cameraSync";
import { navigate } from "../router";
import type { Baseline, Layout, Manifest, Side } from "../data/types";
import { canUse3D, int, pct as fmtPct, useMedia } from "../lib/util";
import { MAX_MINUTE, minuteToClock, pageHref, PCTS, setState, SPEEDS, useStore, getState } from "../store";

const City3D = lazy(() => import("../city/City3D"));

const BASELINE_WORDS: Record<Baseline, string> = { rotation: "even rotation", poorest_first: "poorest‑first" };
const methodNote = (b: Baseline, m?: Manifest) =>
  b === "rotation"
    ? `transformers switched off in turns${m ? ` of ${m.settings.rotation_slot_min} minutes` : ""}`
    : "the poorest feeders’ transformers switched off first";

// one scheme everywhere: the word and colour for each status (0 lit, 1 limited, 2 paused by its own meter, 3 cut by the utility)
export const STATUS_LABEL = ["lit", "limited", "paused by its own meter", "dark, cut off by the utility"];
const COUNTER_LABEL: Record<"lit" | "trimmed" | "tripped", string> = { lit: "lit", trimmed: "limited", tripped: "paused" };

/** What limit a home has this minute, in words (read from the stage grid and the manifest's stages). */
function limitWords(d: DecodedScenario, layout: Layout, manifest: Manifest | undefined, side: Side, i: number, minute: number): string {
  if (side !== "lifeline") return "no per-home limit (whole transformers are switched off instead)";
  if (layout.homes.critical[i]) return "no limit (a critical connection)";
  const code = d.stageRow(minute)[layout.homes.dt[i]];
  if (code === 0) return "no limit this minute";
  if (code === 5) return `${manifest ? manifest.settings.soft_limit_kw.toFixed(1) : "soft"} kW limit (soft landing after the stage)`;
  const st = manifest?.stages.find((x) => x.number === code);
  return st ? `${st.limit_kw.toFixed(1)} kW limit (stage ${code})` : `stage ${code}`;
}

export function exampleHomes(d?: DecodedScenario): Map<number, string> {
  const m = new Map<number, string>();
  if (!d) return m;
  for (const [k, h] of Object.entries(d.sc.households)) m.set(h.home, k);
  return m;
}

function StageBadge({ d, minute }: { d?: DecodedScenario; minute: number }) {
  if (!d) return null;
  const row = d.stageRow(minute);
  const counts = [0, 0, 0, 0, 0, 0];
  row.forEach((c) => counts[c]++);
  const staged = [1, 2, 3, 4].filter((s) => counts[s] > 0);
  const total = row.length;
  if (staged.length === 0 && counts[5] > 0) {
    return <p className="badge">soft landing on {int(counts[5])} of {int(total)} transformers</p>;
  }
  if (staged.length === 0) return <p className="badge badge--quiet">no limit on any transformer</p>;
  return (
    <p className="badge">
      {staged.map((s, k) => (
        <span key={s}>
          {k > 0 ? ", " : ""}
          stage {s} on {int(counts[s])} of {int(total)} transformers
        </span>
      ))}
    </p>
  );
}

/** One side's head: its name, the dark-home count set large, and its note or stage badge. */
function SideHead({ d, side, minute, title, note }: { d?: DecodedScenario; side: Side; minute: number; title: string; note: React.ReactNode }) {
  const t = Math.min(minute, (d?.sc.minutes ?? 1) - 1);
  const dark = d ? d.sc.counters[side].dark[t] : undefined;
  return (
    <div className="side-head">
      <h3>{title}</h3>
      <p className={`side-head__figure${dark ? " is-dark" : ""}`}>
        <span className="num">{dark === undefined ? "…" : int(dark)}</span> <span className="side-head__unit">{dark === 1 ? "home dark" : "homes dark"}</span>
      </p>
      <div className="side-head__note">{note}</div>
    </div>
  );
}

function CounterRow({ d, side, minute }: { d?: DecodedScenario; side: Side; minute: number }) {
  const t = Math.min(Math.floor(minute), (d?.sc.minutes ?? 1) - 1);
  const c = d?.sc.counters[side];
  const v = (k: keyof NonNullable<typeof c>) => (c ? c[k][t] : undefined);
  const dark = v("dark") ?? 0;
  const lowShare = dark > 0 ? (v("dark_low_income") ?? 0) / dark : null;
  return (
    <dl className="counters">
      {(["tripped", "trimmed", "lit"] as const).map((k) => (
        <div key={k} className={`counter counter--${k}`}>
          <dt>
            <span className={`swatch swatch--${k}`} aria-hidden="true" />
            {COUNTER_LABEL[k]}
          </dt>
          <dd className="num">{c ? int(v(k)) : "…"}</dd>
        </div>
      ))}
      <div className="counter counter--share">
        <dt>low‑income share of the dark</dt>
        <dd className="num">{c ? (lowShare === null ? "no home dark" : fmtPct(lowShare)) : "…"}</dd>
      </div>
    </dl>
  );
}

export default function Evening({ layout, manifest }: { layout?: Layout; manifest?: Manifest }) {
  const pctV = useStore((s) => s.pct);
  const baseline = useStore((s) => s.baseline);
  const minute = useStore((s) => Math.floor(s.minute));
  const playing = useStore((s) => s.playing);
  const speed = useStore((s) => s.speed);
  const view = useStore((s) => s.view);
  const render = useStore((s) => s.render);
  const narrow = useMedia("(max-width: 60rem)");
  const { data: d, error, loading } = useScenario(pctV, layout);
  const [divider, setDivider] = useState(0.5);
  const [camera, setCamera] = useState<PresetKey>("district");
  const [hover, setHover] = useState<{ i: number; x: number; y: number } | null>(null);
  const [picked, setPicked] = useState<{ i: number; x: number; y: number } | null>(null);
  const webgl = useMemo(() => typeof window !== "undefined" && canUse3D(), []);
  const use3D = webgl && render === "3d";
  const examples = useMemo(() => exampleHomes(d), [d]);
  const highlight = useMemo(() => [...examples.keys()], [examples]);
  const effectiveView = narrow ? "compare" : view;

  useEffect(() => {
    if (getState().minute > MAX_MINUTE) setState({ minute: MAX_MINUTE });
  }, [d]);

  // a pinned tooltip belongs to a spot on the screen: scrolling or Escape closes it
  useEffect(() => {
    if (!picked) return;
    const y0 = window.scrollY;
    const onScroll = () => Math.abs(window.scrollY - y0) > 40 && setPicked(null);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setPicked(null);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("keydown", onKey);
    };
  }, [picked]);

  const sc = d?.sc;
  const clock = minuteToClock(minute);
  const windowText = sc ? `${sc.clock[sc.window[0]]} to ${sc.clock[sc.window[1]]}` : "";
  const inWindow = sc ? minute >= sc.window[0] && minute < sc.window[1] : false;

  // a click or tap: an example home opens its story; any other home pins its tooltip (how a phone sees it)
  const pick = (i: number, x: number, y: number) => {
    const key = examples.get(i);
    if (key) {
      setState({ home: key, playing: false });
      navigate(pageHref("/household", { home: key }));
    } else setPicked({ i, x, y });
  };

  const cityProps = {
    layout: layout!,
    decoded: d,
    highlight,
    onHover: (i: number | null, x: number, y: number) => setHover(i === null ? null : { i, x, y }),
    onPick: pick,
  };
  const City = use3D ? City3D : City2D;
  const describe = (side: Side) => {
    if (!sc) return "";
    const c = sc.counters[side];
    const t = Math.min(minute, sc.minutes - 1);
    return `${sc.titles[side]} at ${clock}: ${int(c.dark[t])} homes cut off by the utility, ${int(c.tripped[t])} paused by their own meter, ${int(
      c.trimmed[t],
    )} limited, ${int(c.lit[t])} lit.`;
  };
  const status = (side: Side, i: number) => (d ? STATUS_LABEL[d.frame(side, minute)[i]] : "");
  const limit = (side: Side, i: number) => (d && layout ? limitWords(d, layout, manifest, side, i, minute) : "");
  const wait = manifest?.settings.meter.tuned.reconnect_min;
  const todayTitle = `today: ${BASELINE_WORDS[baseline]}`;

  return (
    <section id="evening" className="section section--evening" aria-labelledby="evening-h">
      <div className="container">
        <header className="head head--stack">
          <h2 id="evening-h">the same evening, twice</h2>
          <p className="lead">
            {sc
              ? `A ${sc.pct}% shortfall from ${windowText} in the simulated district, every one of ${int(layout?.n_homes)} connections followed minute by minute.`
              : "Loading the simulated evening."}
          </p>
        </header>

        <div className="workbench">
          <div className="controls" role="group" aria-label="the shortfall and today’s answer">
            <Slider
              label="shortfall"
              min={PCTS[0]}
              max={PCTS[PCTS.length - 1]}
              step={5}
              value={pctV}
              onChange={(v) => setState({ pct: v })}
              valueText={`${pctV} percent shortfall`}
              readout={`${pctV}%${loading ? " …" : ""}`}
            />
            <Segmented<Baseline>
              label="today’s answer"
              value={baseline}
              onChange={(v) => setState({ baseline: v })}
              options={[
                { value: "rotation", label: "even rotation" },
                { value: "poorest_first", label: "poorest‑first" },
              ]}
            />
          </div>

          <div className="timebar" role="group" aria-label="time of the evening">
            <button
              type="button"
              className="btn btn--secondary btn--icon"
              aria-pressed={playing}
              onClick={() => {
                const s = getState();
                setState({ playing: !s.playing, minute: !s.playing && s.minute >= MAX_MINUTE ? 0 : s.minute });
              }}
            >
              <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                {playing ? <path d="M4 3h3v10H4zM9 3h3v10H9z" fill="currentColor" /> : <path d="M4 2.5v11l9-5.5z" fill="currentColor" />}
              </svg>
              <span>{playing ? "pause" : "play the evening"}</span>
            </button>
            <Slider
              label="time"
              min={0}
              max={MAX_MINUTE}
              step={1}
              value={Math.min(minute, MAX_MINUTE)}
              onChange={(v) => setState({ minute: v, playing: false })}
              valueText={`${clock}${inWindow ? ", during the shortfall" : ""}`}
              readout={<span className={inWindow ? "clock clock--live" : "clock"}>{clock}</span>}
            >
              {sc && (
                <span
                  className="timebar__window"
                  aria-hidden="true"
                  style={{
                    left: `${(sc.window[0] / MAX_MINUTE) * 100}%`,
                    width: `${((Math.min(sc.window[1], MAX_MINUTE) - sc.window[0]) / MAX_MINUTE) * 100}%`,
                  }}
                />
              )}
            </Slider>
          </div>

          <div className="stage-row">
            {effectiveView === "split" ? (
              <div className="pair">
                <figure className="panel">
                  <figcaption>
                    <SideHead d={d} side={baseline} minute={minute} title={todayTitle} note={<p className="panel__note">{methodNote(baseline, manifest)}</p>} />
                  </figcaption>
                  {layout && (
                    <Suspense fallback={<div className="city city--loading" />}>
                      <City {...cityProps} side={baseline} label={describe(baseline)} />
                    </Suspense>
                  )}
                  <CounterRow d={d} side={baseline} minute={minute} />
                </figure>
                <figure className="panel panel--fg">
                  <figcaption>
                    <SideHead d={d} side="lifeline" minute={minute} title="feeder guardian" note={<StageBadge d={d} minute={minute} />} />
                  </figcaption>
                  {layout && (
                    <Suspense fallback={<div className="city city--loading" />}>
                      <City {...cityProps} side="lifeline" label={describe("lifeline")} />
                    </Suspense>
                  )}
                  <CounterRow d={d} side="lifeline" minute={minute} />
                </figure>
              </div>
            ) : (
              <figure className="panel panel--compare">
                <figcaption className="compare-heads">
                  <SideHead d={d} side={baseline} minute={minute} title={`left, ${todayTitle}`} note={<p className="panel__note">{methodNote(baseline, manifest)}</p>} />
                  <SideHead d={d} side="lifeline" minute={minute} title="right, feeder guardian" note={<StageBadge d={d} minute={minute} />} />
                </figcaption>
                {layout && (
                  <div className="compare">
                    <Suspense fallback={<div className="city city--loading" />}>
                      <City {...cityProps} side={baseline} rightSide="lifeline" divider={divider} label={`${describe(baseline)} ${describe("lifeline")}`} />
                    </Suspense>
                    <div className="compare__line" style={{ transform: `translateX(${divider * 100}cqw)` }} aria-hidden="true" />
                    <input
                      className="compare__handle"
                      type="range"
                      min={0.05}
                      max={0.95}
                      step={0.01}
                      value={divider}
                      aria-label="divider between today and Feeder Guardian"
                      aria-valuetext={`${Math.round(divider * 100)}% today`}
                      onChange={(e) => setDivider(Number(e.target.value))}
                    />
                  </div>
                )}
                <div className="pair pair--counters">
                  <div>
                    <p className="counters__label">{todayTitle}</p>
                    <CounterRow d={d} side={baseline} minute={minute} />
                  </div>
                  <div>
                    <p className="counters__label">feeder guardian</p>
                    <CounterRow d={d} side="lifeline" minute={minute} />
                  </div>
                </div>
              </figure>
            )}
          </div>

          <div className="subcontrols" role="group" aria-label="how the evening is drawn">
            {use3D && layout && (
              <Segmented<PresetKey>
                label="camera"
                value={camera}
                onChange={(key) => {
                  setCamera(key);
                  const el = document.querySelector("#evening .city");
                  const r = el?.getBoundingClientRect();
                  // the camera helper is part of the 3D bundle: load it only when a preset is used
                  import("../city/cameraSync").then(({ presetPose, requestPose }) =>
                    requestPose(presetPose(layout, key, r ? r.width / Math.max(1, r.height) : 16 / 9)),
                  );
                }}
                options={[
                  { value: "district" as PresetKey, label: "whole district" },
                  ...layout.feeders.map((f, k) => ({ value: `feeder-${k}` as PresetKey, label: f.name.toLowerCase() })),
                ]}
              />
            )}
            <Segmented<number>
              label="speed, evening minutes per second"
              value={speed}
              onChange={(v) => setState({ speed: v })}
              options={SPEEDS.map((s) => ({ value: s, label: `${s} min/s` }))}
            />
            {!narrow && (
              <Segmented
                label="view"
                value={effectiveView}
                onChange={(v) => setState({ view: v })}
                options={[
                  { value: "split", label: "side by side" },
                  { value: "compare", label: "slide to compare" },
                ]}
              />
            )}
            <Segmented
              label="drawing"
              value={use3D ? "3d" : "2d"}
              onChange={(v) => setState({ render: v })}
              options={[
                { value: "3d", label: "3d city", disabled: !webgl },
                { value: "2d", label: "flat map" },
              ]}
            />
          </div>

          <p className="visually-hidden" aria-live={playing ? "off" : "polite"}>
            {error ? `The evening could not be loaded (${error.message}).` : sc ? `${describe(baseline)} ${describe("lifeline")}` : ""}
          </p>
          {error && (
            <p className="error" role="alert">
              The evening could not be loaded ({error.message}).
            </p>
          )}
          <div className="legend" role="group" aria-labelledby="legend-h">
            <p id="legend-h" className="legend__title">
              what the colours mean, on both sides
            </p>
            <ul className="legend__list">
              <li>
                <span className="swatch swatch--lit" aria-hidden="true" />
                <span>
                  <strong>lit.</strong> Normal supply; nothing is switched off.
                </span>
              </li>
              <li>
                <span className="swatch swatch--trimmed" aria-hidden="true" />
                <span>
                  <strong>limited.</strong> Under a Lifeline limit, so the home keeps something switched off.
                </span>
              </li>
              <li>
                <span className="swatch swatch--tripped" aria-hidden="true" />
                <span>
                  <strong>paused by its own meter.</strong> Went over its limit, so its own meter paused it for {wait ?? "a few"} minutes (longer if it kept
                  doing so).
                </span>
              </li>
              <li>
                <span className="swatch swatch--dark" aria-hidden="true" />
                <span>
                  <strong>dark, cut off by the utility.</strong> Its whole transformer was switched off (rotation or load‑shedding).
                </span>
              </li>
            </ul>
            <p className="legend__note">
              Each transformer’s ring shows its load and turns amber when it is over its rating. Point at or tap a home for its status and its limit.
            </p>
          </div>
        </div>
      </div>

      {(hover || picked) && layout && d && (() => {
        const t = picked ?? hover!;
        const i = t.i;
        return (
          <div
            className={picked ? "tooltip tooltip--pinned" : "tooltip"}
            role={picked ? "status" : "tooltip"}
            style={{ transform: `translate(${Math.min(t.x + 14, window.innerWidth - 300)}px, ${t.y + 14}px)` }}
          >
            <strong>{CLASS_WORDS[layout.class_names[layout.homes.cls[i]]]}</strong>
            <span>
              {manifest?.district.feeders[layout.homes.feeder[i]]?.name} feeder, transformer {layout.homes.dt[i] + 1}, at {clock}
            </span>
            <span className="tooltip__row">
              <span className={`swatch swatch--${["lit", "trimmed", "tripped", "dark"][d.frame(baseline, minute)[i]]}`} aria-hidden="true" />
              <span>
                today: {status(baseline, i)}; {limit(baseline, i)}
              </span>
            </span>
            <span className="tooltip__row">
              <span className={`swatch swatch--${["lit", "trimmed", "tripped", "dark"][d.frame("lifeline", minute)[i]]}`} aria-hidden="true" />
              <span>
                feeder guardian: {status("lifeline", i)}; {limit("lifeline", i)}
              </span>
            </span>
            {examples.has(i) ? (
              <span className="tooltip__cta">click to open this home’s evening</span>
            ) : picked ? (
              <span className="tooltip__cta">Minute‑by‑minute stories are exported for the {examples.size} ringed example homes.</span>
            ) : null}
            {picked && (
              <button type="button" className="btn btn--ghost tooltip__close" onClick={() => setPicked(null)}>
                close
              </button>
            )}
          </div>
        );
      })()}
    </section>
  );
}
