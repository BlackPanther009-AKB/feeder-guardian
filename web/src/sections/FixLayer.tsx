// Section 5: the Fix layer. One test DT area before and after the lineman’s phase moves.
import { Title } from "../components/PagePieces";
import { lazy, Suspense, useMemo, useState } from "react";
import { Segmented } from "../components/Controls";
import { useFix } from "../data/load";
import type { Fix } from "../data/types";
import { canUse3D, dec, int, pct as fmtPct } from "../lib/util";

const PoleLine3D = lazy(() => import("../fix/PoleLine3D"));
const PHASE = ["R", "Y", "B"];

/** Flat plan of the same DT area: poles and homes coloured by phase (the fallback and a second view). */
function PhasePlan({ fix, after, label }: { fix: Fix; after: boolean; label: string }) {
  const xs = [...fix.poles.x, ...fix.homes.x];
  const ys = [...fix.poles.y, ...fix.homes.y];
  const pad = 0.8;
  const minX = Math.min(...xs) - pad;
  const maxX = Math.max(...xs) + pad;
  const minY = Math.min(...ys) - pad;
  const maxY = Math.max(...ys) + pad;
  const ph = after ? fix.homes.phase_after : fix.homes.phase_true;
  return (
    <svg className="phase-plan" viewBox={`${minX} ${-maxY} ${maxX - minX} ${maxY - minY}`} role="img" aria-label={label}>
      {fix.poles.parent.map((p, i) => (
        <line key={`w${i}`} className="phase-plan__wire" x1={p < 0 ? 0 : fix.poles.x[p]} y1={-(p < 0 ? 0 : fix.poles.y[p])} x2={fix.poles.x[i]} y2={-fix.poles.y[i]} />
      ))}
      {fix.homes.x.map((x, i) => (
        <line key={`d${i}`} className={`phase-plan__drop phase--${PHASE[ph[i]].toLowerCase()}`} x1={fix.poles.x[fix.homes.pole[i]]} y1={-fix.poles.y[fix.homes.pole[i]]} x2={x} y2={-fix.homes.y[i]} />
      ))}
      {fix.poles.x.map((x, i) => (
        <rect key={`p${i}`} className="phase-plan__pole" x={x - 0.09} y={-fix.poles.y[i] - 0.09} width={0.18} height={0.18} />
      ))}
      {fix.homes.x.map((x, i) => (
        <circle
          key={`h${i}`}
          className={`phase-plan__home phase--${PHASE[ph[i]].toLowerCase()}${after && fix.homes.phase_true[i] !== fix.homes.phase_after[i] ? " is-moved" : ""}`}
          cx={x}
          cy={-fix.homes.y[i]}
          r={0.13}
        />
      ))}
      <rect className="phase-plan__dt" x={-0.3} y={-0.3} width={0.6} height={0.6} rx={0.08} />
    </svg>
  );
}

function Pair({ label, a, b, note }: { label: string; a: string; b: string; note?: string }) {
  return (
    <div className="pair-row">
      <dt>{label}</dt>
      <dd>
        <span className="num pair-row__a">{a}</span>
        <span className="pair-row__to" aria-hidden="true">
          to
        </span>
        <span className="visually-hidden"> to </span>
        <span className="num pair-row__b">{b}</span>
        {note && <span className="pair-row__note">{note}</span>}
      </dd>
    </div>
  );
}

