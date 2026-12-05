// Section 4: the control room. Tonight’s plan, the signed commands, the head-end’s answers, the live loop.
import { Title } from "../components/PagePieces";
import { motion } from "motion/react";
import { useMemo, useState } from "react";
import { LineChart, Legend } from "../components/Charts";
import { useScenario } from "../data/load";
import type { Cockpit, Layout, Manifest } from "../data/types";
import { dec, int, overPct, pct as fmtPct, useReducedMotion } from "../lib/util";
import { useStore } from "../store";

type Phase = "idle" | "sending" | "answered";

const VB = { w: 640, h: 452 };

function schematic(cockpit: Cockpit) {
  // three feeder groups, 20 DTs each on a 4 x 5 grid, substation at the bottom
  const groups = ["A", "B", "C"];
  const gx = [40, 240, 440];
  const nodes = cockpit.dt_table.map((r) => {
    const f = groups.indexOf(r.feeder);
    const k = cockpit.dt_table.filter((q) => q.feeder === r.feeder).findIndex((q) => q.dt === r.dt);
    const col = k % 4;
    const row = Math.floor(k / 4);
    return { ...r, f, x: gx[f] + 22 + col * 45, y: 300 - row * 56 };
  });
  const trunkX = gx.map((x) => x + 22 + 1.5 * 45);
  return { nodes, trunkX, sub: { x: VB.w / 2, y: 400 } };
}

function stageClass(s: number) {
  return s === 0 ? "node--none" : `node--s${Math.min(4, s)}`;
}

