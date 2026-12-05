// Section 8: what the engine found, and what it cannot tell yet. Every number is read from the data files.
import { useEffect, useState } from "react";
import { fetchJSON, useDepth, useFix, useResults } from "../data/load";
import type { Manifest, Scenario } from "../data/types";
import { dec, int, pct as fmtPct } from "../lib/util";

interface Finding {
  figure: string;
  unit: string;
  title: string;
  body: string;
}

export default function Findings({ manifest }: { manifest?: Manifest }) {
  const { data: res } = useResults();
  const { data: depth } = useDepth();
  const { data: fix } = useFix();
  const [s20, setS20] = useState<Scenario>();
  useEffect(() => {
    fetchJSON<Scenario>("scenario_20.json").then(setS20, () => {});
  }, []);
  const tuned = res?.meters.tuned;
  const spec = res?.meters.spec;
  const m = (r: typeof tuned, k: string) => r?.metrics[k]?.p50;
  const stage2 = depth?.rows.find((r) => (r.lifeline_stages.stage_2 ?? 0) > 0);
  const plan = s20?.cockpit.plan_card;
  const dts = manifest?.district.dts;
  const bungalow = s20?.households.bungalow_ignores_stage;
  const st = manifest?.settings;

  const items: Finding[] = [];
  if (plan && dts && s20)
    items.push({
      figure: `${int(plan.dts_per_stage.stage_1)} of ${int(dts)}`,
      unit: "transformers at stage 1",
      title: `a ${s20.pct}% shortfall needs only stage 1`,
      body: `The other ${int(plan.dts_per_stage.stage_0)} stay untouched${stage2 ? `; stage 2 first appears at ${fmtPct(stage2.shortfall)}` : ""}. An AC with the fridge, fans and lights is over the ${dec(
        manifest?.stages[0]?.limit_kw,
        1,
      )} kW limit, so most AC homes switch the AC off first.`,
    });
  if (tuned)
    items.push({
      figure: int(m(tuned, "lifeline.max_connections_dark")),
      unit: "connections switched off",
      title: "nobody is switched off by the utility",
      body: `In the worst evening of a typical summer; even rotation leaves ${int(m(tuned, "rotation.max_connections_dark"))} dark and poorest‑first ${int(
        m(tuned, "poorest_first.max_connections_dark"),
      )}.`,
    });
  if (tuned)
    items.push({
      figure: dec(m(tuned, "lifeline.essential_hours_lost_compliant_per_conn_year"), 2),
      unit: "hours a year without supply",
      title: "almost zero for homes that follow the stage",
      body: `Brief spikes still trip a meter now and then; under rotation every home loses ${dec(m(tuned, "rotation.essential_hours_lost_per_conn_year"), 1)} hours. Almost zero, not zero.`,
    });
  if (tuned && spec)
    items.push({
      figure: int(m(tuned, "lifeline.relay_ops_per_meter_year_max")),
      unit: "relay operations, busiest meter",
      title: "we recommend the tuned meter setting",
      body: `Tripping after ${st?.meter.tuned.persist_min ?? "n/a"} minutes over the limit, with lockout to the end of the stage, against ${int(
        m(spec, "lifeline.relay_ops_per_meter_year_max"),
      )} a summer as specified.`,
    });
  if (bungalow)
    items.push({
      figure: `Rs ${dec(bungalow.rebate_inr, 0)}`,
      unit: `rebate after ${int(bungalow.trips)} trips`,
      title: "no rebate in an evening the meter tripped",
      body: "Paying it would reward ignoring the stage; the receipt says why and how to earn next time.",
    });
  if (tuned)
    items.push({
      figure: fmtPct(m(tuned, "lifeline.events_delivered_share")),
      unit: "evenings within the limit",
      title: "watch and adjust holds every block",
      body: `Every 15‑minute block met the limit, the load checked every ${st?.feedback_every_min ?? "few"} minutes (rotation ${fmtPct(
        m(tuned, "rotation.events_delivered_share"),
      )}); the worst restart is ${fmtPct(m(tuned, "lifeline.restart_excess_15min_max"), 1)} over a normal evening.`,
    });
  if (fix)
    items.push({
      figure: fmtPct(fix.numbers.change.neutral_current_reduction_share),
      unit: "less neutral current",
      title: "fix before tap, on our test transformer",
      body: `${int(fix.numbers.moves)} service‑wire moves. One tap lower makes room for ${int(fix.hosting.one_tap_lower.total_kw)} kW of rooftop solar instead of ${int(
        fix.hosting.today.total_kw,
      )}, but puts ${fmtPct(fix.hosting.one_tap_lower.evening_home_steps_below_limit_share)} of evening readings under the voltage limit; after rebalancing, ${fmtPct(
        fix.hosting.one_tap_lower_after_rebalancing.evening_home_steps_below_limit_share,
      )}.`,
    });

  const run = tuned ?? spec;
  return (
    <section id="findings" className="section section--findings" aria-labelledby="findings-h">
      <div className="container">
        <header className="head head--stack">
          <h2 id="findings-h">Key results and what they assume</h2>
          <p className="lead">Each figure is read from the simulation’s results files. The list after them says what the simulation assumes and cannot show yet.</p>
        </header>
        <ol className="findings">
          {items.map((it) => (
            <li key={it.title}>
              <p className="findings__figure">
                <span className="num">{it.figure}</span> <span className="findings__unit">{it.unit}</span>
              </p>
              <h3>{it.title}</h3>
              <p>{it.body}</p>
            </li>
          ))}
        </ol>

        <div id="limits" className="limits">
          <h3>what this cannot tell you yet</h3>
          <ul>
            <li>
              <strong>Everything here is simulated.</strong> Homes, appliances and behaviour are models with stated assumptions, until they are calibrated with real smart‑meter,
              outage and survey data.
            </li>
            <li>
              <strong>Our own power‑flow solver</strong> is not yet cross‑checked against pandapower or OpenDSS.
            </li>
            <li>
              <strong>The platform reads the simulated world directly;</strong> the head‑end boundary holds for commands, not yet for readings.
            </li>
            <li>
              <strong>The gap forecast</strong> is trained on synthetic history.
            </li>
            <li>
              <strong>Fix‑layer results are for one simulated transformer</strong> and change with how unbalanced a real one is.
            </li>
            {run && (
              <li>
                <strong>Run size:</strong> {int(run.summers)} simulated summers of {int(run.events_per_summer)} evenings each.
              </li>
            )}
          </ul>
        </div>
      </div>
    </section>
  );
}
