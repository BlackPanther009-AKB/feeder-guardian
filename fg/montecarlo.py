"""
The proof engine: 1,000 simulated summers.

Each summer has a number of shortfall evenings (30 by default, the blueprint's
assumption). Each evening draws its own depth, length, temperature and
household compliance. The same evenings are run three ways (Feeder Guardian,
even rotation, poorest-first), and results are summarised across summers as
P10 / P50 / P90 ranges.

Every number in the deck, the form and the video should come from the
results file this writes (results/results.json). Nobody types numbers by hand.

Runtime: about 1.3 s per evening on one core (three methods, 240 simulated
minutes, 9,450 homes). 1,000 summers x 30 evenings is about 11 core-hours: use
--workers set to your number of cores and run it overnight. Use 20-50 summers
while developing.

The learned stage response is cached per setting (see engine.response_cache_path),
so the spec-meter and tuned-meter runs each use the response learned for them.
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from fg import config as C
from fg.baselines import new_rotation_state
from fg.engine import Event, Settings, default_response, run_event
from fg.platform.ledger import Ledger
from fg.world.district import build_district

RESULTS = Path(__file__).resolve().parent.parent / "results"
RESPONSE_CACHE = RESULTS / "response_model.json"
MODES = ("lifeline", "rotation", "poorest_first")


def sample_events(rng: np.random.Generator, n: int, summer_seed: int,
                  shift_participation: float = 0.0) -> List[Event]:
    """
    Event distribution [assumption - calibrate with Prayas ESMI outage data and SLDC shortage records]:
      depth:  5-50% of demand, most events 10-25% (Beta(2.5, 7) scaled to 0-0.7)
      length: 60-180 minutes
      temperature: 37 +/- 2.5 C
      compliance: 75-95% of households follow the stage
    """
    evs = []
    for k in range(n):
        depth = float(np.clip(rng.beta(2.5, 7.0) * 0.7, 0.05, 0.50))
        window = int(rng.choice([60, 90, 120, 150, 180], p=[0.15, 0.25, 0.30, 0.20, 0.10]))
        temp = float(np.clip(rng.normal(37.0, 2.5), 31.0, 45.0))
        comp = float(rng.uniform(0.75, 0.95))
        evs.append(Event(shortfall=depth, window_min=window, temp_c=temp, compliance_share=comp,
                         seed=summer_seed * 1000 + k, shift_participation=shift_participation))
    return evs


# --- worker state (one district per process, built once) ---
_W: Dict = {}


def _init_worker(district_seed: int, settings: Settings):
    d = build_district(seed=district_seed)
    _W["d"] = d
    _W["rm"] = default_response(d, RESPONSE_CACHE, settings)
    _W["settings"] = settings


def run_summer(args) -> Dict:
    summer_seed, n_events, shift_participation = args
    d, rm, settings = _W["d"], _W["rm"], _W["settings"]
    rng = np.random.default_rng(summer_seed)
    events = sample_events(rng, n_events, summer_seed, shift_participation)
    ledger = Ledger(d.d_hat, d.dt, d.cls_names, d.critical)
    rot = new_rotation_state(d.n_dt, rng)
    rot_poor = new_rotation_state(d.n_dt, rng)
    ops = np.zeros(d.n)
    acc = {m: {"essential_hours": 0.0, "dark_hours": 0.0, "dark_low_hours": 0.0, "max_dark": 0,
               "delivered_events": 0, "dt_over": 0, "restart_excess_max": -1.0,
               "restart_excess_15min_max": -1.0} for m in MODES}
    life = {"nuisance": [], "noncompliant_tripped": [], "ess_compliant": 0.0, "ess_noncompliant": 0.0,
            "delivered_vs_gap": [], "fallback_events": 0, "low_changed": [], "feeder_C_affected": [],
            "restart_ratio": [], "no_event_restart": [], "dt_over_no_event": 0, "dt_over_no_event_fixed": 0,
            "load_vs_limit": [], "worst_block": [], "feedback_actions": [], "held_back": []}
    per_event = []
    for ev in events:
        r_life = run_event(d, ev, rm, settings, modes=("lifeline",), ledger=ledger, keep_arrays=True)["lifeline"]
        r_rot = run_event(d, ev, rm, settings, modes=("rotation",), rotation=rot)["rotation"]
        r_poor = run_event(d, ev, rm, settings, modes=("poorest_first",), rotation=rot_poor)["poorest_first"]
        ops += r_life.pop("_ops")
        r_life.pop("_off_min"); r_life.pop("_dark_min")
        for m, r in (("lifeline", r_life), ("rotation", r_rot), ("poorest_first", r_poor)):
            a = acc[m]
            a["essential_hours"] += r["essential_hours_lost"]
            a["dark_hours"] += r["dark_conn_hours"]
            a["dark_low_hours"] += r["dark_conn_hours"] * r["low_income_share_of_dark"]
            a["max_dark"] = max(a["max_dark"], r["connections_dark_max"])
            a["delivered_events"] += int(r["target_delivery_blocks"] >= 1.0)
            a["dt_over"] += r["dt_over_dt_minutes"]
            a["restart_excess_max"] = max(a["restart_excess_max"], r["restart_excess_1min"])
            a["restart_excess_15min_max"] = max(a["restart_excess_15min_max"], r["restart_excess_15min"])
        life["nuisance"].append(r_life.get("nuisance_trip_share", 0.0))
        life["noncompliant_tripped"].append(r_life.get("noncompliant_tripped_share", 0.0))
        life["ess_compliant"] += r_life.get("essential_hours_lost_compliant", 0.0)
        life["ess_noncompliant"] += r_life.get("essential_hours_lost_noncompliant", 0.0)
        life["delivered_vs_gap"].append(r_life["delivered_vs_gap"])
        life["load_vs_limit"].append(r_life["window_load_vs_limit"])
        life["worst_block"].append(r_life["worst_block_vs_limit"])
        life["feedback_actions"].append(len(r_life.get("feedback_actions", [])))
        life["held_back"].append(r_life["post_window_held_back_vs_window"])
        life["fallback_events"] += int(r_life["plan"]["fallback_kw"] > 0)
        life["low_changed"].append(r_life["homes_changed_share_by_class"]["low"])
        life["feeder_C_affected"].append(r_life["homes_affected_share_by_feeder"]["C"])
        life["restart_ratio"].append(r_life["restart_peak_ratio"])
        life["no_event_restart"].append(r_life["restart_peak_ratio_no_event"])
        life["dt_over_no_event"] += r_life["dt_over_dt_minutes_no_event"]
        life["dt_over_no_event_fixed"] += r_life["dt_over_dt_minutes_no_event_after_fix"]
        per_event.append({"summer": summer_seed, "shortfall": ev.shortfall, "window_min": ev.window_min,
                          "temp_c": ev.temp_c, "compliance": ev.compliance_share,
                          **{f"{m}_dark_max": r["connections_dark_max"] for m, r in
                             (("lifeline", r_life), ("rotation", r_rot), ("poorest_first", r_poor))},
                          **{f"{m}_essential_hours": r["essential_hours_lost"] for m, r in
                             (("lifeline", r_life), ("rotation", r_rot), ("poorest_first", r_poor))},
                          "lifeline_delivered_vs_gap": r_life["delivered_vs_gap"],
                          "lifeline_window_load_vs_limit": r_life["window_load_vs_limit"],
                          "lifeline_worst_block_vs_limit": r_life["worst_block_vs_limit"],
                          "lifeline_feedback_actions": len(r_life.get("feedback_actions", [])),
                          "lifeline_nuisance": r_life.get("nuisance_trip_share", 0.0),
                          "lifeline_stage_mix": r_life["plan"]["dts_per_stage"]})
    n_ev = len(events)
    N = d.n
    out = {"summer": summer_seed, "events": n_ev}
    for m in MODES:
        a = acc[m]
        out[f"{m}.essential_hours_lost_per_conn_year"] = a["essential_hours"] / N
        out[f"{m}.dark_conn_hours_year"] = a["dark_hours"]
        out[f"{m}.max_connections_dark"] = a["max_dark"]
        out[f"{m}.low_income_share_of_dark"] = a["dark_low_hours"] / a["dark_hours"] if a["dark_hours"] > 0 else 0.0
        out[f"{m}.events_delivered_share"] = a["delivered_events"] / n_ev
        out[f"{m}.dt_overload_dt_minutes_year"] = a["dt_over"]
        out[f"{m}.restart_excess_max"] = a["restart_excess_max"]
        out[f"{m}.restart_excess_15min_max"] = a["restart_excess_15min_max"]
    out["lifeline.nuisance_trip_share_mean"] = float(np.mean(life["nuisance"]))
    out["lifeline.noncompliant_tripped_share_mean"] = float(np.mean(life["noncompliant_tripped"]))
    out["lifeline.essential_hours_lost_compliant_per_conn_year"] = life["ess_compliant"] / N
    out["lifeline.essential_hours_lost_noncompliant_per_conn_year"] = life["ess_noncompliant"] / N
    out["lifeline.delivered_vs_gap_mean"] = float(np.mean(life["delivered_vs_gap"]))
    out["lifeline.window_load_vs_limit_mean"] = float(np.mean(life["load_vs_limit"]))
    out["lifeline.worst_block_vs_limit_max"] = float(np.max(life["worst_block"]))
    out["lifeline.feedback_actions_per_event_mean"] = float(np.mean(life["feedback_actions"]))
    out["lifeline.post_window_held_back_vs_window_mean"] = float(np.mean(life["held_back"]))
    out["lifeline.fallback_events"] = life["fallback_events"]
    out["lifeline.low_income_homes_changed_share_mean"] = float(np.mean(life["low_changed"]))
    out["lifeline.feeder_C_homes_affected_share_mean"] = float(np.mean(life["feeder_C_affected"]))
    out["lifeline.relay_ops_per_meter_year_mean"] = float(ops.mean())
    out["lifeline.relay_ops_per_meter_year_max"] = float(ops.max())
    out["no_event.dt_overload_dt_minutes_year"] = life["dt_over_no_event"]
    out["no_event.dt_overload_dt_minutes_year_after_fix"] = life["dt_over_no_event_fixed"]
    audit = ledger.equity_audit()
    out["ledger.curtailed_share_top_fifth"] = audit.get("share_from_top_fifth", 0.0)
    out["ledger.curtailed_share_low_income"] = audit.get("share_by_class", {}).get("low", 0.0)
    out["ledger.rebates_inr_year"] = audit.get("rebates_inr_total", 0.0)
    out["ledger.curtailed_kwh_year"] = audit.get("curtailed_kwh_total", 0.0)
    out["_events"] = per_event
    return out


def summarise(summers: List[Dict]) -> Dict:
    keys = [k for k in summers[0] if not k.startswith("_") and k not in ("summer", "events")]
    out = {}
    for k in keys:
        v = np.array([s[k] for s in summers], dtype=float)
        out[k] = {"p10": float(np.percentile(v, 10)), "p50": float(np.percentile(v, 50)),
                  "p90": float(np.percentile(v, 90)), "mean": float(v.mean())}
    return out


def by_depth(events: List[Dict], edges=(0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50)) -> List[Dict]:
    rows = []
    sh = np.array([e["shortfall"] for e in events])
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = (sh >= lo) & (sh < hi + (1e-9 if hi == edges[-1] else 0))
        if not sel.any():
            continue
        row = {"shortfall_from": lo, "shortfall_to": hi, "events": int(sel.sum())}
        for m in MODES:
            row[f"{m}_dark_max_mean"] = float(np.mean([events[i][f"{m}_dark_max"] for i in np.flatnonzero(sel)]))
        idx = np.flatnonzero(sel)
        row["lifeline_delivered_vs_gap_mean"] = float(np.mean([events[i]["lifeline_delivered_vs_gap"] for i in idx]))
        row["lifeline_window_load_vs_limit_mean"] = float(np.mean([events[i]["lifeline_window_load_vs_limit"]
                                                                   for i in idx]))
        rows.append(row)
    return rows


def targets(s: Dict) -> List[Dict]:
    """The blueprint's targets, checked against the P50 (and P90 where the worst case matters)."""
    def g(k, q="p50"):
        return s[k][q]
    rows = [
        ("No connection switched off by the utility, shortfalls up to 50%",
         "lifeline.max_connections_dark", "p90", lambda v: v == 0, "= 0"),
        ("Events where the 15-min limit was met in every block", "lifeline.events_delivered_share",
         "p50", lambda v: v >= 0.95, ">= 95%"),
        ("Compliant homes tripped by spikes (nuisance), mean per event", "lifeline.nuisance_trip_share_mean",
         "p50", lambda v: v < 0.05, "< 5%"),
        ("Relay operations per meter per year, average", "lifeline.relay_ops_per_meter_year_mean",
         "p50", lambda v: v < 30, "< 30"),
        ("Relay operations per meter per year, worst meter", "lifeline.relay_ops_per_meter_year_max",
         "p90", lambda v: v < 240, "< 240"),
        ("Restart peak above a normal evening's (15-min blocks), worst event of the summer",
         "lifeline.restart_excess_15min_max", "p50", lambda v: v <= 0.02, "<= +2%"),
        ("Restart peak above a normal evening's (1-min), worst event of the summer",
         "lifeline.restart_excess_max", "p50", lambda v: v <= 0.03, "<= +3%"),
        ("Low-income homes that change anything, mean per event", "lifeline.low_income_homes_changed_share_mean",
         "p50", lambda v: v < 0.05, "< 5%"),
    ]
    out = []
    for name, key, q, ok, tgt in rows:
        v = g(key, q)
        out.append({"target": name, "metric": key, "quantile": q, "value": v, "goal": tgt, "met": bool(ok(v))})
    return out