export default function ControlRoom({ layout, manifest, primary }: { layout?: Layout; manifest?: Manifest; primary?: boolean }) {
  const pctV = useStore((s) => s.pct);
  const { data: d } = useScenario(pctV, layout);
  const reduced = useReducedMotion();
  const [phase, setPhase] = useState<Phase>("idle");
  const [shownPct, setShownPct] = useState(pctV);
  if (shownPct !== pctV) {
    setShownPct(pctV);
    setPhase("idle");
  }
  const sc = d?.sc;
  const ck = sc?.cockpit;
  const geo = useMemo(() => (ck ? schematic(ck) : null), [ck]);
  void manifest;

  if (!sc || !ck || !geo) {
    return (
      <section id="control-room" className="section" aria-labelledby="cr-h">
        <div className="container">
          <Title id="cr-h" primary={primary}>tonight’s plan, approved</Title>
        </div>
      </section>
    );
  }
  const pc = ck.plan_card;
  const staged = geo.nodes.filter((n) => n.stage_planned > 0);
  const stages = [1, 2, 3, 4].filter((s) => (pc.dts_per_stage[`stage_${s}`] ?? 0) > 0);
  const limitSeries = sc.load_kw.lifeline.map((_, i) => (i >= sc.window[0] && i < sc.window[1] ? ck.live.limit_kw : null));
  const metersTotal = ck.headend_results.reduce((a, r) => a + (r.meters ?? 0), 0);
  const dlms = ck.dlms_preview[0] as
    | { logical_name: string; class_id: number; attributes: Record<string, unknown>; related: Record<string, unknown> }
    | undefined;
  const ep = dlms?.attributes["8_emergency_profile"] as { id: number; duration_s: number } | undefined;
  const groups = dlms?.attributes["9_emergency_profile_group_id_list"] as number[] | undefined;
  const approve = () => {
    if (reduced) {
      setPhase("answered");
      return;
    }
    setPhase("sending");
    window.setTimeout(() => setPhase("answered"), 1700);
  };
  const o = ck.outcome;

  return (
    <section id="control-room" className="section section--control" aria-labelledby="cr-h">
      <div className="container">
        <header className="head head--split">
          <Title id="cr-h" primary={primary}>tonight’s plan, approved</Title>
          <p className="lead">
            The control room sees a {sc.pct}% gap coming, sets one fair limit for the district and sends it to the meters as signed commands.
          </p>
        </header>

        <div className="control">
          <div className="plan well">
            <h3>the plan for {pc.window.replace("-", " to ")}</h3>
            <dl className="plan__rows">
              <div>
                <dt>forecast demand</dt>
                <dd className="num">{int(pc.forecast_demand_kw)} kW</dd>
              </div>
              <div>
                <dt>supply limit</dt>
                <dd className="num">{int(pc.supply_limit_kw)} kW</dd>
              </div>
              <div className="plan__gap">
                <dt>the gap</dt>
                <dd className="num">{int(pc.gap_kw)} kW</dd>
              </div>
            </dl>
            <h4 className="plan__h">in merit order</h4>
            <ol className="merit">
              <li>
                <strong>fix</strong>
                <span>{pc.merit_order.fix}</span>
              </li>
              <li>
                <strong>shift</strong>
                <span className="num">{int(pc.merit_order.shift_kw)} kW of pumps and washing moved to cheap midday hours (Sun Hours)</span>
              </li>
              <li>
                <strong>share</strong>
                <span className="num">
                  {int(pc.merit_order.share_target_kw_with_margin)} kW through Lifeline stages (the gap plus a planning margin)
                </span>
              </li>
              <li>
                <strong>store</strong>
                <span className="num">{int(pc.merit_order.store_kw)} kW from shared batteries</span>
              </li>
              <li>
                <strong>last resort</strong>
                <span className="num">{int(pc.merit_order.last_resort_rotation_kw)} kW by rotation</span>
              </li>
            </ol>
            <h4 className="plan__h">transformers per stage</h4>
            <p className="chart-caption">Tonight’s plan, transformer by transformer: how many get each stage. Each segment is as wide as its count.</p>
            <div className="stagebar" role="img" aria-label={[0, 1, 2, 3, 4].map((s) => `${pc.dts_per_stage[`stage_${s}`] ?? 0} at ${s ? `stage ${s}` : "no limit"}`).join(", ")}>
              {[0, 1, 2, 3, 4].map((s) => {
                const n = pc.dts_per_stage[`stage_${s}`] ?? 0;
                return n ? (
                  <span key={s} className={`stagebar__seg ${stageClass(s)}`} style={{ flexGrow: n }} title={`${n} transformers ${s ? `at stage ${s}` : "with no limit"}`} />
                ) : null;
              })}
            </div>
            <p className="stagebar__axis">
              the district’s {int([0, 1, 2, 3, 4].reduce((a, s) => a + (pc.dts_per_stage[`stage_${s}`] ?? 0), 0))} transformers, by stage
            </p>
            <ul className="stagebar__key">
              {[0, 1, 2, 3, 4].map((s) => {
                const n = pc.dts_per_stage[`stage_${s}`] ?? 0;
                if (!n) return null;
                const st = manifest?.stages.find((x) => x.number === s);
                return (
                  <li key={s}>
                    <span className={`swatch ${stageClass(s)}`} aria-hidden="true" />
                    <span className="num">{int(n)}</span> {s ? `at stage ${s} (${dec(st?.limit_kw, 1)} kW a home)` : "with no limit"}
                  </li>
                );
              })}
            </ul>
            <p className="plan__note">
              No home is ever limited below {dec(pc.homes_never_below_kw, 2)} kW. {int(pc.critical_connections_exempt)} critical connections are exempt.
            </p>
          </div>

          <figure className="network">
            <svg viewBox={`0 0 ${VB.w} ${VB.h}`} className="network__svg" role="img" aria-label={`Network diagram: the substation feeds three feeders of 20 transformers each. ${staged.length} transformers are planned at a lifeline stage.`}>
              {geo.trunkX.map((x, f) => (
                <g key={f} className="network__wire">
                  <path d={`M${geo.sub.x},${geo.sub.y} L${x},350 L${x},${300 - 4 * 56}`} />
                  {geo.nodes
                    .filter((n) => n.f === f)
                    .map((n) => (
                      <line key={n.dt} x1={x} y1={n.y} x2={n.x} y2={n.y} />
                    ))}
                </g>
              ))}
              <rect className="network__sub" x={geo.sub.x - 34} y={geo.sub.y - 12} width={68} height={24} rx={4} />
              <text className="network__label" x={geo.sub.x} y={geo.sub.y + 32} textAnchor="middle">
                substation and head-end
              </text>
              {["affluent", "mixed", "low-income"].map((w, f) => (
                <text key={w} className="network__label" x={geo.trunkX[f]} y={22} textAnchor="middle">
                  {w}
                </text>
              ))}
              {geo.nodes.map((n) => (
                <g key={n.dt} className={`node ${stageClass(n.stage_planned)}${phase === "answered" && n.stage_planned ? " node--done" : ""}`}>
                  <circle cx={n.x} cy={n.y} r={9} />
                  {n.thermal_tightened && <circle className="node__ring" cx={n.x} cy={n.y} r={13} />}
                </g>
              ))}
              {phase === "sending" &&
                staged.map((n, k) => (
                  <motion.g
                    key={n.dt}
                    initial={{ x: geo.sub.x, y: geo.sub.y, opacity: 0 }}
                    animate={{ x: [geo.sub.x, geo.trunkX[n.f], geo.trunkX[n.f], n.x], y: [geo.sub.y, 350, n.y, n.y], opacity: [0, 1, 1, 0.2] }}
                    transition={{ duration: 1.1, delay: (k % 8) * 0.06, ease: [0.16, 1, 0.3, 1], times: [0, 0.3, 0.8, 1] }}
                  >
                    <rect className="packet" x={-5} y={-4} width={10} height={8} rx={1.5} />
                  </motion.g>
                ))}
            </svg>
            <figcaption className="network__foot">
              {phase === "idle" ? (
                <button type="button" className="btn btn--primary" onClick={approve}>
                  approve plan
                </button>
              ) : (
                <p className="network__status" role="status">
                  {phase === "sending" ? "sending signed commands" : `accepted: ${int(metersTotal)} meters hold the limit`}
                </p>
              )}
              {phase === "answered" && (
                <button type="button" className="btn btn--ghost" onClick={() => setPhase("idle")}>
                  reset
                </button>
              )}
              <span className="network__note">
                {stages.map((s) => `stage ${s}`).join(" and ")} on {int(staged.length)} of {int(geo.nodes.length)} transformers; ringed ones were tightened
                by the thermal check.
              </span>
            </figcaption>
          </figure>
        </div>

        <div className={`answers${phase === "answered" ? " is-shown" : ""}`} aria-live="polite">
          {phase === "answered" && (
            <>
              <div className="well answer">
                <h3>the head‑end answers</h3>
                <div className="table-scroll" tabIndex={0} role="region" aria-label="the head-end's answers">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">command</th>
                      <th scope="col">threshold</th>
                      <th scope="col">transformers</th>
                      <th scope="col">answer</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ck.commands.map((c, k) => {
                      const r = ck.headend_results[k];
                      return (
                        <tr key={c.signature}>
                          <td>
                            <code>{r?.command_id}</code>
                            <br />
                            <span className="muted">signed {c.signature}</span>
                          </td>
                          <td className="num">
                            {dec(c.threshold_kw, 1)} kW for {int(c.duration_min)} min
                          </td>
                          <td className="num">{int(c.dts)}</td>
                          <td>{r?.accepted ? <span className="ok">accepted, {int(r.meters)} meters</span> : <span className="no">refused: {r?.reason}</span>}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                </div>
                <p className="muted">
                  {int(metersTotal)} meters got the limit. The head-end refuses unsigned commands, limits under the floor, and too many commands to one
                  transformer in an hour.
                </p>
              </div>
              {dlms && (
                <div className="well answer">
                  <h3>the same command in DLMS</h3>
                  <p className="muted">
                    Limiter, interface class {dlms.class_id}, <code>{dlms.logical_name}</code>
                  </p>
                  <dl className="dlms">
                    <div>
                      <dt>normal threshold</dt>
                      <dd className="num">{int(dlms.attributes["4_threshold_normal_W"] as number)} W</dd>
                    </div>
                    <div>
                      <dt>emergency threshold</dt>
                      <dd className="num">{int(dlms.attributes["5_threshold_emergency_W"] as number)} W</dd>
                    </div>
                    <div>
                      <dt>over the limit before it trips</dt>
                      <dd className="num">{int(dlms.attributes["6_min_over_threshold_duration_s"] as number)} s</dd>
                    </div>
                    <div>
                      <dt>under the limit before it reconnects</dt>
                      <dd className="num">{int(dlms.attributes["7_min_under_threshold_duration_s"] as number)} s</dd>
                    </div>
                    {ep && (
                      <div>
                        <dt>emergency profile</dt>
                        <dd className="num">
                          id {ep.id}, {int(ep.duration_s / 60)} min
                        </dd>
                      </div>
                    )}
                    {groups && (
                      <div>
                        <dt>transformer groups</dt>
                        <dd className="num">{int(groups.length)}</dd>
                      </div>
                    )}
                    <div>
                      <dt>lockout after the 4th trip</dt>
                      <dd className="num">{int(dlms.related.lockout_s as number)} s</dd>
                    </div>
                  </dl>
                  <p className="muted">{String(dlms.related.note ?? "")}</p>
                </div>
              )}
            </>
          )}
        </div>

        <figure className="live">
          <figcaption className="live__head">
            <h3>the evening, watched every {manifest ? int(manifest.settings.feedback_every_min) : "few"} minutes</h3>
            <p className="muted">
              {ck.live.adjustments.length
                ? `The loop ${ck.live.adjustments.map((a) => `${a.action === "tighten" ? "tightened" : "loosened"} ${a.dts} transformer${a.dts > 1 ? "s" : ""} at ${a.clock} (load at ${fmtPct(a.load_vs_limit, 1)} of the limit)`).join(", then ")}.`
                : "The loop did not need to change any transformer this evening."}
            </p>
          </figcaption>
          <LineChart
            label={`District load through the evening against the supply limit and the same evening without a shortfall. Every 15-minute block at or under the limit: ${fmtPct(o.target_delivery_blocks)}.`}
            xLabels={sc.clock}
            height={320}
            xTitle="Time of evening"
            yTitle="District load (kW)"
            yFormat={(v) => int(v)}
            valueFormat={(v) => `${int(v)} kW`}
            band={sc.window}
            yMin={Math.floor((Math.min(...sc.load_kw.lifeline) * 0.8) / 1000) * 1000}
            markers={ck.live.adjustments.map((a) => ({ x: sc.window[0] + a.minute, label: `${a.action === "tighten" ? "tightened" : "loosened"} ${a.dts}`, cls: "chart__marker--adjust" }))}
            series={[
              { key: "no", label: "no shortfall", values: sc.load_kw.no_event, cls: "mark--muted" },
              { key: "lim", label: "limit", values: limitSeries, cls: "mark--limit" },
              { key: "fg", label: "feeder guardian", values: sc.load_kw.lifeline, cls: "mark--fg", width: 2 },
            ]}
          />
          <Legend
            items={[
              { cls: "mark--fg", label: "district load with Feeder Guardian" },
              { cls: "mark--limit", label: "supply limit" },
              { cls: "mark--muted", label: "the same evening with no shortfall" },
              { cls: "", kind: "band", label: "the shortfall window" },
              { cls: "chart__marker--adjust", kind: "marker", label: "the loop changes a transformer’s stage" },
            ]}
          />
          <dl className="facts facts--wide">
            <div>
              <dt>15-minute blocks at or under the limit</dt>
              <dd className="num">{fmtPct(o.target_delivery_blocks)}</dd>
            </div>
            <div>
              <dt>worst 15‑minute block</dt>
              <dd className="num">{o.worst_block_vs_limit <= 1 ? `${fmtPct(1 - o.worst_block_vs_limit, 1)} under the limit` : `${overPct(o.worst_block_vs_limit)} over the limit`}</dd>
            </div>
            <div>
              <dt>restart peak</dt>
              <dd className="num">{o.restart_excess_15min <= 0 ? `${fmtPct(-o.restart_excess_15min, 1)} below a normal evening` : `${fmtPct(o.restart_excess_15min, 1)} above a normal evening`}</dd>
            </div>
            <div>
              <dt>limited homes that followed the stage but still tripped</dt>
              <dd className="num">{fmtPct(o.nuisance_trip_share ?? 0, 1)}</dd>
            </div>
          </dl>
        </figure>

        <details className="dt-table">
          <summary>all {int(ck.dt_table.length)} transformers tonight</summary>
          <div className="table-scroll" tabIndex={0} role="region" aria-label="table of transformers">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">transformer</th>
                  <th scope="col">feeder</th>
                  <th scope="col">rating</th>
                  <th scope="col">connections</th>
                  <th scope="col">usual evening</th>
                  <th scope="col">planned</th>
                  <th scope="col">at the end</th>
                  <th scope="col">limit a home</th>
                </tr>
              </thead>
              <tbody>
                {ck.dt_table.map((r) => (
                  <tr key={r.dt} className={r.stage_final !== r.stage_planned ? "is-changed" : undefined}>
                    <th scope="row" className="num">
                      {r.dt + 1}
                    </th>
                    <td>{r.feeder_name.toLowerCase()}</td>
                    <td className="num">{int(r.kva)} kVA</td>
                    <td className="num">{int(r.connections)}</td>
                    <td className="num">{int(r.usual_evening_kw)} kW</td>
                    <td className="num">{r.stage_planned ? `stage ${r.stage_planned}` : "none"}</td>
                    <td className="num">{r.stage_final ? `stage ${r.stage_final}` : "none"}</td>
                    <td className="num">{r.limit_kw ? `${dec(r.limit_kw, 1)} kW` : "none"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </div>
    </section>
  );
}
