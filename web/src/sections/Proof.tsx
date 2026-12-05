// Section 6: the proof. Monte Carlo summers (P10 to P90), the targets, and dark homes against shortfall depth.
import { Title } from "../components/PagePieces";
import { IntervalKey, IntervalRow, LineChart, Legend } from "../components/Charts";
import { Segmented } from "../components/Controls";
import { useDepth, useResults } from "../data/load";
import type { Manifest, MeterResults, Quantiles } from "../data/types";
import { dec, int, pct as fmtPct } from "../lib/util";
import { setState, useStore, type MeterKey } from "../store";

// one colour per method on every chart (tokens.css: --method-*)
const METHODS = [
  { key: "lifeline", label: "feeder guardian", cls: "mark--m-fg" },
  { key: "rotation", label: "even rotation", cls: "mark--m-rotation" },
  { key: "poorest_first", label: "poorest‑first", cls: "mark--m-poorest" },
];

const COMPARED: { metric: string; title: string; axis: string; caption: string; format: (v: number) => string }[] = [
  {
    metric: "max_connections_dark",
    title: "homes left dark at once",
    axis: "Connections switched off at the same moment, worst evening of a summer",
    caption: "On the worst evening of each summer, how many connections the utility had switched off at the same moment.",
    format: (v) => int(v),
  },
  {
    metric: "essential_hours_lost_per_conn_year",
    title: "hours without essential supply",
    axis: "Hours per connection in one summer (h)",
    caption: "Hours each connection spent without lights, fans and phone charging over one summer.",
    format: (v) => dec(v, 1),
  },
  {
    metric: "low_income_share_of_dark",
    title: "who carries the dark hours",
    axis: "Share of all dark hours that fall on low‑income homes (%)",
    caption: "Of every hour a home was switched off, the share that fell on low‑income homes.",
    format: (v) => fmtPct(v),
  },
  {
    metric: "events_delivered_share",
    title: "evenings kept within the limit",
    axis: "Evenings where every 15‑minute block met the limit (%)",
    caption: "How often the district stayed under the supply limit in every 15‑minute block of the evening.",
    format: (v) => fmtPct(v),
  },
  {
    metric: "restart_excess_15min_max",
    title: "the restart peak",
    axis: "Peak above a normal evening, worst evening of a summer (%)",
    caption: "How far the load jumped above a normal evening when the shortfall ended (15‑minute blocks).",
    format: (v) => fmtPct(v, 1),
  },
  {
    metric: "dt_overload_dt_minutes_year",
    title: "transformers over their rating",
    axis: "Transformer‑minutes over the rating in one summer",
    caption: "Minutes that transformers spent over their rating in one summer, added over every transformer.",
    format: (v) => int(v),
  },
];

const FG_ONLY: { metric: string; title: string; format: (v: number) => string }[] = [
  { metric: "lifeline.essential_hours_lost_compliant_per_conn_year", title: "hours without supply a year, homes that follow the stage", format: (v) => dec(v, 2) },
  { metric: "lifeline.relay_ops_per_meter_year_mean", title: "relay operations per meter a year, average", format: (v) => dec(v, 1) },
  { metric: "lifeline.relay_ops_per_meter_year_max", title: "relay operations a year, the busiest meter", format: (v) => int(v) },
  { metric: "lifeline.nuisance_trip_share_mean", title: "homes that follow the stage but trip on a spike, per evening", format: (v) => fmtPct(v, 1) },
  { metric: "lifeline.low_income_homes_changed_share_mean", title: "low-income homes that change anything, per evening", format: (v) => fmtPct(v, 1) },
  { metric: "ledger.curtailed_share_top_fifth", title: "curtailed energy that comes from the top fifth of users", format: (v) => fmtPct(v) },
  { metric: "ledger.rebates_inr_year", title: "rebates paid a summer", format: (v) => `Rs ${int(v)}` },
  { metric: "lifeline.post_window_held_back_vs_window_mean", title: "energy held back after the window, against the window", format: (v) => fmtPct(v) },
];

const q = (r: MeterResults | undefined, k: string): Quantiles | undefined => r?.metrics[k];