export default function FixLayer({ primary }: { primary?: boolean }) {
  const { data: fix } = useFix();
  const [after, setAfter] = useState(false);
  const webgl = useMemo(() => typeof window !== "undefined" && canUse3D(), []);
  if (!fix) {
    return (
      <section id="fix" className="section" aria-labelledby="fix-h">
        <div className="container">
          <Title id="fix-h" primary={primary}>fix the phases first</Title>
        </div>
      </section>
    );
  }
  const n = fix.numbers;
  const kw = fix.evening_kw_per_phase;
  const total = kw.before.reduce((a, b) => a + b, 0);
  const hot = kw.before.indexOf(Math.max(...kw.before));
  const ag = fix.ageing;
  const ho = fix.hosting;
  const label = `${after ? "After" : "Before"} the fix on our test transformer: evening load per phase R ${dec(kw[after ? "after" : "before"][0], 1)} kW, Y ${dec(
    kw[after ? "after" : "before"][1],
    1,
  )} kW, B ${dec(kw[after ? "after" : "before"][2], 1)} kW; neutral current ${int(after ? n.after.neutral_current_a_mean : n.before.neutral_current_a_mean)} A.`;

  return (
    <section id="fix" className="section section--fix" aria-labelledby="fix-h">
      <div className="container">
        <header className="head head--split">
          <Title id="fix-h" primary={primary}>fix the phases first</Title>
          <p className="lead">
            On our test transformer ({int(fix.dt.kva)} kVA, {int(n.homes)} homes) the {PHASE[hot]} phase carries {fmtPct(kw.before[hot] / total)} of the evening load. Moving{" "}
            {int(n.moves)} service wires balances it before any home is asked to cut.
          </p>
        </header>

        <div className="fix">
          <figure className="fix__stage">
            <div className="fix__toolbar">
              <Segmented
                label="the wiring"
                value={after ? "after" : "before"}
                onChange={(v) => setAfter(v === "after")}
                options={[
                  { value: "before", label: "as wired today" },
                  { value: "after", label: `after ${n.moves} moves` },
                ]}
              />
            </div>
            <div className="phase-charts">
              <figure className="phase-chart">
                <figcaption className="phase-chart__head">
                  <span>evening load on each phase</span>
                  <span className="muted">kW, {after ? "after the moves" : "as wired today"}</span>
                </figcaption>
                <dl className="phase-bars" aria-label="evening load per phase, kilowatts">
                  {PHASE.map((p, i) => {
                    const v = kw[after ? "after" : "before"][i];
                    const top = Math.max(...kw.before, ...kw.after);
                    return (
                      <div key={p} className="phase-bar" title={`phase ${p}: ${dec(v, 2)} kW`}>
                        <dt>{p}</dt>
                        <dd>
                          <span className="phase-bar__track" aria-hidden="true">
                            <span className={`phase-bar__fill phase--${p.toLowerCase()}`} style={{ transform: `scaleX(${v / top})` }} />
                          </span>
                          <span className="num phase-bar__value">{dec(v, 1)} kW</span>
                        </dd>
                      </div>
                    );
                  })}
                </dl>
                <p className="phase-chart__axis">Rows: the three phases. Bars: evening load in kW, on the same scale before and after.</p>
              </figure>
              <figure className="phase-chart">
                <figcaption className="phase-chart__head">
                  <span>current in the neutral wire</span>
                  <span className="muted">A, the return current an unbalanced load sends home</span>
                </figcaption>
                <dl className="phase-bars" aria-label="neutral current, amperes">
                  <div className="phase-bar" title={`neutral: ${int(after ? n.after.neutral_current_a_mean : n.before.neutral_current_a_mean)} A`}>
                    <dt>N</dt>
                    <dd>
                      <span className="phase-bar__track" aria-hidden="true">
                        <span className="phase-bar__fill swatch--neutral" style={{ transform: `scaleX(${(after ? n.after.neutral_current_a_mean : n.before.neutral_current_a_mean) / n.before.neutral_current_a_mean})` }} />
                      </span>
                      <span className="num phase-bar__value">{int(after ? n.after.neutral_current_a_mean : n.before.neutral_current_a_mean)} A</span>
                    </dd>
                  </div>
                </dl>
                <p className="phase-chart__axis">Bar: neutral current in A; a full bar is today’s {int(n.before.neutral_current_a_mean)} A.</p>
              </figure>
            </div>
            {webgl ? (
              <Suspense fallback={<div className="poles" />}>
                <PoleLine3D fix={fix} after={after} label={label} />
              </Suspense>
            ) : (
              <PhasePlan fix={fix} after={after} label={label} />
            )}
            <ul className="chart-legend" aria-label="what the colours mean">
              <li>
                <span className="swatch phase--r" aria-hidden="true" />R phase
              </li>
              <li>
                <span className="swatch phase--y" aria-hidden="true" />Y phase
              </li>
              <li>
                <span className="swatch phase--b" aria-hidden="true" />B phase
              </li>
              <li>
                <span className="swatch swatch--neutral" aria-hidden="true" />neutral wire
              </li>
              <li>
                <span className="swatch swatch--lit" aria-hidden="true" />a home moved to another phase
              </li>
            </ul>
            <figcaption className="muted">
              {after
                ? `Balanced: the ${n.moves} moved homes light up, and the neutral current drops to ${int(n.after.neutral_current_a_mean)} A.`
                : `The overloaded phase glows; the pulses on the neutral are its ${int(n.before.neutral_current_a_mean)} A of return current.`}{" "}
              Drag to turn the view.
            </figcaption>
          </figure>

          <div className="fix__numbers">
            <h3>on our test transformer</h3>
            <dl className="pairs">
              <Pair label="neutral current, evening" a={`${int(n.before.neutral_current_a_mean)} A`} b={`${int(n.after.neutral_current_a_mean)} A`} note={`${fmtPct(n.change.neutral_current_reduction_share)} less`} />
              <Pair label="losses, evening" a={`${dec(n.before.loss_kw_mean, 2)} kW`} b={`${dec(n.after.loss_kw_mean, 2)} kW`} note={`${fmtPct(n.change.loss_reduction_share)} less`} />
              <Pair
                label="transformer capacity you can use"
                a={fmtPct(n.before.dt_capacity_usable_share)}
                b={fmtPct(n.after.dt_capacity_usable_share)}
                note={`${dec(n.change.dt_capacity_recovered_share_of_nameplate * 100, 0)} points freed`}
              />
              <Pair label="lowest voltage at a home" a={`${dec(n.before.min_voltage_v, 1)} V`} b={`${dec(n.after.min_voltage_v, 1)} V`} />
              <Pair label={`hottest phase in a hot week, against its rating`} a={`${dec(ag.before.peak_k, 2)}×`} b={`${dec(ag.after.peak_k, 2)}×`} />
              <Pair label="winding hot spot" a={`${int(ag.before.peak_hotspot_c)} °C`} b={`${int(ag.after.peak_hotspot_c)} °C`} />
              <Pair
                label={`insulation life used in ${int(ag.days)} days`}
                a={`${dec(ag.before.life_hours_used, 1)} h`}
                b={`${dec(ag.after.life_hours_used, 1)} h`}
                note={`${fmtPct(ag.ageing_reduction_share)} less ageing`}
              />
            </dl>
          </div>
        </div>

        <div className="fix__lower">
          <div>
            <h3>the lineman’s work order</h3>
            <p className="muted">
              Which phase each home is on comes from 30-minute meter data: {fmtPct(n.phase_id_accuracy, 1)} identified right, against {fmtPct(n.records_accuracy, 1)} in the utility’s
              records. {int(n.sent_to_lineman)} homes go to the lineman for a check.
            </p>
            <div className="table-scroll table-scroll--short" tabIndex={0} role="region" aria-label="work order">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">home</th>
                    <th scope="col">pole</th>
                    <th scope="col">move</th>
                    <th scope="col">evening load</th>
                  </tr>
                </thead>
                <tbody>
                  {fix.work_order.map((w) => (
                    <tr key={w.home}>
                      <th scope="row" className="num">
                        {w.home + 1}
                      </th>
                      <td className="num">{w.pole + 1}</td>
                      <td>
                        {w.from_phase} to {w.to_phase}
                      </td>
                      <td className="num">{dec(w.evening_kw, 2)} kW</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <div>
            <h3>fix before tap</h3>
            <p className="muted">
              Lowering the transformer’s tap makes room for rooftop solar at noon, but on an unbalanced transformer it pushes evening voltages under the limit.
              Rebalance first.
            </p>
            <div className="table-scroll" tabIndex={0} role="region" aria-label="fix before tap">
            <table className="table tap">
              <thead>
                <tr>
                  <th scope="col">
                    <span className="visually-hidden">case</span>
                  </th>
                  <th scope="col">rooftop solar room</th>
                  <th scope="col">evening readings under the voltage limit</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["today", ho.today],
                    ["one tap lower", ho.one_tap_lower],
                    ["one tap lower, after rebalancing", ho.one_tap_lower_after_rebalancing],
                  ] as const
                ).map(([name, c]) => (
                  <tr key={name}>
                    <th scope="row">{name}</th>
                    <td className="num">{int(c.total_kw)} kW</td>
                    <td className={name === "one tap lower" ? "num is-warn" : "num"}>{fmtPct(c.evening_home_steps_below_limit_share)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
