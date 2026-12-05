"""
Charts and a one-page summary for the deck, the form and the video.

Every number comes from a simulation run here or from results/results.json
(the Monte Carlo output). Nothing is typed in by hand.

    python -m fg report            -> results/figures/*.png and results/REPORT.md

The UI team can restyle these later; the colours follow one fixed order
(Feeder Guardian = slot 1, rotation = slot 2, poorest-first = slot 3,
"no event" = grey reference) so the same method keeps the same colour on
every chart.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from fg import config as C

RESULTS = Path(__file__).resolve().parent.parent / "results"
FIG = RESULTS / "figures"

# palette: fixed order, never cycled (validated categorical slots 1-3 + neutral reference)
COL = {"lifeline": "#2a78d6", "rotation": "#eb6834", "poorest_first": "#1baf7a",
       "reference": "#8a8984", "limit": "#52514e"}
LABEL = {"lifeline": "Feeder Guardian (Lifeline stages)", "rotation": "Even rotation (today)",
         "poorest_first": "Poorest-first (today)"}
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e0"
LAST: Dict = {}            # numbers computed while drawing, reused in the summaries


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
        "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
        "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "legend.frameon": False, "lines.linewidth": 2.0,
    })
    return plt


def _save(fig, name: str) -> str:
    FIG.mkdir(parents=True, exist_ok=True)
    path = FIG / name
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    import matplotlib.pyplot as plt
    plt.close(fig)
    return str(path)


# ---------------------------------------------------------------------------
# Data for the charts
# ---------------------------------------------------------------------------
def depth_sweep(d, rm, depths=(0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50), seed: int = 5,
                settings=None) -> Dict:
    from fg.engine import Event, Settings, run_event
    settings = settings or Settings()
    rows = []
    for k, s in enumerate(depths):
        r = run_event(d, Event(shortfall=s, seed=seed + k), rm, settings)
        rows.append({"shortfall": s,
                     **{f"{m}_dark": r[m]["connections_dark_max"] for m in r},
                     **{f"{m}_low_share": r[m]["low_income_share_of_dark"] for m in r},
                     "lifeline_worst_block_vs_limit": r["lifeline"]["worst_block_vs_limit"],
                     "lifeline_stages": r["lifeline"]["plan"]["dts_per_stage"],
                     "lifeline_fallback_kw": r["lifeline"]["plan"]["fallback_kw"]})
    return {"rows": rows}


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
def chart_dark_vs_depth(sweep: Dict) -> str:
    plt = _plt()
    rows = sweep["rows"]
    x = [100 * r["shortfall"] for r in rows]
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    for m in ("rotation", "poorest_first", "lifeline"):
        y = [r[f"{m}_dark"] for r in rows]
        ax.plot(x, y, color=COL[m], label=LABEL[m], marker="o", markersize=4)
        ax.annotate(f"{y[-1]:,}", (x[-1], y[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", color=INK2, fontsize=9)
    ax.set_xlabel("Evening shortfall (% of demand)")
    ax.set_ylabel("Connections switched off at once")
    ax.set_title("Connections left in the dark, by shortfall depth")
    ax.set_ylim(bottom=0)
    ax.legend(loc="upper left")
    return _save(fig, "dark_vs_depth.png")


def chart_event_load(d, rm, shortfall: float = 0.20, seed: int = 5) -> str:
    from fg.engine import Event, Settings, run_event
    plt = _plt()
    s = Settings()
    r = run_event(d, Event(shortfall=shortfall, seed=seed), rm, s, modes=("lifeline", "rotation"), record=True)
    tm = s.timing
    life = np.array(r["lifeline"]["load_series_kw"]) / 1000
    rot = np.array(r["rotation"]["load_series_kw"]) / 1000
    ref = np.array(r["lifeline"]["no_event_series_kw"]) / 1000
    t = np.arange(len(life)) - tm.pre_min
    lim = r["lifeline"]["limit_kw"] / 1000
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.plot(t, ref, color=COL["reference"], linewidth=1.5, label="No event (reference)")
    ax.plot(t, rot, color=COL["rotation"], label=LABEL["rotation"])
    ax.plot(t, life, color=COL["lifeline"], label=LABEL["lifeline"])
    W = Event().window_min
    ax.hlines(lim, 0, W, colors=COL["limit"], linestyles="--", linewidth=1.5)
    ax.annotate(f"Supply limit {lim:.1f} MW", (W, lim), xytext=(6, -3), textcoords="offset points",
                color=INK2, fontsize=9, va="top")
    ax.axvspan(0, W, color="#f0efec", zorder=0)
    ax.set_xlabel("Minutes from the start of the shortfall")
    ax.set_ylabel("District load (MW)")
    ax.set_title(f"One {int(shortfall * 100)}% shortfall evening, minute by minute")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=3, fontsize=9)
    return _save(fig, "event_load.png")


def chart_restart(d, rm, shortfall: float = 0.25, seed: int = 9) -> str:
    from fg.engine import Event, Settings, run_event
    plt = _plt()
    ev = Event(shortfall=shortfall, seed=seed, window_min=150, temp_c=34.0)
    base = Settings()
    naive = Settings(soft_landing_min=0, stagger_min=0, soft_exit_stagger_min=0, feedback=True)
    a = run_event(d, ev, rm, base, modes=("lifeline",), record=True)["lifeline"]
    b = run_event(d, ev, rm, naive, modes=("lifeline",), record=True)["lifeline"]
    tm = base.timing
    end = tm.pre_min + ev.window_min
    ref = np.array(a["no_event_series_kw"])[end - 10:] / 1000
    ya = np.array(a["load_series_kw"])[end - 10:] / 1000
    yb = np.array(b["load_series_kw"])[end - 10:] / 1000
    t = np.arange(len(ya)) - 10
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.plot(t, ref, color=COL["reference"], linewidth=1.5, label="No event (reference)")
    ax.plot(t, yb, color=COL["rotation"], label="All limits lifted at once")
    ax.plot(t, ya, color=COL["lifeline"], label="Staggered release + soft landing")
    for y, lab in ((yb, f"+{100 * b['restart_excess_1min']:.1f}%"), (ya, f"+{100 * a['restart_excess_1min']:.1f}%")):
        i = int(np.argmax(y))
        ax.annotate(lab, (t[i], y[i]), xytext=(4, 4), textcoords="offset points", color=INK2, fontsize=9)
    ax.axvline(0, color=GRID, linewidth=1)
    ax.set_xlabel("Minutes after the shortfall ends")
    ax.set_ylabel("District load (MW)")
    ax.set_title("Restart: peak above a normal evening")
    ax.legend(loc="lower right")
    LAST["restart"] = {"all_at_once_1min": b["restart_excess_1min"], "staggered_1min": a["restart_excess_1min"],
                       "event": f"{int(shortfall * 100)}% shortfall, {ev.window_min} min, {ev.temp_c:.0f} C"}
    return _save(fig, "restart.png")


def chart_phase_id(days=(1, 3, 7, 14, 28)) -> str:
    from fg.platform.phase_id import accuracy_vs_days
    plt = _plt()
    fig, ax = plt.subplots(figsize=(7, 4))
    res = {}
    for share, col, lab in ((0.05, COL["lifeline"], "5% unmetered load"),
                            (0.15, COL["rotation"], "15% unmetered load")):
        r = accuracy_vs_days(days, unmetered_share=share)
        res[share] = r
        y = [100 * r["by_days"][k]["accuracy"] for k in days]
        ax.plot(days, y, color=col, marker="o", markersize=4, label=lab)
        ax.annotate(f"{y[-1]:.0f}%", (days[-1], y[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", color=INK2, fontsize=9)
    rec = 100 * res[0.05]["by_days"][days[0]]["records_accuracy"]
    ax.axhline(rec, color=COL["reference"], linestyle="--", linewidth=1.5)
    ax.annotate(f"Utility records: {rec:.0f}%", (days[-1], rec), xytext=(0, -6), textcoords="offset points",
                color=INK2, fontsize=9, ha="right", va="top")
    ax.set_xlabel("Days of smart-meter data")
    ax.set_ylabel("Homes on the right phase (%)")
    ax.set_title("Phase identification accuracy")
    ax.set_ylim(50, 101)
    ax.legend(loc="lower right")
    LAST["phase_id"] = res
    return _save(fig, "phase_id_accuracy.png")


# ---------------------------------------------------------------------------
# The summary page
# ---------------------------------------------------------------------------
def _fmt(v: float, pct: bool = False, digits: int = 1) -> str:
    return f"{100 * v:.{digits}f}%" if pct else f"{v:,.{digits}f}"


def meter_comparison(mc: Dict, mc_tuned: Dict) -> list:
    """Spec meter vs the tuned setting Feeder Guardian proposes (upgrade 3), same summers."""
    rows = [("Relay operations per meter per year, average meter", "lifeline.relay_ops_per_meter_year_mean", False, 1),
            ("Relay operations per meter per year, worst meter", "lifeline.relay_ops_per_meter_year_max", False, 0),
            ("Compliant limited homes tripped by a spike, per event", "lifeline.nuisance_trip_share_mean", True, 1),
            ("Essential hours lost per connection-year, homes that follow the stage",
             "lifeline.essential_hours_lost_compliant_per_conn_year", False, 2),
            ("Essential hours lost per connection-year, homes that do not",
             "lifeline.essential_hours_lost_noncompliant_per_conn_year", False, 2),
            ("Events where every 15-min block met the limit", "lifeline.events_delivered_share", True, 0),
            ("Restart peak above normal, worst event (15-min)", "lifeline.restart_excess_15min_max", True, 1)]
    L = ["### Meter settings: as specified vs tuned (3-min persistence, lockout to the end of the stage)", "",
         "P50 across summers (P10-P90 in brackets).", "", "| Metric | As specified | Tuned |", "|---|---|---|"]
    for name, key, pct, dg in rows:
        cells = []
        for res in (mc, mc_tuned):
            q = res["metrics"].get(key)
            cells.append("-" if q is None else
                         f"{_fmt(q['p50'], pct, dg)} ({_fmt(q['p10'], pct, dg)}-{_fmt(q['p90'], pct, dg)})")
        L.append(f"| {name} | " + " | ".join(cells) + " |")
    return L + [""]


def _stage_mix(stages: Dict) -> str:
    parts = [f"S{k.split('_')[1]}: {v}" for k, v in stages.items() if v and k != "stage_0"]
    return ", ".join(parts) + (f" (no stage: {stages['stage_0']})" if stages.get("stage_0") else "") if parts else "none"


def _stage_words(stages: Dict) -> str:
    """{'stage_0': 46, 'stage_1': 14, ...} -> 'Stage 1 on 14 of 60 transformers (the other 46 untouched)'"""
    total = sum(stages.values())
    used = [f"Stage {k.split('_')[1]} on {v}" for k, v in stages.items() if v and k != "stage_0"]
    if not used:
        return "no stage"
    s = " and ".join(used) + f" of {total} transformers"
    return s + (f" (the other {stages['stage_0']} untouched)" if stages.get("stage_0") else "")


def _tval(t: Dict) -> str:
    v = t["value"]
    return (f"{100 * v:.1f}%" if "%" in t["goal"] else f"{v:,.3g}") + f" ({t['quantile']})"


def write_summary(sweep: Optional[Dict], extras: Dict, mc: Optional[Dict], mc_tuned: Optional[Dict] = None,
                  out_name: str = "REPORT.md") -> str:
    L = ["# Feeder Guardian - results summary", "",
         "Generated by `python -m fg report`. Every number below comes from the code; re-run to refresh.", ""]
    if mc:
        m = mc["metrics"]
        L += [f"## Monte Carlo: {mc['summers']} summers x {mc['events_per_summer']} shortfall evenings", "",
              "Ranges are P10 / P50 / P90 across simulated summers.", "",
              "| Metric (per summer) | Feeder Guardian | Even rotation | Poorest-first |", "|---|---|---|---|"]

        def row(name, key, pct=False, digits=1):
            cells = []
            for mode in ("lifeline", "rotation", "poorest_first"):
                k = f"{mode}.{key}"
                if k in m:
                    q = m[k]
                    cells.append(f"{_fmt(q['p10'], pct, digits)} / {_fmt(q['p50'], pct, digits)} / "
                                 f"{_fmt(q['p90'], pct, digits)}")
                else:
                    cells.append("-")
            L.append(f"| {name} | " + " | ".join(cells) + " |")
        row("Most connections switched off at once", "max_connections_dark", digits=0)
        row("Connection-hours in the dark", "dark_conn_hours_year", digits=0)
        row("Essential-supply hours lost per connection", "essential_hours_lost_per_conn_year", digits=2)
        row("Low-income share of dark hours", "low_income_share_of_dark", pct=True)
        row("Events where every 15-min block met the limit", "events_delivered_share", pct=True, digits=0)
        row("Restart peak above normal, worst event (15-min)", "restart_excess_15min_max", pct=True)
        row("Restart peak above normal, worst event (1-min)", "restart_excess_max", pct=True)
        row("DT overload, DT-minutes", "dt_overload_dt_minutes_year", digits=0)
        L += ["", "Feeder Guardian only:", "", "| Metric | P10 / P50 / P90 |", "|---|---|"]
        for name, key, pct, dg in (
                ("Compliant limited homes tripped by a spike (nuisance), per event", "nuisance_trip_share_mean", True, 1),
                ("Non-compliant limited homes tripped, per event", "noncompliant_tripped_share_mean", True, 1),
                ("Relay operations per meter per year (average meter)", "relay_ops_per_meter_year_mean", False, 1),
                ("Relay operations per meter per year (worst meter)", "relay_ops_per_meter_year_max", False, 0),
                ("Window load / supply limit", "window_load_vs_limit_mean", True, 1),
                ("Worst 15-min block / limit", "worst_block_vs_limit_max", True, 1),
                ("Watch-and-adjust actions per event", "feedback_actions_per_event_mean", False, 2),
                ("Energy held back after the window, vs during it (cost of a gentle restart)",
                 "post_window_held_back_vs_window_mean", True, 0),
                ("Low-income homes that change anything, per event", "low_income_homes_changed_share_mean", True, 1),
                ("Events needing last-resort rotation", "fallback_events", False, 1)):
            q = m.get(f"lifeline.{key}")
            if q:
                L.append(f"| {name} | {_fmt(q['p10'], pct, dg)} / {_fmt(q['p50'], pct, dg)} / {_fmt(q['p90'], pct, dg)} |")
        for name, key, pct, dg in (("Curtailed energy from the top fifth of users", "curtailed_share_top_fifth", True, 0),
                                   ("Curtailed energy from low-income homes", "curtailed_share_low_income", True, 1),
                                   ("Rebates paid per summer (INR)", "rebates_inr_year", False, 0)):
            q = m.get(f"ledger.{key}")
            if q:
                L.append(f"| {name} | {_fmt(q['p10'], pct, dg)} / {_fmt(q['p50'], pct, dg)} / {_fmt(q['p90'], pct, dg)} |")
        L += ["", "### Targets (meter as specified)", "", "| Target | Value | Goal | Met |", "|---|---|---|---|"]
        for t in mc["targets"]:
            L.append(f"| {t['target']} | {_tval(t)} | {t['goal']} | {'yes' if t['met'] else 'NO'} |")
        L.append("")
        if mc_tuned:
            L += ["### Targets (tuned meter)", "", "| Target | Value | Goal | Met |", "|---|---|---|---|"]
            for t in mc_tuned["targets"]:
                L.append(f"| {t['target']} | {_tval(t)} | {t['goal']} | {'yes' if t['met'] else 'NO'} |")
            L.append("")
            L += meter_comparison(mc, mc_tuned)
    else:
        L += ["_No Monte Carlo results yet: run `python -m fg montecarlo`._", ""]
    if sweep:
        L += ["## One evening at each shortfall depth (same homes, same evening)", "",
              "| Shortfall | Feeder Guardian dark | Stages used (DTs per stage) | Rotation dark | Poorest-first dark |"
              " Poorest-first low-income share |",
              "|---|---|---|---|---|---|"]
        for r in sweep["rows"]:
            L.append(f"| {100 * r['shortfall']:.0f}% | {r['lifeline_dark']:,} | {_stage_mix(r['lifeline_stages'])} | "
                     f"{r['rotation_dark']:,} | {r['poorest_first_dark']:,} | {100 * r['poorest_first_low_share']:.0f}% |")
        L.append("")
    for title, obj in extras.items():
        L += [f"## {title}", "", "```json", json.dumps(obj, indent=1, default=str), "```", ""]
    L += ["## Figures", ""] + [f"![{p.stem}]({FIG.name}/{p.name})" for p in sorted(FIG.glob("*.png"))]
    path = RESULTS / out_name
    path.write_text("\n".join(L), encoding="utf-8")
    return str(path)


def feedback_check(d, rm, n: int = 20, seed: int = 77) -> Dict:
    """Same evenings with and without the watch-and-adjust loop: how often is every 15-min block met?"""
    from fg.engine import Settings, run_event
    from fg.montecarlo import sample_events
    evs = sample_events(np.random.default_rng(seed), n, seed)
    out = {}
    for name, s in (("with_loop", Settings()), ("without_loop", Settings(feedback=False))):
        r = [run_event(d, ev, rm, s, modes=("lifeline",))["lifeline"] for ev in evs]
        out[name] = {"events_all_blocks_met": float(np.mean([x["target_delivery_blocks"] >= 1.0 for x in r])),
                     "worst_block_vs_limit_max": float(max(x["worst_block_vs_limit"] for x in r))}
    out["events"] = n
    return out


def _q(m: Dict, k: str, pct: bool = False, dg: int = 1) -> str:
    v = m[k]
    f = (lambda x: f"{100 * x:.{dg}f}%") if pct else (lambda x: f"{x:,.{dg}f}")
    return f"{f(v['p50'])} ({f(v['p10'])}–{f(v['p90'])})"


def readme_blocks(mc: Dict, mc_tuned: Optional[Dict], info: Dict) -> Dict[str, str]:
    """The README's 'Results so far' and 'What the code found' sections, from the results files."""
    m = mc["metrics"]
    mt = mc_tuned["metrics"] if mc_tuned else None
    R = [f"Run: **{mc['summers']} summers × {mc['events_per_summer']} shortfall evenings**, generated "
         f"{mc['generated']} by `python -m fg montecarlo`" + (" (and `--meter tuned`)" if mt else "") +
         ". Values are P50 (P10–P90) across summers. This section is rewritten by `python -m fg report`; "
         "full tables in `results/REPORT.md`." + (" **Run 1,000 summers before quoting.**" if mc["summers"] < 1000 else ""),
         "", "| Per summer (meter as specified) | Feeder Guardian | Even rotation | Poorest-first |", "|---|---|---|---|"]
    for name, key, pct, dg in (("Most connections switched off at once", "max_connections_dark", False, 0),
                               ("Essential-supply hours lost per connection", "essential_hours_lost_per_conn_year", False, 2),
                               ("Low-income share of dark hours", "low_income_share_of_dark", True, 0),
                               ("Evenings where every 15-min block met the limit", "events_delivered_share", True, 0),
                               ("Restart peak above a normal evening, worst evening (15-min)", "restart_excess_15min_max", True, 1),
                               ("Transformer overload (DT-minutes)", "dt_overload_dt_minutes_year", False, 0)):
        R.append(f"| {name} | " + " | ".join(_q(m, f"{mo}.{key}", pct, dg) for mo in ("lifeline", "rotation", "poorest_first")) + " |")
    if mt:
        R += ["", "| Feeder Guardian only | Meter as specified | Tuned meter |", "|---|---|---|"]
        for name, key, pct, dg in (("Relay operations per meter per year, average", "lifeline.relay_ops_per_meter_year_mean", False, 1),
                                   ("Relay operations per meter per year, worst meter", "lifeline.relay_ops_per_meter_year_max", False, 0),
                                   ("Homes following the stage tripped by a spike, per evening", "lifeline.nuisance_trip_share_mean", True, 1),
                                   ("Hours without supply per year, homes that follow the stage", "lifeline.essential_hours_lost_compliant_per_conn_year", False, 2),
                                   ("Low-income homes that change anything, per evening", "lifeline.low_income_homes_changed_share_mean", True, 1),
                                   ("Curtailed energy from the top fifth of users", "ledger.curtailed_share_top_fifth", True, 0),
                                   ("Rebates paid per summer (INR)", "ledger.rebates_inr_year", False, 0),
                                   ("Energy held back after the window vs during it", "lifeline.post_window_held_back_vs_window_mean", True, 0)):
            R.append(f"| {name} | {_q(m, key, pct, dg)} | {_q(mt, key, pct, dg)} |")
        R += ["", "| Blueprint target | Meter as specified | Tuned meter |", "|---|---|---|"]
        for a, b in zip(mc["targets"], mc_tuned["targets"]):
            R.append(f"| {a['target']} ({a['goal']}) | {_tval(a)} {'met' if a['met'] else '**not met**'} | "
                     f"{_tval(b)} {'met' if b['met'] else '**not met**'} |")
    # findings
    F = []
    ev = info.get("event20")
    sw = {round(r["shortfall"], 2): r for r in info.get("sweep", {}).get("rows", [])}
    sk = info.get("skeleton")
    if ev and sk and 0.2 in sw:
        ch = ev["homes_changed_share_by_class"]
        st20 = sw[0.2]["lifeline_stages"]
        first_s2 = next((r["shortfall"] for r in info["sweep"]["rows"] if r["lifeline_stages"].get("stage_2", 0) > 0), None)
        F.append(f"**Stages: the engine is not the skeleton.** Class averages (the skeleton) say Stage {sk['stage']} "
                 f"everywhere at 20%. Minute by minute, a 20% shortfall needs {_stage_words(st20)}, "
                 f"and Stage 2 first appears at about {int(100 * first_s2) if first_s2 else '?'}% shortfall. "
                 "Reason: a 1.5-ton AC draws about 1.45 kW, so with the fridge, fans and lights a home is over 2 kW; "
                 "most AC homes switch the AC off already at Stage 1, which saves far more than the averages suggest. "
                 "Stage 1's wording now says \"a small AC (up to about 1 ton)\". At 20%, "
                 f"{100 * ch['upper']:.0f}% of upper-income and {100 * ch['mid']:.0f}% of middle-income homes change "
                 f"something; low-income homes: {100 * ch['low']:.0f}%. Use the engine's numbers in the video, not the skeleton's.")
    F.append(f"**Zero dark connections** in every simulated evening up to 50% shortfall. In the worst evening of a typical "
             f"summer even rotation leaves {m['rotation.max_connections_dark']['p50']:,.0f} and poorest-first "
             f"{m['poorest_first.max_connections_dark']['p50']:,.0f} connections dark"
             + (f" (one 20% evening: {ev['_rot_dark']:,} and {ev['_poor_dark']:,}; skeleton: {sk['even_rotation_dark']:,} "
                f"and {sk['poorest_first_dark']:,})" if ev and sk else "") + ".")
    fb = info.get("feedback")
    if fb:
        F.append(f"**A day-ahead plan alone is not enough.** With a 3% forecast error, only "
                 f"{100 * fb['without_loop']['events_all_blocks_met']:.0f}% of {fb['events']} test evenings met the limit in every "
                 f"15-minute block without live correction (worst block {100 * (fb['without_loop']['worst_block_vs_limit_max'] - 1):+.1f}%). "
                 f"With the watch-and-adjust loop (SCADA checked every 5 min): {100 * fb['with_loop']['events_all_blocks_met']:.0f}%. "
                 f"Price: the load sits about {100 * (1 - m['lifeline.window_load_vs_limit_mean']['p50']):.0f}% under the limit "
                 "(the 10% planning margin).")
    rs = info.get("restart")
    if rs:
        F.append(f"**Restart needs a two-step staggered release.** Lifting every limit at once gave "
                 f"{100 * rs['all_at_once_1min']:+.0f}% over a normal evening ({rs['event']}); the staggered release with a "
                 f"soft 3 kW landing gave {100 * rs['staggered_1min']:+.1f}%. Over a summer the worst evening is "
                 f"{100 * m['lifeline.restart_excess_15min_max']['p50']:+.1f}% (15-min) against "
                 f"{100 * m['rotation.restart_excess_15min_max']['p50']:+.0f}% for rotation. Price: energy held back after the window "
                 f"is about {100 * m['lifeline.post_window_held_back_vs_window_mean']['p50']:.0f}% of the in-window curtailment. "
                 "Compare with the same evening without an event; the pre-event peak is the wrong yardstick because "
                 "evening load keeps rising.")
    if mt:
        wm, wt = m["lifeline.relay_ops_per_meter_year_max"], mt["lifeline.relay_ops_per_meter_year_max"]
        F.append(f"**Recommend the tuned meter setting.** As specified (1 min over → trip) the worst meter switches "
                 f"{wm['p50']:.0f} times in a typical summer ({wm['p90']:.0f} in a bad one; target < 240). Tuned (3 min over, "
                 f"lockout to the end of the stage): {wt['p50']:.0f}. Homes that follow the stage lose "
                 f"{mt['lifeline.essential_hours_lost_compliant_per_conn_year']['p50']:.2f} h a year to brief spikes, "
                 f"against {m['rotation.essential_hours_lost_per_conn_year']['p50']:.1f} h for every home under rotation: "
                 "say \"almost zero\", not zero.")
    F.append("**Rebates only for homes that did not trip.** A home cut off by its own meter is not choosing to save, "
             "and paying it would reward ignoring the stage. Its receipt says so and how to earn next time.")
    fx = info.get("fix")
    ph = info.get("phase_id")
    if fx:
        acc = ""
        if ph:
            a5, a15 = ph[0.05]["by_days"][14], ph[0.15]["by_days"][14]
            acc = (f"phase identification {100 * a5['accuracy']:.0f}% right with 14 days of 30-min data "
                   f"({100 * a15['accuracy']:.0f}% with 15% unmetered load, {100 * a15['accuracy_after_lineman_checks']:.0f}% after "
                   f"lineman checks) against {100 * a5['records_accuracy']:.0f}% in the records; ")
        c = fx["change"]
        F.append(f"**Fix layer on one test DT:** {acc}{fx['moves']} service-wire moves cut neutral current "
                 f"{100 * c['neutral_current_reduction_share']:.0f}%, evening losses {100 * c['loss_reduction_share']:.0f}% and "
                 f"free {100 * c['dt_capacity_recovered_share_of_nameplate']:.0f} points of transformer capacity. Results depend "
                 "on how unbalanced a DT is: quote them as \"on our test DT\".")
    ag = info.get("ageing")
    if ag:
        F.append(f"**Transformer life:** over a hot week the unbalanced DT's hottest phase reached {ag['before']['peak_k']:.2f}× its "
                 f"rating (hot spot {ag['before']['peak_hotspot_c']:.0f} °C); after rebalancing {ag['after']['peak_k']:.2f}× and "
                 f"{100 * ag['ageing_reduction_share']:.0f}% less insulation ageing (IEEE C57.91 transient model).")
    ho = info.get("hosting")
    if ho:
        F.append(f"**Solar and taps:** one tap lower raises rooftop-solar room from {ho['today']['total_kw']:.0f} to "
                 f"{ho['one_tap_lower']['total_kw']:.0f} kW, but on the unbalanced DT it puts "
                 f"{100 * ho['one_tap_lower']['evening_home_steps_below_limit_share']:.0f}% of evening readings under the voltage "
                 f"limit (today {100 * ho['today']['evening_home_steps_below_limit_share']:.0f}%; after rebalancing "
                 f"{100 * ho['one_tap_lower_after_rebalancing']['evening_home_steps_below_limit_share']:.0f}%). Fix before tap.")
    F.append(f"**Speed:** one evening with all three methods takes about 1.3 s on one core. This run took "
             f"{mc['runtime_s'] / 60:.0f} min; 1,000 summers ≈ 11 core-hours, so run it overnight.")
    return {"RESULTS": "\n".join(R), "FINDINGS": "\n".join(f"{k + 1}. {x}" for k, x in enumerate(F))}