export default function Proof({ manifest, primary }: { manifest?: Manifest; primary?: boolean }) {
  const meter = useStore((s) => s.meter);
  const { data: res } = useResults();
  const { data: depth } = useDepth();
  const spec = res?.meters.spec;
  const tuned = res?.meters.tuned;
  const r = meter === "tuned" ? tuned ?? spec : spec ?? tuned;
  const summers = r?.summers;
  const rows = depth?.rows ?? [];
  const nDts = manifest?.district.dts ?? 0;

  return (
    <section id="proof" className="section section--proof" aria-labelledby="proof-h">
      <div className="container">
        <header className="head head--split">
          <Title id="proof-h" primary={primary}>{summers ? `${int(summers)} simulated summers` : "the proof"}</Title>
          <p className="lead">
            {r
              ? `Each summer has ${int(r.events_per_summer)} shortfall evenings of different depth, length and heat. All three methods face the same homes. Bars run from P10 to P90 across summers; the dot is the median.`
              : "Loading the results."}
          </p>
        </header>

        {r && (
          <>
            <div className="proof__toolbar">
              <Segmented<MeterKey>
                label="the meter’s trip setting"
                value={meter}
                onChange={(v) => setState({ meter: v })}
                options={[
                  { value: "spec", label: `as specified: trips after ${manifest?.settings.meter.spec.persist_min ?? "n/a"} min over`, disabled: !spec },
                  { value: "tuned", label: `tuned: ${manifest?.settings.meter.tuned.persist_min ?? "n/a"} min over, then lockout`, disabled: !tuned },
                ]}
              />
              <Legend label="methods" items={METHODS.map((m) => ({ cls: m.cls.replace("mark--", "swatch--"), label: m.label, kind: "swatch" as const }))} />
            </div>
            <IntervalKey summers={summers} />
            <div className="intervals">
              {COMPARED.map((c) => (
                <IntervalRow
                  key={c.metric}
                  title={c.title}
                  caption={c.caption}
                  xTitle={c.axis}
                  format={c.format}
                  max={c.metric.endsWith("share") ? 1 : undefined}
                  rows={METHODS.map((m) => ({ label: m.label, cls: m.cls, q: q(r, `${m.key}.${c.metric}`) }))}
                />
              ))}
            </div>
          </>
        )}

        {(spec || tuned) && (
          <div className="targets">
            <h3>our design targets</h3>
            <div className="table-scroll" tabIndex={0} role="region" aria-label="targets for both meter settings">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">target</th>
                    <th scope="col">goal</th>
                    <th scope="col">meter as specified</th>
                    <th scope="col">tuned meter</th>
                  </tr>
                </thead>
                <tbody>
                  {(spec ?? tuned)!.targets.map((t, k) => {
                    const a = spec?.targets[k];
                    const b = tuned?.targets[k];
                    const cell = (x?: typeof a) =>
                      x ? (
                        <>
                          <span className="num">
                            {x.metric.includes("share") || x.goal.includes("%") ? fmtPct(x.value, 1) : dec(x.value, x.value < 20 ? 2 : 0)}
                          </span>{" "}
                          <span className={x.met ? "ok" : "no"}>{x.met ? "met" : "missed"}</span>
                          <span className="muted"> ({x.quantile})</span>
                        </>
                      ) : (
                        "n/a"
                      );
                    return (
                      <tr key={t.metric + k}>
                        <th scope="row">{t.target}</th>
                        <td className="num">{t.goal}</td>
                        <td>{cell(a)}</td>
                        <td>{cell(b)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {r && (
          <div className="fg-only">
            <h3>feeder guardian only, {meter === "tuned" ? "tuned meter" : "meter as specified"}</h3>
            <dl className="fg-only__list">
              {FG_ONLY.map((m) => {
                const v = q(r, m.metric);
                return (
                  <div key={m.metric}>
                    <dt>{m.title}</dt>
                    <dd className="num">
                      {v ? m.format(v.p50) : "n/a"}
                      {v && <span className="muted"> ({m.format(v.p10)} to {m.format(v.p90)})</span>}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </div>
        )}

        {rows.length > 0 && (
          <figure className="depth">
            <figcaption className="depth__head">
              <h3>dark homes against the depth of the shortfall</h3>
              <p className="muted">
                One simulated evening at each depth, from {fmtPct(rows[0].shortfall)} to {fmtPct(rows[rows.length - 1].shortfall)} short. At{" "}
                {fmtPct(rows[rows.length - 1].shortfall)} short, even rotation leaves{" "}
                {int(rows[rows.length - 1].rotation_dark)} connections dark and poorest-first {int(rows[rows.length - 1].poorest_first_dark)}; Feeder
                Guardian, {int(rows[rows.length - 1].lifeline_dark)}.
              </p>
            </figcaption>
            <LineChart
              label={`Connections dark at once against shortfall depth from ${fmtPct(rows[0].shortfall)} to ${fmtPct(rows[rows.length - 1].shortfall)}. ${rows
                .map((x) => `${fmtPct(x.shortfall)}: rotation ${int(x.rotation_dark)}, poorest-first ${int(x.poorest_first_dark)}, Feeder Guardian ${int(x.lifeline_dark)}`)
                .join("; ")}.`}
              xLabels={rows.map((x) => fmtPct(x.shortfall))}
              xTicks={rows.map((_, i) => i)}
              height={320}
              yFormat={(v) => int(v)}
              xTitle="Shortfall: the share of the evening’s demand that cannot be supplied (%)"
              yTitle="Connections dark at the same moment"
              series={[
                { key: "rot", label: "even rotation", values: rows.map((x) => x.rotation_dark), cls: "mark--m-rotation", width: 2 },
                { key: "poor", label: "poorest‑first", values: rows.map((x) => x.poorest_first_dark), cls: "mark--m-poorest", width: 2 },
                { key: "fg", label: "feeder guardian", values: rows.map((x) => x.lifeline_dark), cls: "mark--m-fg", width: 2.5 },
              ]}
            />
            <Legend label="methods" items={METHODS.map((m) => ({ cls: m.cls, label: m.label }))} />
            <h4 className="sbd__title">Feeder Guardian’s stages at each depth</h4>
            <p className="muted">How many of the district’s {int(nDts)} transformers Feeder Guardian puts at each stage as the shortfall deepens; the rest keep no limit.</p>
            <div
              className="stages-by-depth"
              role="img"
              aria-label={`Feeder Guardian’s transformers per stage at each depth: ${rows.map((x) => `${fmtPct(x.shortfall)}: ${[1, 2, 3, 4].filter((s) => x.lifeline_stages[`stage_${s}`]).map((s) => `${x.lifeline_stages[`stage_${s}`]} at stage ${s}`).join(", ")}`).join("; ")}`}
            >
              <div className="sbd sbd--head" aria-hidden="true">
                <span>shortfall</span>
                <span>transformers by stage (all {int(nDts)})</span>
                <span>count at each stage</span>
              </div>
              {rows.map((x) => (
                <div key={x.shortfall} className="sbd">
                  <span className="sbd__label num">{fmtPct(x.shortfall)}</span>
                  <span className="sbd__bar">
                    {[0, 1, 2, 3, 4].map((s) => {
                      const n = x.lifeline_stages[`stage_${s}`] ?? 0;
                      const st = manifest?.stages.find((k) => k.number === s);
                      return n ? (
                        <span
                          key={s}
                          className={`stagebar__seg node--${s ? `s${s}` : "none"}`}
                          style={{ flexGrow: n }}
                          title={`${fmtPct(x.shortfall)} short: ${n} transformers ${s ? `at stage ${s} (${dec(st?.limit_kw, 1)} kW a home)` : "with no limit"}`}
                        />
                      ) : null;
                    })}
                  </span>
                  <span className="sbd__note num">
                    {[1, 2, 3, 4]
                      .filter((s) => x.lifeline_stages[`stage_${s}`])
                      .map((s) => `${x.lifeline_stages[`stage_${s}`]} at stage ${s}`)
                      .join(", ") || "no stage"}
                  </span>
                </div>
              ))}
            </div>
            <Legend
              label="stages"
              items={[0, 1, 2, 3, 4].map((s) => {
                const st = manifest?.stages.find((k) => k.number === s);
                return { kind: "swatch" as const, cls: `node--${s ? `s${s}` : "none"}`, label: s ? `stage ${s}: ${dec(st?.limit_kw, 1)} kW a home` : "no limit" };
              })}
            />
          </figure>
        )}
      </div>
    </section>
  );
}