def run(n_summers: int = 50, events_per_summer: int = C.ECON.events_per_year, workers: Optional[int] = None,
        seed: int = 2026, district_seed: int = 2026, settings: Settings = Settings(),
        shift_participation: float = 0.0, out_dir: Path = RESULTS, tag: str = "") -> Dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    d = build_district(seed=district_seed)
    default_response(d, RESPONSE_CACHE, settings)          # make sure the cache exists before forking
    workers = workers or max(1, (os.cpu_count() or 2) - 0)
    t0 = time.time()
    args = [(seed + i, events_per_summer, shift_participation) for i in range(n_summers)]
    if workers == 1:
        _init_worker(district_seed, settings)
        summers = [run_summer(a) for a in args]
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker,
                                 initargs=(district_seed, settings)) as ex:
            summers = list(ex.map(run_summer, args, chunksize=1))
    events = [e for s in summers for e in s.pop("_events")]
    summ = summarise(summers)
    result = {
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "runtime_s": round(time.time() - t0, 1),
        "summers": n_summers, "events_per_summer": events_per_summer,
        "district": build_district(seed=district_seed).summary(),
        "settings": {"meter": asdict(settings.meter), "behaviour": asdict(settings.behaviour),
                     "stagger_min": settings.stagger_min, "soft_landing_min": settings.soft_landing_min,
                     "soft_limit_kw": settings.soft_limit_kw, "plan_mode": settings.plan_mode,
                     "margin": settings.margin, "apply_fix": settings.apply_fix,
                     "shift_participation": shift_participation},
        "metrics": summ,
        "by_shortfall_depth": by_depth(events),
        "targets": targets(summ),
    }
    name = f"results{('_' + tag) if tag else ''}"
    (out_dir / f"{name}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    import csv
    with open(out_dir / f"{name}_events.csv", "w", newline="", encoding="utf-8") as fh:
        cols = [k for k in events[0] if k != "lifeline_stage_mix"]
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for e in events:
            w.writerow({k: e[k] for k in cols})
    return result
