"""
Screen data for the demo: everything the web app will draw, with no UI code.

The interface will be designed on top of these functions. Each one returns
plain Python / numpy data, so any front end (Streamlit, Plotly, a React page
reading the JSON export) can use it, and every number on screen still comes
from the simulation.

Screens (blueprint, "The demo"):
  1. split_screen()  two maps of the same three feeders: "Today" and "Feeder Guardian".
                     Every home is a dot: lit, trimmed, tripped (own meter) or dark (utility).
     timeline()      the same evening minute by minute: counters and district load vs the limit.
  2. cockpit()       the control room: tonight's plan, DT table, signed commands, live loop.
  3. household()     one home's evening: what it tried to draw, its limit, its meter, its messages
                     and its receipt. pick_homes() finds good examples (e.g. a bungalow that
                     ignores the stage).
  4. phase_map()     one DT area before and after rebalancing, with the lineman's work order.
  5. results         read results/results.json and results/figures (made by `python -m fg report`).

Typical use from the app:
    from fg import demo
    ev = demo.run_demo_event(0.20)                 # ~2 s first time, cached after
    left_right = demo.split_screen(ev)            # mid-window snapshot
    tl = demo.timeline(ev)
    homes = demo.pick_homes(ev)
    story = demo.household(ev, homes["bungalow_ignores_stage"])

`python -m fg demo-data` writes all of it as JSON to results/demo/ plus a preview image.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from fg import config as C

RESULTS = Path(__file__).resolve().parent.parent / "results"

# the four states a home can show on the map
STATUS = {0: "lit", 1: "trimmed", 2: "tripped", 3: "dark"}
STATUS_MEANING = {
    "lit": "normal supply, nothing switched off",
    "trimmed": "under a Lifeline limit and keeping something switched off",
    "tripped": "its own meter is open for a few minutes (it went over its limit)",
    "dark": "switched off by the utility (rotation or load-shedding)",
}
BASELINE_NAMES = {"rotation": "Today: even rotation", "poorest_first": "Today: poorest-first"}


# ---------------------------------------------------------------------------
# One demo evening, cached
# ---------------------------------------------------------------------------
@dataclass
class DemoEvent:
    shortfall: float
    baseline: str
    start_clock: str            # clock time the shortfall starts, e.g. "19:00"
    district: object
    result: Dict                # run_event output for lifeline and the baseline (with _trace)
    settings: object
    event: object

    @property
    def life(self) -> Dict:
        return self.result["lifeline"]["_trace"]

    @property
    def base(self) -> Dict:
        return self.result[self.baseline]["_trace"]

    def clock(self, minute: int) -> str:
        """Simulation minute -> clock time (minute `pre` is the start of the shortfall)."""
        h, m = (int(x) for x in self.start_clock.split(":"))
        t = h * 60 + m + (minute - self.life["pre"])
        return f"{(t // 60) % 24:02d}:{t % 60:02d}"


@lru_cache(maxsize=4)
def _district():
    from fg.world.district import build_district
    return build_district()


@lru_cache(maxsize=4)
def _response(meter: str):
    from fg.engine import Settings, default_response
    s = Settings(meter=C.TUNED_METER if meter == "tuned" else C.SPEC_METER)
    return default_response(_district(), RESULTS / "response_model.json", s), s


@lru_cache(maxsize=8)
def run_demo_event(shortfall: float = 0.20, baseline: str = "rotation", seed: int = 5, window_min: int = 120,
                   temp_c: float = 38.0, meter: str = "tuned", start_clock: str = "19:00") -> DemoEvent:
    """
    Simulate one evening for the screens (Feeder Guardian and one baseline).
    meter="tuned" is the setting Feeder Guardian proposes; "spec" is the meter as specified.
    Round the slider value (e.g. to 0.05) before calling, so the cache is used.
    """
    from fg.engine import Event, run_event
    d = _district()
    rm, s = _response(meter)
    ev = Event(shortfall=float(shortfall), seed=seed, window_min=window_min, temp_c=temp_c)
    res = run_event(d, ev, rm, s, modes=("lifeline", baseline), trace=True)
    return DemoEvent(shortfall, baseline, start_clock, d, res, s, ev)


# ---------------------------------------------------------------------------
# Map layout: where each home's dot goes
# ---------------------------------------------------------------------------
@lru_cache(maxsize=2)
def layout(cols_per_feeder: int = 4, seed: int = 0) -> Dict[str, np.ndarray]:
    """
    A schematic map, not geography. Three feeder panels side by side; in each, its 20 DTs
    on a 4 x 5 grid; each DT's homes in a small disc around it (richer classes nearer the road).
    x in [0, 3) (feeder f occupies [f, f+1)), y in [0, 1.25).
    """
    d = _district()
    rng = np.random.default_rng(seed)
    x = np.zeros(d.n)
    y = np.zeros(d.n)
    dt_x = np.zeros(d.n_dt)
    dt_y = np.zeros(d.n_dt)
    for f in range(len(d.feeder_specs)):
        dts = np.flatnonzero(d.dt_feeder == f)
        rows = int(np.ceil(len(dts) / cols_per_feeder))
        for k, j in enumerate(dts):
            cx = f + (k % cols_per_feeder + 0.5) / cols_per_feeder
            cy = (k // cols_per_feeder + 0.5) / rows * 1.25
            dt_x[j], dt_y[j] = cx, cy
            homes = np.flatnonzero(d.dt == j)
            n = homes.size
            r = 0.105 * np.sqrt((np.arange(n) + 0.5) / n)            # even disc (sunflower)
            ang = np.arange(n) * 2.39996 + rng.uniform(0, 2 * np.pi)
            x[homes] = cx + r * np.cos(ang)
            y[homes] = cy + r * np.sin(ang)
    return {"x": x, "y": y, "dt_x": dt_x, "dt_y": dt_y, "feeder": d.feeder, "dt": d.dt,
            "cls": d.cls_names, "critical": d.critical}


# ---------------------------------------------------------------------------
# 1. Split screen
# ---------------------------------------------------------------------------
def _status(trace: Dict, minute: int) -> np.ndarray:
    """0 lit, 1 trimmed, 2 tripped, 3 dark for every home at one minute."""
    st = trace["state"][minute]
    out = np.zeros(st.shape[0], dtype=np.int8)
    trimmed = (st == 1) & (trace["demand"][minute] < trace["unconstrained"][minute] - 0.01)
    out[trimmed] = 1
    out[(st == 2) | (st == 3)] = 2
    out[st == 4] = 3
    return out


def _counters(status: np.ndarray, cls: np.ndarray) -> Dict:
    out = {name: int((status == k).sum()) for k, name in STATUS.items()}
    out["dark_low_income"] = int(((status == 3) & (cls == "low")).sum())
    out["trimmed_low_income"] = int(((status == 1) & (cls == "low")).sum())
    return out


def split_screen(ev: DemoEvent, minute: Optional[int] = None) -> Dict:
    """
    The main demo screen at one minute (default: the middle of the shortfall).
    Returns the layout once and, for each side, a status per home plus counters.
    """
    tr = ev.life
    pre, W = tr["pre"], tr["window"]
    minute = pre + W // 2 if minute is None else int(minute)
    lay = layout()
    left = _status(ev.base, minute)
    right = _status(tr, minute)
    d = ev.district
    stage_now = np.where(tr["state"][minute] >= 1, 1, 0)
    return {
        "shortfall": ev.shortfall, "minute": minute, "clock": ev.clock(minute),
        "in_window": bool(pre <= minute < pre + W),
        "status_names": STATUS, "status_meaning": STATUS_MEANING,
        "layout": lay,
        "left": {"title": BASELINE_NAMES[ev.baseline], "status": left, "counters": _counters(left, d.cls_names),
                 "dark_max_in_event": ev.result[ev.baseline]["connections_dark_max"]},
        "right": {"title": "Feeder Guardian", "status": right, "counters": _counters(right, d.cls_names),
                  "dark_max_in_event": ev.result["lifeline"]["connections_dark_max"],
                  "stage_by_dt": tr["dt_stage_final"], "stage_by_dt_planned": tr["dt_stage_planned"],
                  "homes_under_a_limit_now": int(stage_now.sum()),
                  "headline_stage": _headline_stage(tr["dt_stage_final"])},
    }


def _headline_stage(dt_stage: np.ndarray) -> int:
    """The stage most DTs are on (what the big stage indicator shows)."""
    staged = dt_stage[dt_stage > 0]
    return int(np.bincount(staged).argmax()) if staged.size else 0


def timeline(ev: DemoEvent) -> Dict:
    """Minute by minute: counters for both sides, district load vs limit and the no-event reference."""
    tr, base = ev.life, ev.base
    cls = ev.district.cls_names
    T = tr["state"].shape[0]
    rows = {"right": {k: [] for k in STATUS.values()}, "left": {k: [] for k in STATUS.values()}}
    for t in range(T):
        for side, trace in (("right", tr), ("left", base)):
            c = _counters(_status(trace, t), cls)
            for k in STATUS.values():
                rows[side][k].append(c[k])
    return {"minutes": list(range(T)), "clock": [ev.clock(t) for t in range(T)],
            "window": [tr["pre"], tr["pre"] + tr["window"]],
            "limit_kw": tr["limit_kw"],
            "load_kw": {"right": tr["load"].round(1).tolist(), "left": base["load"].round(1).tolist(),
                        "no_event": tr["no_event_load"].round(1).tolist()},
            "counters": rows,
            "summary": {"right": _event_summary(ev.result["lifeline"]),
                        "left": _event_summary(ev.result[ev.baseline])}}


def _event_summary(m: Dict) -> Dict:
    keys = ("connections_dark_max", "dark_conn_hours", "essential_hours_lost", "low_income_share_of_dark",
            "target_delivery_blocks", "worst_block_vs_limit", "restart_excess_15min", "dt_over_dt_minutes",
            "homes_changed_share_by_class", "nuisance_trip_share", "relay_ops_mean")
    return {k: m[k] for k in keys if k in m}


# ---------------------------------------------------------------------------
# 2. Cockpit
# ---------------------------------------------------------------------------
def cockpit(ev: DemoEvent, approve: bool = True, key: bytes = b"demo-key-not-for-pilots",
            epoch_start: int = 1_780_000_000) -> Dict:
    """
    The DISCOM control room for this evening: plan card, DT table, the signed stage
    commands the head-end accepts (or refuses), their DLMS form, and the live loop.
    """
    from fg.platform.dlms import stage_to_limiter
    from fg.platform.headend import StageCommand, VirtualHeadEnd, sign
    d, tr = ev.district, ev.life
    m = ev.result["lifeline"]
    plan = m["plan"]
    W = tr["window"]
    scale = tr["demand_scale"]
    dt_kw = np.bincount(d.dt, weights=d.d_hat * scale, minlength=d.n_dt)
    dt_n = np.bincount(d.dt, minlength=d.n_dt)
    dts = [{"dt": int(j), "feeder": d.feeder_specs[d.dt_feeder[j]].feeder_id,
            "feeder_name": d.feeder_specs[d.dt_feeder[j]].name, "kva": float(d.dt_kva[j]),
            "connections": int(dt_n[j]), "usual_evening_kw": round(float(dt_kw[j]), 1),
            "stage_planned": int(tr["dt_stage_planned"][j]), "stage_final": int(tr["dt_stage_final"][j]),
            "limit_kw": (None if tr["dt_stage_final"][j] == 0 else C.STAGES[tr["dt_stage_final"][j] - 1].limit_kw),
            "thermal_tightened": int(j) in plan["thermal_tightened_dts"]} for j in range(d.n_dt)]
    card = {"shortfall_share": ev.shortfall, "window": f"{ev.clock(tr['pre'])}-{ev.clock(tr['pre'] + W)}",
            "forecast_demand_kw": round(float(tr["forecast_kw"]), 0), "gap_kw": round(float(tr["gap_kw"]), 0),
            "supply_limit_kw": round(float(tr["limit_kw"]), 0),
            "merit_order": {"fix": "phases rebalanced before the evening",
                            "shift_kw": plan["shift_kw"], "store_kw": plan["store_kw"],
                            "share_target_kw_with_margin": plan["share_target_kw"],
                            "last_resort_rotation_kw": plan["fallback_kw"]},
            "dts_per_stage": plan["dts_per_stage"], "headline_stage": _headline_stage(tr["dt_stage_planned"]),
            "expected_reduction_kw": plan["expected_reduction_kw"],
            "homes_never_below_kw": C.ESSENTIAL_FLOOR_KW, "critical_connections_exempt": int(d.critical.sum())}
    commands, results, dlms = [], [], []
    if approve:
        he = VirtualHeadEnd(key, d.dt, d.d_hat, clock=lambda: float(epoch_start))
        for s in sorted(set(int(x) for x in tr["dt_stage_planned"]) - {0}):
            ids = [int(j) for j in np.flatnonzero(tr["dt_stage_planned"] == s)]
            cmd = sign(StageCommand(f"{ev.start_clock}-stage{s}", ids, C.STAGES[s - 1].limit_kw,
                                    epoch_start + 3600, W, 100 + s, epoch_start), key)
            commands.append({"stage": s, "dts": len(ids), "threshold_kw": cmd.threshold_kw,
                             "duration_min": W, "signature": cmd.signature[:16] + "..."})
            results.append(he.push_stage_schedule(cmd))
            dlms.append(stage_to_limiter(cmd, ev.settings.meter))
    return {"plan_card": card, "dt_table": dts, "commands": commands, "headend_results": results,
            "dlms_preview": dlms[:1],
            "live": {"clock": [ev.clock(t) for t in range(len(tr["load"]))],
                     "load_kw": tr["load"].round(1).tolist(), "no_event_kw": tr["no_event_load"].round(1).tolist(),
                     "limit_kw": round(float(tr["limit_kw"]), 1),
                     "adjustments": [{**a, "clock": ev.clock(tr["pre"] + a["minute"])}
                                     for a in m.get("feedback_actions", [])]},
            "outcome": _event_summary(m)}


# ---------------------------------------------------------------------------
# 3. One household
# ---------------------------------------------------------------------------
def pick_homes(ev: DemoEvent) -> Dict[str, int]:
    """Good example homes for the household screen (index into the district)."""
    d, tr = ev.district, ev.life
    pre, W = tr["pre"], tr["window"]
    limited = (tr["limit"][pre:pre + W] < C.NORMAL_THRESHOLD_KW).any(axis=0)
    trips = tr["trips"]
    comp = tr["compliant_at_start"]
    cur = np.maximum(0, tr["unconstrained"][pre:pre + W] - tr["drawn"][pre:pre + W]).sum(axis=0) / 60.0
    out = {}

    def first(mask, key=None, typical=False):
        idx = np.flatnonzero(mask)
        if idx.size == 0:
            return None
        if key is not None:
            idx = idx[np.argsort(-key[idx], kind="stable")]
            if typical:                                   # the median case, not the worst one
                return int(idx[idx.size // 2])
        return int(idx[0])

    cls = d.cls_names
    out["bungalow_ignores_stage"] = first(limited & (cls == "upper") & ~comp & (trips > 0), trips, typical=True)
    out["bungalow_follows_stage"] = first(limited & (cls == "upper") & comp & (trips == 0), cur)
    from fg.world.loads import G_INDEX
    out["middle_income_with_ac"] = first(limited & (cls == "mid") & (d.rated[G_INDEX["ac1"]] > 0) & comp, cur)
    out["low_income_home"] = first((cls == "low") & ~d.critical & (d.feeder == 2))
    out["critical_connection"] = first(d.critical)
    return {k: v for k, v in out.items() if v is not None}


def household(ev: DemoEvent, home: int, lang: str = "en") -> Dict:
    """One home's evening, minute by minute, with the messages it receives and its receipt."""
    from fg.platform.ledger import Ledger
    from fg.platform.messages import meter_display, receipt, reminder, stage_notice
    d, tr = ev.district, ev.life
    i = int(home)
    pre, W = tr["pre"], tr["window"]
    T = tr["state"].shape[0]
    stage = int(tr["dt_stage_final"][d.dt[i]]) if not d.critical[i] else 0
    stage_planned = int(tr["dt_stage_planned"][d.dt[i]]) if not d.critical[i] else 0
    st = tr["state"][:, i]
    events = []
    for t in range(1, T):
        if st[t] in (2, 3) and st[t - 1] not in (2, 3):
            events.append({"minute": t, "clock": ev.clock(t), "what": "meter tripped: over the limit"})
        if st[t] == 3 and st[t - 1] == 2:
            events.append({"minute": t, "clock": ev.clock(t), "what": "locked out after the 4th trip"})
        if st[t] not in (2, 3) and st[t - 1] in (2, 3):
            events.append({"minute": t, "clock": ev.clock(t), "what": "meter reconnected"})
    display = []
    for t in range(T):
        if st[t] in (2, 3):
            left = 0
            while t + left < T and st[t + left] in (2, 3):
                left += 1
            display.append(meter_display(stage or None, over=True, minutes_left=left))
        elif st[t] == 1:
            display.append(meter_display(stage or None))
        else:
            display.append(meter_display(None))
    unc_all = tr["unconstrained"][pre:pre + W].sum(axis=0) / 60.0
    drawn_all = tr["drawn"][pre:pre + W].sum(axis=0) / 60.0
    limited_all = (tr["limit"][pre:pre + W] < C.NORMAL_THRESHOLD_KW).any(axis=0)
    gave_up = float(max(0.0, unc_all[i] - drawn_all[i]))
    led = Ledger(d.d_hat, d.dt, d.cls_names, d.critical)            # same rule as the summer ledger
    led.record_event(unc_all, drawn_all, limited_all, W / 60.0, tr["trips"], tr["off_min"])
    inr = float(led.last_paid_inr[i])
    start, end = ev.clock(pre), ev.clock(pre + W)
    msgs = {}
    if stage_planned:
        msgs["day_before"] = stage_notice(stage_planned, start, end, lang)
        msgs["one_hour_before"] = reminder(stage_planned, start, end, lang)
    msgs["receipt"] = receipt(gave_up, inr, lang, trips=int(tr["trips"][i]))
    return {
        "home": i, "class": str(d.cls_names[i]), "feeder": d.feeder_specs[d.feeder[i]].name, "dt": int(d.dt[i]),
        "critical": bool(d.critical[i]), "usual_evening_kw": round(float(d.d_hat[i]), 2),
        "follows_stage_at_start": bool(tr["compliant_at_start"][i]),
        "follows_stage_at_end": bool(tr["compliant_at_end"][i]),
        "stage": stage, "limit_kw": None if not stage else C.STAGES[stage - 1].limit_kw,
        "series": {"clock": [ev.clock(t) for t in range(T)],
                   "would_draw_kw": tr["unconstrained"][:, i].round(3).tolist(),
                   "tries_to_draw_kw": tr["demand"][:, i].round(3).tolist(),
                   "draws_kw": tr["drawn"][:, i].round(3).tolist(),
                   "limit_kw": np.where(tr["limit"][:, i] >= C.NORMAL_THRESHOLD_KW, None,
                                        tr["limit"][:, i].round(2)).tolist(),
                   "state": [int(x) for x in st], "meter_display": display},
        "state_names": {0: "normal", 1: "under the limit", 2: "tripped", 3: "locked out", 4: "utility off"},
        "events": events, "trips": int(tr["trips"][i]), "minutes_without_supply": int(tr["off_min"][i]),
        "gave_up_kwh": round(gave_up, 2), "rebate_inr": round(inr, 2), "messages": msgs,
    }