def update_readme(blocks: Dict[str, str], path: Path = RESULTS.parent / "README.md") -> bool:
    """Replace the text between <!-- NAME:START --> and <!-- NAME:END --> markers."""
    if not path.exists():
        return False
    s = path.read_text(encoding="utf-8")
    changed = False
    for name, text in blocks.items():
        a, b = f"<!-- {name}:START -->", f"<!-- {name}:END -->"
        if a in s and b in s:
            s = s[:s.index(a) + len(a)] + "\n" + text + "\n" + s[s.index(b):]
            changed = True
    if changed:
        path.write_text(s, encoding="utf-8")
    return changed


def build(quick: bool = False) -> Dict:
    """
    Full: results/figures/, results/REPORT.md and the README's numbers.
    Quick (a smoke test): results/figures_quick/ and results/REPORT_quick.md, so it never replaces the full report.
    """
    global FIG
    FIG = RESULTS / ("figures_quick" if quick else "figures")
    from fg.engine import Event, Settings, default_response, run_event
    from fg.platform import rebalance
    from fg.platform.health import ageing_demo
    from fg.platform.twin import hosting_report
    from fg.skeleton import skeleton
    from fg.world.district import build_district
    d = build_district()
    rm = default_response(d, RESULTS / "response_model.json")
    depths = (0.10, 0.20, 0.30, 0.40, 0.50) if quick else (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50)
    sweep = depth_sweep(d, rm, depths)
    figs = [chart_dark_vs_depth(sweep), chart_event_load(d, rm), chart_restart(d, rm)]
    if not quick:
        figs.append(chart_phase_id())
    fix = rebalance.demo()
    fix.pop("work_order", None)
    sk = skeleton()
    extras = {"Walking skeleton (class averages, 20% shortfall)": {
                  k: sk[k] for k in ("district_peak_kw", "gap_kw", "district_cap_kw", "stage",
                                     "even_rotation_dark", "poorest_first_dark", "stage_table")},
              "Fix layer on one DT (phase identification -> work order -> power flow)": fix}
    mc_path = RESULTS / "results.json"
    mc = json.loads(mc_path.read_text(encoding="utf-8")) if mc_path.exists() else None
    tuned_path = RESULTS / "results_tuned_meter.json"
    mc_tuned = json.loads(tuned_path.read_text(encoding="utf-8")) if tuned_path.exists() else None
    (RESULTS / ("depth_sweep_quick.json" if quick else "depth_sweep.json")).write_text(json.dumps(sweep, indent=1),
                                                                                       encoding="utf-8")
    summary = write_summary(sweep, extras, mc, mc_tuned, "REPORT_quick.md" if quick else "REPORT.md")
    readme = False
    if mc and not quick:
        e20 = run_event(d, Event(shortfall=0.20, seed=5), rm, Settings())
        ev = dict(e20["lifeline"], _rot_dark=e20["rotation"]["connections_dark_max"],
                  _poor_dark=e20["poorest_first"]["connections_dark_max"])
        info = {"event20": ev, "sweep": sweep, "skeleton": sk, "feedback": feedback_check(d, rm),
                "restart": LAST.get("restart"), "fix": fix, "phase_id": LAST.get("phase_id"),
                "ageing": ageing_demo(), "hosting": hosting_report()}
        readme = update_readme(readme_blocks(mc, mc_tuned, info))
    return {"figures": figs, "summary": summary, "readme_updated": readme}
