"""
Command line: run any part of Feeder Guardian and print its numbers.

    python -m fg --help
    python -m fg skeleton                 # blueprint numbers from class averages (< 1 s)
    python -m fg meter-check              # worst-case household under each meter setting
    python -m fg calibrate                # learn the stage response (saved to results/)
    python -m fg event --shortfall 0.2    # one evening, three methods side by side
    python -m fg montecarlo --summers 50  # the proof engine (use 1000 for the final run)
    python -m fg phase-id                 # phase identification accuracy vs days of data
    python -m fg rebalance                # Fix layer: identify -> work order -> power flow
    python -m fg twin                     # mapping errors, loss location, solar hosting
    python -m fg health                   # transformer ageing and early fault warning
    python -m fg forecast                 # gap radar: day-ahead and 3 pm decision
    python -m fg battery                  # shared battery dispatch on one DT
    python -m fg economics                # sustainability ledger and unit economics
    python -m fg messages                 # household messages (Hindi, English)
    python -m fg headend-demo             # signed commands, safety checks, DLMS mapping
    python -m fg exchange                 # capacity rights exchange (experimental)
    python -m fg data-check --meters x.csv  # calibrate against real data (see docs/DATA_CONTRACTS.md)
    python -m fg demo-data                # data for the demo screens: results/demo/*.json + previews
    python -m fg web-export               # everything the website shows: web/public/data/*.json
    python -m fg report                   # charts + results/REPORT.md
    python -m fg all --quick              # everything, small sizes (about 1-2 minutes)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

RESULTS = Path(__file__).resolve().parent.parent / "results"


def _print(title: str, obj) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(obj, indent=1, default=_default))


def _default(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    return str(o)


def _district_and_response(recalibrate: bool = False, settings=None):
    from fg.engine import Settings, default_response, response_cache_path
    from fg.world.district import build_district
    settings = settings or Settings()
    d = build_district()
    cache = RESULTS / "response_model.json"
    path = response_cache_path(cache, d, settings)
    if recalibrate and path.exists():
        path.unlink()
    return d, default_response(d, cache, settings)


# ---------------------------------------------------------------------------
def cmd_skeleton(a):
    from fg.skeleton import skeleton
    _print(f"Walking skeleton, {int(a.shortfall * 100)}% shortfall", skeleton(a.shortfall))


def cmd_meter_check(a):
    from fg import config as C
    from fg.config import MeterSettings
    from fg.world.meters import worst_case_household
    _print("Worst-case household (always over the limit), 2-hour window", {
        "spec_meter (TP Central Odisha)": worst_case_household(C.SPEC_METER),
        "spec + lockout to window end": worst_case_household(MeterSettings(lockout_to_window_end=True)),
        "tuned (3-min persistence + lockout to end)": worst_case_household(C.TUNED_METER)})


def cmd_calibrate(a):
    from fg import config as C
    from fg.engine import Settings, response_cache_path
    t = time.time()
    s = Settings(meter=C.TUNED_METER if a.meter == "tuned" else C.SPEC_METER)
    d, rm = _district_and_response(recalibrate=True, settings=s)
    _print("Learned stage response (kW reduction by usual-demand bin)", {
        "bins_kw": np.round(rm.bin_edges, 2), "stage_reduction_kw": np.round(rm.reduction, 3),
        "saved_to": str(response_cache_path(RESULTS / "response_model.json", d, s)),
        "seconds": round(time.time() - t, 1)})


def cmd_event(a):
    from fg import config as C
    from fg.engine import Event, Settings, run_event
    ev = Event(shortfall=a.shortfall, window_min=a.window, temp_c=a.temp, compliance_share=a.compliance,
               seed=a.seed, shift_participation=a.shift, store_kw=a.store)
    s = Settings(meter=C.TUNED_METER if a.meter == "tuned" else C.SPEC_METER, feedback=not a.no_feedback)
    d, rm = _district_and_response(settings=s)
    t = time.time()
    r = run_event(d, ev, rm, s)
    keys = ["connections_dark_max", "dark_conn_hours", "essential_hours_lost", "low_income_share_of_dark",
            "target_delivery_blocks", "worst_block_vs_limit", "window_load_vs_limit", "delivered_vs_gap",
            "restart_excess_1min", "restart_excess_15min", "dt_over_dt_minutes", "relay_ops_mean",
            "homes_changed_share_by_class"]
    table = {m: {k: r[m].get(k) for k in keys} for m in r}
    life = r["lifeline"]
    table["lifeline"].update({k: life.get(k) for k in ("nuisance_trip_share", "noncompliant_tripped_share",
                                                       "plan", "feedback_actions", "dts_per_stage_final")})
    table["seconds"] = round(time.time() - t, 1)
    _print(f"One evening: {int(a.shortfall * 100)}% shortfall, {a.window} min, {a.temp} C", table)


def cmd_montecarlo(a):
    from fg import config as C
    from fg.engine import Settings
    from fg.montecarlo import run
    s = Settings(meter=C.TUNED_METER if a.meter == "tuned" else C.SPEC_METER)
    tag = a.tag if a.tag is not None else ("tuned_meter" if a.meter == "tuned" else "")
    r = run(n_summers=a.summers, events_per_summer=a.events, workers=a.workers, seed=a.seed, settings=s,
            shift_participation=a.shift, tag=tag)
    _print("Targets", r["targets"])
    _print("Key metrics (P10 / P50 / P90)", {k: [round(v["p10"], 3), round(v["p50"], 3), round(v["p90"], 3)]
                                             for k, v in r["metrics"].items()})
    print(f"\nSaved results{('_' + tag) if tag else ''}.json and _events.csv in {RESULTS} "
          f"({r['runtime_s']} s)")


def cmd_phase_id(a):
    from fg.platform.phase_id import accuracy_vs_days
    days = tuple(int(x) for x in a.days.split(","))
    _print(f"Phase identification ({int(a.unmetered * 100)}% unmetered load)",
           accuracy_vs_days(days, unmetered_share=a.unmetered))


def cmd_rebalance(a):
    from fg.platform.rebalance import demo
    r = demo(days=a.days, unmetered_share=a.unmetered)
    wo = r.pop("work_order")
    _print("Fix layer on one DT", r)
    _print("Work order for the lineman", wo)


def cmd_twin(a):
    from fg.platform.twin import detect_mapping_errors, hosting_report, locate_losses
    _print("Mapping errors (two DTs, 4% of homes recorded under the wrong DT)", detect_mapping_errors())
    _print("Loss location (a 3 kW evening hook)", locate_losses())
    _print("Rooftop solar hosting capacity", hosting_report())


def cmd_health(a):
    from fg.platform.health import ageing_demo, fault_detection_demo
    _print("Transformer ageing over a hot week, before and after rebalancing", ageing_demo())
    _print("Early warning of a developing winding fault", fault_detection_demo())


def cmd_forecast(a):
    from fg.platform.forecast import evaluate_radar
    _print("Gap radar (trained on synthetic history; replace with SLDC data)", evaluate_radar())


def cmd_battery(a):
    from fg.platform.storage import demo
    _print("Shared battery on a DT running 15% over its limit", demo())


def cmd_economics(a):
    from fg.platform.rebalance import demo
    from fg.platform.sustainability import ledger, unit_economics
    from fg.skeleton import skeleton
    fix = demo()
    loss_saved = fix["all_day"]["loss_kw_mean_before"] - fix["all_day"]["loss_kw_mean_after"]
    sk = skeleton(0.20)
    flex_b = 0.20 * sk["feeders"]["B"]["peak_kw"]          # round 1's feeder B, per feeder
    out = {"per_rebalanced_dt": ledger(loss_saved, flexibility_kw=0.0),
           "per_feeder_B_flexibility": ledger(0.0, flexibility_kw=flex_b),
           "whole_district_flexibility": ledger(0.0, flexibility_kw=sk["gap_kw"])}
    out["scope"] = ("losses: ONE rebalanced 200 kVA DT, all-day average over two simulated summer weeks "
                    "(multiply by the DTs rebalanced on a feeder; summer loads overstate a full year). "
                    "Flexibility: the evening reduction the Share layer delivers at a 20% shortfall, valued "
                    "at the tendered price of a 2-hour battery")
    _print("Sustainability ledger", out)
    _print("Unit economics per feeder per year (round 1 model, inputs in fg/config.py)", unit_economics())


def cmd_messages(a):
    from fg.platform.messages import examples
    for k, v in examples().items():
        print(f"\n--- {k} ---\n{v}")


def cmd_headend(a):
    from fg.platform.dlms import stage_to_limiter
    from fg.platform.headend import StageCommand, VirtualHeadEnd, activation_signature, sign
    from fg.world.district import build_district
    d = build_district()
    key = b"demo-key"
    now = [1_750_000_000.0]
    he = VirtualHeadEnd(key, d.dt, d.d_hat, clock=lambda: now[0])
    good = sign(StageCommand("c1", [0, 1, 2], 1.5, int(now[0]) + 600, 120, 7, int(now[0])), key)
    too_low = sign(StageCommand("c2", [3], 0.3, int(now[0]) + 600, 120, 8, int(now[0])), key)
    forged = StageCommand("c3", [4], 1.5, int(now[0]) + 600, 120, 9, int(now[0]), signature="00" * 32)
    out = {"good": he.push_stage_schedule(good), "below_floor": he.push_stage_schedule(too_low),
           "forged": he.push_stage_schedule(forged),
           "fast_lane_activation": he.activate_now(7, activation_signature(key, 7)),
           "fast_lane_bad_signature": he.activate_now(7, "bad")}
    for i in range(5):                     # policy allows 4 commands per DT per hour; the 5th is refused
        c = sign(StageCommand(f"r{i}", [10], 2.0, int(now[0]) + 600, 60, 20 + i, int(now[0])), key)
        out[f"rate_limit_try_{i + 1}"] = he.push_stage_schedule(c)
    _print("Virtual head-end: safety envelope", out)
    _print("The same stage as DLMS/COSEM Limiter settings (class 71)", stage_to_limiter(good))


def cmd_exchange(a):
    from fg.platform.capacity_exchange import exchange
    rng = np.random.default_rng(3)
    n = 12
    dt = np.zeros(n, dtype=int)
    limit = np.full(n, 1.5)
    use = rng.uniform(0.4, 1.4, n)
    r = exchange(limit, use, dt, {0: 1.0, 1: 0.6})
    r["new_limit_kw"] = np.round(r["new_limit_kw"], 2)
    _print("Capacity rights exchange on one DT (experimental)", r)


def cmd_data_check(a):
    from fg.world.calibrate import make_example_files, report
    if a.examples:
        files = make_example_files(a.examples)
        _print("Example files written (generated by the model, NOT real data)", files)
        a.meters, a.outages, a.ownership = files["meters"], files["outages"], files["ownership"]
    mapping = json.loads(a.meter_columns) if a.meter_columns else None
    _print("Calibration report", report(a.meters, a.outages, a.ownership, mapping, a.value_is))


def cmd_demo_data(a):
    from fg import demo
    t = time.time()
    _print(f"What each demo screen will show ({int(a.shortfall * 100)}% shortfall, {a.meter} meter)",
           demo.summary_for_cli(a.shortfall, a.baseline, a.meter))
    files = demo.export(RESULTS / "demo", shortfalls=(a.shortfall, 0.50), baseline=a.baseline, meter=a.meter)
    print("\nScreen data for the interface (JSON) and previews written to:\n  " + "\n  ".join(files.values()))
    print(f"({time.time() - t:.1f} s)")


def cmd_web_export(a):
    from fg import web_export
    shortfalls = web_export.SHORTFALLS if not a.shortfalls else tuple(float(x) for x in a.shortfalls.split(","))
    out = Path(a.out) if a.out else web_export.OUT
    m = web_export.export(out, shortfalls)
    print(f"\nWritten for the website ({m['label']}):")
    for k, v in m["files"].items():
        print(f"  {v['file']:<20} {v['gzip_bytes'] / 1e3:8.0f} kB gzipped")
    for v in m["scenarios"]:
        print(f"  {v['file']:<20} {v['gzip_bytes'] / 1e3:8.0f} kB gzipped  (stage {v['headline_stage']})")


def cmd_report(a):
    from fg.report import build
    r = build(quick=a.quick)
    print("Figures:\n  " + "\n  ".join(r["figures"]))
    print(f"Summary: {r['summary']}")
    if r.get("readme_updated"):
        print("README.md: 'Results so far' and 'What the code found' refreshed from results/results*.json")


def cmd_api(a):
    try:
        import uvicorn
    except ImportError:
        sys.exit("Install the optional API packages first: pip install fastapi uvicorn")
    uvicorn.run("fg.api:app", host=a.host, port=a.port, reload=False)


def cmd_all(a):
    t0 = time.time()
    q = a.quick
    steps = [
        ("skeleton", lambda: cmd_skeleton(argparse.Namespace(shortfall=0.20))),
        ("meter-check", lambda: cmd_meter_check(a)),
        ("event", lambda: cmd_event(argparse.Namespace(shortfall=0.20, window=120, temp=37.0, compliance=0.85,
                                                      seed=5, shift=0.0, store=0.0, meter="spec",
                                                      no_feedback=False))),
        ("montecarlo", lambda: cmd_montecarlo(argparse.Namespace(
            summers=4 if q else 20, events=10 if q else 30, workers=None, seed=2026, meter="spec", shift=0.0,
            tag="quick" if q else "all"))),          # never overwrites results.json (only `montecarlo` does)
        ("phase-id", lambda: cmd_phase_id(argparse.Namespace(days="1,7,14" if q else "1,3,7,14,28",
                                                             unmetered=0.05))),
        ("rebalance", lambda: cmd_rebalance(argparse.Namespace(days=14, unmetered=0.05))),
        ("twin", lambda: cmd_twin(a)),
        ("health", lambda: cmd_health(a)),
        ("forecast", lambda: cmd_forecast(a)),
        ("battery", lambda: cmd_battery(a)),
        ("economics", lambda: cmd_economics(a)),
        ("messages", lambda: cmd_messages(a)),
        ("headend-demo", lambda: cmd_headend(a)),
        ("exchange", lambda: cmd_exchange(a)),
        ("demo-data", lambda: cmd_demo_data(argparse.Namespace(shortfall=0.20, baseline="rotation", meter="tuned"))),
        ("report", lambda: cmd_report(argparse.Namespace(quick=q))),
    ]
    failed = []
    for name, fn in steps:
        t = time.time()
        print(f"\n##### {name} #####")
        try:
            fn()
            print(f"[ok] {name} ({time.time() - t:.1f} s)")
        except Exception as e:  # keep going, report at the end
            import traceback
            traceback.print_exc()
            failed.append(name)
            print(f"[FAILED] {name}: {e}")
    print(f"\nDone in {time.time() - t0:.0f} s. Failed: {failed or 'none'}")
    if failed:
        sys.exit(1)


# ---------------------------------------------------------------------------
def main(argv=None):
    for stream in (sys.stdout, sys.stderr):          # Hindi text prints on any console (Windows too)
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="python -m fg", description="Feeder Guardian prototype")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("skeleton", help="blueprint numbers from class averages")
    s.add_argument("--shortfall", type=float, default=0.20)
    s.set_defaults(fn=cmd_skeleton)

    sub.add_parser("meter-check", help="worst-case household per meter setting").set_defaults(fn=cmd_meter_check)
    s = sub.add_parser("calibrate", help="learn the stage response again (it is cached per setting)")
    s.add_argument("--meter", choices=("spec", "tuned"), default="spec")
    s.set_defaults(fn=cmd_calibrate)

    s = sub.add_parser("event", help="one shortfall evening, three methods")
    s.add_argument("--shortfall", type=float, default=0.20)
    s.add_argument("--window", type=int, default=120)
    s.add_argument("--temp", type=float, default=37.0)
    s.add_argument("--compliance", type=float, default=0.85)
    s.add_argument("--seed", type=int, default=5)
    s.add_argument("--shift", type=float, default=0.0, help="share of pump/washer homes using Sun Hours")
    s.add_argument("--store", type=float, default=0.0, help="kW of shared batteries discharging")
    s.add_argument("--meter", choices=("spec", "tuned"), default="spec")
    s.add_argument("--no-feedback", action="store_true", help="turn off the watch-and-adjust loop")
    s.set_defaults(fn=cmd_event)

    s = sub.add_parser("montecarlo", help="many simulated summers")
    s.add_argument("--summers", type=int, default=50)
    s.add_argument("--events", type=int, default=30)
    s.add_argument("--workers", type=int, default=None)
    s.add_argument("--seed", type=int, default=2026)
    s.add_argument("--meter", choices=("spec", "tuned"), default="spec")
    s.add_argument("--shift", type=float, default=0.0)
    s.add_argument("--tag", default=None,
                   help="results_<tag>.json; default: results.json (spec) or results_tuned_meter.json (tuned)")
    s.set_defaults(fn=cmd_montecarlo)

    s = sub.add_parser("phase-id", help="phase identification accuracy")
    s.add_argument("--days", default="1,3,7,14,28")
    s.add_argument("--unmetered", type=float, default=0.05)
    s.set_defaults(fn=cmd_phase_id)

    s = sub.add_parser("rebalance", help="Fix layer end to end")
    s.add_argument("--days", type=int, default=14)
    s.add_argument("--unmetered", type=float, default=0.05)
    s.set_defaults(fn=cmd_rebalance)

    for name, fn, h in (("twin", cmd_twin, "mapping errors, losses, solar hosting"),
                        ("health", cmd_health, "transformer ageing and fault warning"),
                        ("forecast", cmd_forecast, "gap radar evaluation"),
                        ("battery", cmd_battery, "battery dispatch demo"),
                        ("economics", cmd_economics, "sustainability and unit economics"),
                        ("messages", cmd_messages, "household messages"),
                        ("headend-demo", cmd_headend, "head-end safety checks and DLMS mapping"),
                        ("exchange", cmd_exchange, "capacity rights exchange")):
        sub.add_parser(name, help=h).set_defaults(fn=fn)

    s = sub.add_parser("data-check", help="read real data and suggest config values")
    s.add_argument("--meters", help="CSV of smart-meter readings")
    s.add_argument("--outages", help="CSV of supply interruptions")
    s.add_argument("--ownership", help="CSV of appliance ownership shares")
    s.add_argument("--meter-columns", help='JSON column mapping, e.g. {"value": "kWh_import"}')
    s.add_argument("--value-is", choices=("kwh", "kw"), default="kwh")
    s.add_argument("--examples", metavar="FOLDER", help="write example files there and check them")
    s.set_defaults(fn=cmd_data_check)

    s = sub.add_parser("demo-data", help="data for the demo screens (JSON + preview images)")
    s.add_argument("--shortfall", type=float, default=0.20)
    s.add_argument("--baseline", choices=("rotation", "poorest_first"), default="rotation")
    s.add_argument("--meter", choices=("spec", "tuned"), default="tuned")
    s.set_defaults(fn=cmd_demo_data)

    s = sub.add_parser("web-export", help="data for the website: web/public/data/*.json")
    s.add_argument("--shortfalls", default=None, help="comma-separated, e.g. 0.2,0.5 (default 0.10 to 0.50 by 0.05)")
    s.add_argument("--out", default=None, help="output folder (default web/public/data)")
    s.set_defaults(fn=cmd_web_export)

    s = sub.add_parser("report", help="charts and REPORT.md")
    s.add_argument("--quick", action="store_true")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("api", help="run the virtual head-end HTTP API")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_api)

    s = sub.add_parser("all", help="run everything")
    s.add_argument("--quick", action="store_true")
    s.set_defaults(fn=cmd_all)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