# ---------------------------------------------------------------------------
# 4. Phase map (Fix layer)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=2)
def _fix(seed: int = 11):
    from fg.platform.rebalance import fix_layer
    return fix_layer(seed=seed)


def phase_map(seed: int = 11) -> Dict:
    """
    One DT area: poles on four branches around the DT, each home beside its pole, coloured by phase.
    Before = the true phases today; after = after the lineman's moves. Plus the work order and numbers.
    """
    fx = _fix(seed)
    a = fx["arrays"]
    area = a["area"]
    P = area.n_poles
    k = np.zeros(P, dtype=int)
    for p in range(P):
        q, depth = p, 0
        while area.pole_parent[q] >= 0:
            q = area.pole_parent[q]
            depth += 1
        k[p] = depth
    ang = area.pole_branch * (np.pi / 2) + np.pi / 4
    px = (k + 1) * np.cos(ang)
    py = (k + 1) * np.sin(ang)
    rng = np.random.default_rng(seed)
    hp = area.home_pole
    jitter = rng.uniform(-0.35, 0.35, (area.n_homes, 2))
    hx = px[hp] + jitter[:, 0]
    hy = py[hp] + jitter[:, 1]
    ev_kw = a["evening_kw"]
    phase_kw = {name: [round(float(ev_kw[a[key] == p].sum()), 1) for p in range(3)]
                for name, key in (("before", "phase_true"), ("after", "phase_after"))}
    s = dict(fx["summary"])
    return {"dt": {"x": 0.0, "y": 0.0, "kva": area.params.dt_kva},
            "poles": {"x": px.round(3).tolist(), "y": py.round(3).tolist(), "branch": area.pole_branch.tolist(),
                      "parent": area.pole_parent.tolist()},
            "homes": {"x": hx.round(3).tolist(), "y": hy.round(3).tolist(), "pole": hp.tolist(),
                      "class": area.cls_names.tolist(),
                      "phase_records": a["phase_recorded"].tolist(), "phase_true": a["phase_true"].tolist(),
                      "phase_identified": a["phase_identified"].tolist(), "phase_after": a["phase_after"].tolist(),
                      "sent_to_lineman": a["needs_check"].tolist(), "evening_kw": ev_kw.round(3).tolist()},
            "phase_names": ["R", "Y", "B"], "evening_kw_per_phase": phase_kw,
            "work_order": s.pop("work_order"), "numbers": s}


