// Section 3: one home’s evening, minute by minute: its meter, its appliances, its draw and its messages.
import { Title } from "../components/PagePieces";
import { useMemo } from "react";
import { LineChart, Legend } from "../components/Charts";
import { Segmented, Slider } from "../components/Controls";
import { useScenario } from "../data/load";
import type { Appliance, Household as HH, Layout, Manifest } from "../data/types";
import { dec, int } from "../lib/util";
import { getState, MAX_MINUTE, setState, useStore, type Lang } from "../store";

const STORIES: Record<string, string> = {
  bungalow_ignores_stage: "the bungalow that ignored the stage",
  bungalow_follows_stage: "a bungalow that followed it",
  middle_income_with_ac: "a middle-income home with AC",
  low_income_home: "a low-income home",
  critical_connection: "a critical connection",
};
const ORDER = Object.keys(STORIES);
const CLASS_WORDS: Record<string, string> = { low: "low-income", mid: "middle-income", upper: "upper-income", shop: "shop" };

function Icon({ group }: { group: string }) {
  const d: Record<string, string> = {
    core: "M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9V16h7v-2.1A6 6 0 0 0 12 3z",
    fridge: "M7 2h10v20H7zM7 9h10M10 4.5v2.5M10 11.5v3",
    extra: "M12 12m-1.6 0a1.6 1.6 0 1 0 3.2 0a1.6 1.6 0 1 0-3.2 0M12 10.4C10.5 6.5 11.5 3.5 14 3.6s1.8 4-.6 6.9M13.5 12.8c3.7.7 5.9 3 4.7 5.2s-4.7.3-5.6-3.3M10.6 12.9c-2.6 3-5.8 3.6-6.8 1.4s1.6-4.6 5.4-3.7",
    cooler: "M5 3h14v18H5zM8 7h8M8 10h8M8 13h8M8 17h3",
    ac1: "M3 6h18v8H3zM6 11h12M7 17l-1 3M12 17v3M17 17l1 3",
    ac2: "M3 6h18v8H3zM6 11h12M7 17l-1 3M12 17v3M17 17l1 3",
    short: "M9 2v5M15 2v5M7 7h10v4a5 5 0 0 1-10 0zM12 16v6",
  };
  return (
    <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" className="appliance__icon">
      <path d={d[group] ?? d.short} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** What the meter’s 16-character LCD shows this minute (the engine’s own text). */
function Meter({ h, t }: { h: HH; t: number }) {
  const text = h.series.meter_display[t] ?? "";
  const [l1, l2 = ""] = text.split("|");
  const over = h.series.state[t] === 2 || h.series.state[t] === 3;
  const draws = h.series.draws_kw[t];
  return (
    <figure className={`meter${over ? " meter--over" : ""}`}>
      <div className="meter__lcd" role="img" aria-label={`Meter display: ${text.replace("|", ", ")}. Drawing ${dec(draws, 2)} kilowatts.`}>
        <span className="meter__line">{l1}</span>
        <span className="meter__line">{l2 || " "}</span>
        <span className="meter__line meter__line--small">
          {dec(draws, 2)} KW {over ? "RELAY OPEN" : "RELAY CLOSED"}
        </span>
      </div>
      <figcaption>the meter’s display this minute, as the simulation recorded it</figcaption>
    </figure>
  );
}

function Appliances({ h, t }: { h: HH; t: number }) {
  const owned = h.appliances.filter((a) => a.owned);
  const st = h.series.state[t];
  const holding = h.series.tries_to_draw_kw[t] < h.series.would_draw_kw[t] - 0.01;
  const tripped = st === 2 || st === 3;
  const on = (a: Appliance) => (tripped ? false : holding ? a.fits_under_limit : true);
  return (
    <div className="appliances">
      <p className="appliances__note">
        {tripped
          ? "The meter has opened: nothing in the home has power for a few minutes."
          : holding
            ? `Keeping to the limit: groups that fit under ${h.limit_kw ?? ""} kW stay on, in priority order.`
            : h.limit_kw
              ? "Running everything it wants."
              : "No limit on this home tonight."}
      </p>
      <ol className="appliances__list">
        {owned.map((a) => (
          <li key={a.group} className={on(a) ? "appliance" : "appliance appliance--off"}>
            <Icon group={a.group} />
            <span className="appliance__words">{a.words}</span>
            <span className="appliance__kw num">{dec(a.rated_kw, 2)} kW</span>
            <span className="appliance__state">{on(a) ? "on" : "off"}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

/** Trip minutes closer than 20 minutes share one chart label. */
function mergeTrips(trips: number[]): number[][] {
  const out: number[][] = [];
  for (const t of trips) {
    const last = out[out.length - 1];
    if (last && t - last[last.length - 1] < 20) last.push(t);
    else out.push([t]);
  }
  return out;
}

function storyLine(h: HH): string {
  const trips = h.events.filter((e) => e.what.startsWith("meter tripped"));
  const back = h.events.filter((e) => e.what.startsWith("meter reconnected"));
  if (h.critical) return "A critical connection is exempt from every stage, so its evening does not change.";
  if (!h.limit_kw) return `No limit on its transformer tonight: it draws what it always draws, ${int(h.minutes_without_supply)} minutes without supply.`;
  const waits = trips.map((e, k) => (back[k] ? back[k].minute - e.minute : null)).filter((v): v is number => v !== null);
  if (trips.length) {
    return `${h.follows_stage_at_start ? "Followed the stage but misjudged its appliances and tripped" : "Ignored the stage at first and tripped"} ${trips.length} time${trips.length > 1 ? "s" : ""} (${trips
      .map((e) => e.clock)
      .join(", ")}); each time the meter waited ${waits.length ? Math.max(...waits) : 5} minutes and reconnected${
      h.follows_stage_at_end && !h.follows_stage_at_start ? ", and after that the home kept to the limit" : ""
    }. No rebate: its meter tripped.`;
  }
  return `Kept to Stage ${h.stage} (${h.limit_kw} kW) all evening: never tripped, gave up ${dec(h.gave_up_kwh, 1)} kWh and earned Rs ${dec(h.rebate_inr, 0)}.`;
}

export default function Household({ layout, manifest, primary }: { layout?: Layout; manifest?: Manifest; primary?: boolean }) {
  const pct = useStore((s) => s.pct);
  const homeKey = useStore((s) => s.home);
  const lang = useStore((s) => s.lang);
  const minute = useStore((s) => Math.floor(s.minute));
  const playing = useStore((s) => s.playing);
  const { data: d } = useScenario(pct, layout);
  const sc = d?.sc;
  const keys = useMemo(() => ORDER.filter((k) => sc?.households[k]), [sc]);
  const key = keys.includes(homeKey) ? homeKey : keys[0];
  const h = key ? sc?.households[key] : undefined;
  const low = sc?.households.low_income_home;
  const t = Math.min(minute, (sc?.minutes ?? 1) - 1);
  void manifest;

  const trips = useMemo(() => (h ? h.series.state.map((s, i) => ((s === 2 || s === 3) && (i === 0 || (h.series.state[i - 1] !== 2 && h.series.state[i - 1] !== 3)) ? i : -1)).filter((i) => i >= 0) : []), [h]);

  return (
    <section id="household" className="section section--household" aria-labelledby="household-h">
      <div className="container">
        <header className="head head--split">
          <Title id="household-h" primary={primary}>one home’s evening</Title>
          <p className="lead">
            {sc ? `${keys.length} homes from the same ${sc.pct}% evening, read from the simulation’s minute‑by‑minute record.` : "Loading the households."}
          </p>
        </header>
        {sc && h && (
          <div className="household">
            <div className="household__pickers">
              <Segmented stack label="whose evening" value={key!} onChange={(v) => setState({ home: v })} options={keys.map((k) => ({ value: k, label: STORIES[k] }))} />
              <Segmented<Lang>
                label="messages in"
                value={lang}
                onChange={(v) => setState({ lang: v })}
                options={[
                  { value: "en", label: "english" },
                  { value: "hi", label: <span lang="hi">हिंदी</span> },
                ]}
              />
            </div>
            <p className="household__story">
              <strong>
                {/^[aeiou]/.test(CLASS_WORDS[h.class] ?? h.class) ? "An" : "A"} {CLASS_WORDS[h.class] ?? h.class} home on the {h.feeder.toLowerCase()} feeder, transformer {h.dt + 1}.
              </strong>{" "}
              {storyLine(h)}
            </p>

            <div className="household__grid">
              <div className="household__device">
                <Meter h={h} t={t} />
                <Appliances h={h} t={t} />
              </div>
              <div className="household__chart">
                <div className="mini-time">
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
                    <span>{playing ? "pause" : "play"}</span>
                  </button>
                  <Slider
                    label="minute"
                    min={0}
                    max={MAX_MINUTE}
                    step={1}
                    value={Math.min(minute, MAX_MINUTE)}
                    onChange={(v) => setState({ minute: v, playing: false })}
                    valueText={sc.clock[t]}
                    readout={<span className="clock">{sc.clock[t]}</span>}
                  />
                </div>
                <p className="chart-caption">This home’s power through the evening: what it would draw with no shortfall, what it draws through its meter, and its limit.</p>
                <LineChart
                  label={`Kilowatts this home would draw, tries to draw and draws through the evening, with its limit. ${storyLine(h)}`}
                  xLabels={sc.clock}
                  height={300}
                  xTitle="Time of evening"
                  yTitle="Power (kW)"
                  yFormat={(v) => dec(v, 1)}
                  valueFormat={(v) => `${dec(v, 2)} kW`}
                  band={sc.window}
                  playhead={t}
                  markers={mergeTrips(trips).map((g) => ({ x: g[0], label: `meter paused ${g.map((i) => sc.clock[i]).join(", ")}`, cls: "chart__marker--trip" }))}
                  series={[
                    { key: "would", label: "would draw", values: h.series.would_draw_kw, cls: "mark--muted" },
                    { key: "limit", label: "limit", values: h.series.limit_kw, cls: "mark--limit", step: true },
                    { key: "draws", label: "draws", values: h.series.draws_kw, cls: "mark--fg", width: 2 },
                  ]}
                />
                <Legend
                  items={[
                    { cls: "mark--muted", label: "would draw with no shortfall" },
                    { cls: "mark--fg", label: "draws through its meter" },
                    { cls: "mark--limit", label: "its Lifeline limit" },
                    { cls: "", kind: "band", label: "the shortfall window" },
                    { cls: "chart__marker--trip", kind: "marker", label: "its own meter paused it" },
                    { cls: "chart__playhead", kind: "marker", label: "this minute" },
                  ]}
                />
                <dl className="facts">
                  <div>
                    <dt>usual evening draw</dt>
                    <dd className="num">{dec(h.usual_evening_kw, 2)} kW</dd>
                  </div>
                  <div>
                    <dt>tonight’s limit</dt>
                    <dd className="num">{h.limit_kw ? `stage ${h.stage}, ${dec(h.limit_kw, 1)} kW` : "none"}</dd>
                  </div>
                  <div>
                    <dt>meter trips</dt>
                    <dd className="num">{int(h.trips)}</dd>
                  </div>
                  <div>
                    <dt>minutes without supply</dt>
                    <dd className="num">{int(h.minutes_without_supply)}</dd>
                  </div>
                  <div>
                    <dt>energy given up</dt>
                    <dd className="num">{dec(h.gave_up_kwh, 2)} kWh</dd>
                  </div>
                  <div>
                    <dt>rebate</dt>
                    <dd className="num">Rs {dec(h.rebate_inr, 2)}</dd>
                  </div>
                </dl>
              </div>
            </div>

            <ol className="messages" lang={lang}>
              {h.messages[lang].day_before && (
                <li className="message">
                  <p className="message__when" lang="en">
                    the day before, by SMS and voice call
                  </p>
                  <p className="message__text">{h.messages[lang].day_before}</p>
                </li>
              )}
              {h.messages[lang].one_hour_before && (
                <li className="message">
                  <p className="message__when" lang="en">
                    one hour before
                  </p>
                  <p className="message__text">{h.messages[lang].one_hour_before}</p>
                </li>
              )}
              <li className="message message--receipt">
                <p className="message__when" lang="en">
                  the next morning, the receipt
                </p>
                <p className="message__text">{h.messages[lang].receipt}</p>
              </li>
            </ol>
            {key !== "low_income_home" && low && (
              <p className="household__contrast">
                <strong>Meanwhile, a low-income home on the {low.feeder.toLowerCase()} feeder:</strong>{" "}
                {low.limit_kw ? `stage ${low.stage}.` : "no limit tonight,"} {int(low.minutes_without_supply)} minutes without supply, {int(low.trips)} trips. Its
                receipt: <q lang={lang}>{low.messages[lang].receipt}</q>
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