@lru_cache(maxsize=1)
def fix_extras() -> Dict:
    """
    The Fix layer screen's last two findings, on the same kind of test DT:
    transformer ageing before/after rebalancing (IEEE C57.91) and rooftop-solar hosting
    today / one tap lower / one tap lower after rebalancing ("fix before tap").
    Same functions `python -m fg report` uses for the README findings.
    """
    from fg.platform.health import ageing_demo
    from fg.platform.twin import hosting_report
    return {"ageing": ageing_demo(), "hosting": hosting_report()}


# ---------------------------------------------------------------------------
# Export: JSON for the UI team + a preview image
# ---------------------------------------------------------------------------
def _json(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return str(o)


def preview(ev: DemoEvent, path: Path, minute: Optional[int] = None) -> str:
    """A plain two-panel picture of the split screen, as a reference for the interface design."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    sp = split_screen(ev, minute)
    lay = sp["layout"]
    colours = {0: "#f5b83d", 1: "#b9a27a", 2: "#d6453d", 3: "#2b2b2b"}
    fig, axes = plt.subplots(1, 2, figsize=(14, 4.4), facecolor="#fcfcfb")
    for ax, side in zip(axes, ("left", "right")):
        stt = sp[side]["status"]
        for code in (0, 1, 2, 3):
            sel = stt == code
            ax.scatter(lay["x"][sel], lay["y"][sel], s=1.6, c=colours[code], linewidths=0,
                       label=f"{STATUS[code]} ({int(sel.sum()):,})")
        for f, spec in enumerate(ev.district.feeder_specs):
            ax.text(f + 0.5, 1.29, f"Feeder {spec.feeder_id}: {spec.name}", ha="center", fontsize=9, color="#52514e")
        c = sp[side]["counters"]
        title = sp[side]["title"]
        if side == "right" and sp["right"]["headline_stage"]:
            title += f" - Lifeline Stage {sp['right']['headline_stage']}"
        ax.set_title(f"{title}    dark: {c['dark']:,}   trimmed: {c['trimmed']:,}   tripped: {c['tripped']:,}",
                     fontsize=10, loc="left")
        ax.set_xlim(-0.02, 3.02)
        ax.set_ylim(-0.05, 1.36)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.16), ncol=4, fontsize=8, frameon=False,
                  markerscale=6)
    fig.suptitle(f"{int(round(ev.shortfall * 100))}% shortfall at {sp['clock']} (preview of screen 1, not the final design)",
                 fontsize=11, x=0.01, ha="left")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return str(path)


def export(out_dir: Path = RESULTS / "demo", shortfalls=(0.20, 0.50), baseline: str = "rotation",
           meter: str = "tuned") -> Dict[str, str]:
    """Write every screen's data as JSON (and preview images) for the interface team."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}

    def dump(name, obj):
        p = out_dir / name
        p.write_text(json.dumps(obj, default=_json), encoding="utf-8")
        files[name] = str(p)

    lay = layout()
    dump("layout.json", {k: (np.round(v, 4) if np.asarray(v).dtype.kind == "f" else v) for k, v in lay.items()})
    for s in shortfalls:
        ev = run_demo_event(s, baseline, meter=meter)
        tag = f"{int(round(s * 100))}"
        sp = split_screen(ev)
        sp.pop("layout")
        dump(f"split_screen_{tag}.json", sp)
        dump(f"timeline_{tag}.json", timeline(ev))
        dump(f"cockpit_{tag}.json", cockpit(ev))
        files[f"split_preview_{tag}.png"] = preview(ev, out_dir / f"split_preview_{tag}.png")
        if s == shortfalls[0]:
            homes = pick_homes(ev)
            dump("example_homes.json", homes)
            for k, i in homes.items():
                dump(f"household_{k}.json", household(ev, i))
                dump(f"household_{k}_hi.json", household(ev, i, "hi"))
    dump("phase_map.json", phase_map())
    return files


def summary_for_cli(shortfall: float = 0.20, baseline: str = "rotation", meter: str = "tuned") -> Dict:
    """A short text-friendly summary of what each screen will show."""
    ev = run_demo_event(shortfall, baseline, meter=meter)
    sp = split_screen(ev)
    ck = cockpit(ev)
    homes = pick_homes(ev)
    hh = household(ev, homes["bungalow_ignores_stage"]) if "bungalow_ignores_stage" in homes else None
    pm = phase_map()
    return {
        "screen_1_split": {"at": sp["clock"], "left": {"title": sp["left"]["title"], **sp["left"]["counters"],
                                                        "most_dark_at_once": sp["left"]["dark_max_in_event"]},
                           "right": {"title": sp["right"]["title"], "stage": sp["right"]["headline_stage"],
                                     **sp["right"]["counters"],
                                     "most_dark_at_once": sp["right"]["dark_max_in_event"]}},
        "screen_2_cockpit": {"plan": ck["plan_card"], "commands": ck["commands"],
                             "headend": ck["headend_results"], "adjustments": ck["live"]["adjustments"]},
        "screen_3_household": None if hh is None else {
            k: hh[k] for k in ("home", "class", "feeder", "stage", "limit_kw", "follows_stage_at_start",
                               "trips", "minutes_without_supply", "events", "gave_up_kwh", "rebate_inr", "messages")},
        "screen_4_phase_map": {"work_order": pm["work_order"], "evening_kw_per_phase": pm["evening_kw_per_phase"],
                               "change": pm["numbers"]["change"]},
    }
