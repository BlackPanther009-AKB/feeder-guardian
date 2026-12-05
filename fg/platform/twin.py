"""
Twin by-products: three things the same meter data gives a DISCOM on every
day, not only on shortfall evenings.

1. Mapping errors - homes recorded under the wrong transformer.
   Energy balance across two neighbouring DTs at once: each home's current
   must show up in exactly one (DT, phase) pair. If it shows up under a
   different DT from the records, the record is wrong.

2. Loss location - where unmetered energy (hooks, faulty meters) sits.
   Per phase: DT meter energy minus metered homes minus expected technical
   losses = unexplained energy. Then, along that phase, the twin predicts
   every home's voltage from metered loads only; homes downstream of a hook
   read lower than predicted. The pole where that extra drop starts is the
   place to inspect.

3. Room for rooftop solar - how much more solar each phase can take before
   any home's voltage passes the upper limit at midday.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np
from scipy.optimize import nnls

from fg import config as C
from fg.world.loads import daily_profiles
from fg.world.network import LVArea, build_area, meter_voltage_reading, power_flow, upstream_series


# ---------------------------------------------------------------------------
# 1. Mapping errors
# ---------------------------------------------------------------------------
def detect_mapping_errors(days: int = 14, error_share: float = 0.04, seed: int = 21) -> Dict:
    """Two neighbouring DT areas on one 11 kV feeder; some homes recorded under the wrong DT."""
    rng = np.random.default_rng(seed)
    a1 = build_area(seed=seed)
    a2 = build_area(seed=seed + 1)
    T = days * 48
    up = upstream_series(T, a1.params, rng)
    p1 = daily_profiles(a1.cls_names, days, rng).T
    p2 = daily_profiles(a2.cls_names, days, rng).T
    r1 = power_flow(a1, p1, upstream_pu=up)
    r2 = power_flow(a2, p2, upstream_pu=up)
    v1 = meter_voltage_reading(r1.v_home_mag, a1.params, rng)
    v2 = meter_voltage_reading(r2.v_home_mag, a2.params, rng)
    i_dt = np.hstack([np.abs(r1.i_dt), np.abs(r2.i_dt)])            # (T, 6): DT1 RYB, DT2 RYB
    i_dt = i_dt * (1 + 0.01 * rng.standard_normal(i_dt.shape))
    p = np.hstack([p1, p2])
    v = np.hstack([v1, v2])
    true_dt = np.r_[np.zeros(a1.n_homes, int), np.ones(a2.n_homes, int)]
    recorded = true_dt.copy()
    wrong = rng.random(true_dt.shape[0]) < error_share
    recorded[wrong] = 1 - recorded[wrong]

    i_home = p * 1e3 / (np.maximum(v, 1.0) * C.POWER_FACTOR)
    A = np.diff(i_home, axis=0)
    B = np.diff(i_dt, axis=0)
    A2 = np.hstack([A, np.ones((A.shape[0], 1)), -np.ones((A.shape[0], 1))])
    H = A.shape[1]
    coef = np.zeros((H, 6))
    for k in range(6):
        x, _ = nnls(A2, B[:, k])
        coef[:, k] = x[:H]
    best = coef.argmax(axis=1)
    est_dt = best // 3
    flagged = est_dt != recorded
    return {"homes": int(H), "records_wrong": int(wrong.sum()), "flagged": int(flagged.sum()),
            "true_errors_found": int((flagged & wrong).sum()),
            "false_alarms": int((flagged & ~wrong).sum()),
            "phase_and_dt_accuracy": round(float(((est_dt == true_dt) &
                                                  (best % 3 == np.r_[a1.phase, a2.phase])).mean()), 4)}


# ---------------------------------------------------------------------------
# 2. Loss location
# ---------------------------------------------------------------------------
def locate_losses(days: int = 7, hook_kw: float = 3.0, hook_pole: Optional[int] = None,
                  hook_phase: int = 2, seed: int = 31) -> Dict:
    """Simulate an evening hook connection and find its phase and the pole to inspect."""
    rng = np.random.default_rng(seed)
    area = build_area(seed=seed)
    T = days * 48
    p = daily_profiles(area.cls_names, days, rng).T
    up = upstream_series(T, area.params, rng)
    if hook_pole is None:
        hook_pole = int(area.params.poles_per_branch * 1 + area.params.poles_per_branch // 2)
    evening = ((np.arange(T) % 48) >= 37) & ((np.arange(T) % 48) < 46)
    extra = np.zeros((T, area.n_poles, 3))
    extra[evening, hook_pole, hook_phase] = hook_kw
    real = power_flow(area, p, upstream_pu=up, extra_kw=extra)
    v_meas = meter_voltage_reading(real.v_home_mag, area.params, rng)
    e_dt = real.p_phase_kw.sum(axis=0) / 2.0                         # kWh per phase over the period
    # twin: metered loads only (phases known after phase identification)
    twin = power_flow(area, p, upstream_pu=up)
    e_homes = np.array([p[:, area.phase == k].sum() / 2.0 for k in range(3)])
    e_tech = twin.p_phase_kw.sum(axis=0) / 2.0 - e_homes             # technical losses the twin expects, per phase
    unexplained = e_dt - e_homes - e_tech
    sus_phase = int(np.argmax(unexplained))
    # voltage residual along the suspected phase, evenings only
    resid = (twin.v_home_mag - v_meas)[evening].mean(axis=0)         # + = reads lower than predicted
    on = area.phase == sus_phase
    pole_resid = np.full(area.n_poles, np.nan)
    for pl in range(area.n_poles):
        sel = on & (area.home_pole == pl)
        if sel.any():
            pole_resid[pl] = resid[sel].mean()
    # the hook is where the extra drop starts: biggest rise in residual from parent to child pole
    jump = np.full(area.n_poles, -np.inf)
    for pl in range(area.n_poles):
        par = area.pole_parent[pl]
        here = pole_resid[pl]
        if np.isnan(here):
            continue
        before = 0.0
        q = par
        while q >= 0 and np.isnan(pole_resid[q]):
            q = area.pole_parent[q]
        if q >= 0:
            before = pole_resid[q]
        jump[pl] = here - before
    sus_branch = int(area.pole_branch[int(np.nanargmax(np.where(np.isfinite(jump), jump, np.nan)))])
    branch_poles = np.flatnonzero(area.pole_branch == sus_branch)
    sus_pole = int(branch_poles[np.argmax(jump[branch_poles])])
    return {"hook": {"pole": hook_pole, "phase": "RYB"[hook_phase], "kw_evening": hook_kw,
                     "branch": int(area.pole_branch[hook_pole])},
            "unexplained_kwh_by_phase": {"RYB"[k]: round(float(unexplained[k]), 1) for k in range(3)},
            "suspected_phase": "RYB"[sus_phase], "suspected_branch": sus_branch,
            "suspected_pole": sus_pole,
            "found_phase": sus_phase == hook_phase,
            "found_branch": sus_branch == int(area.pole_branch[hook_pole]),
            "pole_error": int(abs(sus_pole - hook_pole)) if sus_branch == int(area.pole_branch[hook_pole]) else None}


# ---------------------------------------------------------------------------
# 3. Room for rooftop solar
# ---------------------------------------------------------------------------
def hosting_capacity(area: Optional[LVArea] = None, seed: int = 41, step_kw: float = 1.0,
                     max_kw: float = 400.0, tap_steps_down: int = 0, upstream_pu: float = 1.0) -> Dict:
    """
    For each phase: the most solar (kW) that can be added, spread over the homes on that phase,
    before any home on the area passes the upper voltage limit at a light-load midday.
    tap_steps_down: lower the DT's off-load tap by this many 2.5% steps (a lineman's job).
    """
    from dataclasses import replace
    area = area or build_area(seed=seed)
    if tap_steps_down:
        prm = replace(area.params, v_phase_noload=area.params.v_phase_noload * (1 - 0.025 * tap_steps_down))
        area = replace(area, params=prm)
    rng = np.random.default_rng(seed)
    p = daily_profiles(area.cls_names, 3, rng).T
    midday = ((np.arange(p.shape[0]) % 48) >= 24) & ((np.arange(p.shape[0]) % 48) < 28)
    light = p[midday].min(axis=0, keepdims=True)                     # (1, H) lightest midday load
    v_max = area.params.v_upper_pu * area.params.v_phase_nominal
    up = np.array([upstream_pu])
    out = {}
    for k in range(3):
        homes = area.phase == k
        n = int(homes.sum())
        lo, hi = 0.0, max_kw
        while hi - lo > step_kw:
            mid = 0.5 * (lo + hi)
            net = light.copy()
            net[0, homes] -= mid / max(n, 1)
            r = power_flow(area, net, upstream_pu=up)
            if r.v_home_mag.max() <= v_max:
                lo = mid
            else:
                hi = mid
        out["RYB"[k]] = {"homes": n, "hosting_kw": round(lo, 1)}
    out["total_kw"] = round(sum(v["hosting_kw"] for v in out.values() if isinstance(v, dict)), 1)
    out["dt_noload_phase_v"] = round(area.params.v_phase_noload, 1)
    # the same tap at the evening peak: a lower tap must not push evening voltages below the limit
    evening = ((np.arange(p.shape[0]) % 48) >= 38) & ((np.arange(p.shape[0]) % 48) < 42)
    r_ev = power_flow(area, p[evening], upstream_pu=np.full(int(evening.sum()), upstream_pu))
    v_min = area.params.v_lower_pu * area.params.v_phase_nominal
    out["evening_min_voltage_v"] = round(float(r_ev.v_home_mag.min()), 1)
    out["evening_home_steps_below_limit_share"] = round(float((r_ev.v_home_mag < v_min).mean()), 4)
    out["note"] = "Per phase, solar spread evenly over that phase's homes; limit = upper voltage limit."
    return out


def hosting_report(seed: int = 41) -> Dict:
    """
    Hosting capacity at today's tap and one tap step lower, each with the evening-peak voltage check.
    A lower tap helps midday solar but lowers evening voltages: on an unbalanced DT, rebalance first.
    """
    from dataclasses import replace
    from fg.platform.rebalance import plan_rebalance
    area = build_area(seed=seed)
    out = {"today": hosting_capacity(area, seed=seed),
           "one_tap_lower": hosting_capacity(area, seed=seed, tap_steps_down=1)}
    p = daily_profiles(area.cls_names, 3, np.random.default_rng(seed)).T
    ev = ((np.arange(p.shape[0]) % 48) >= 36) & ((np.arange(p.shape[0]) % 48) < 46)
    plan = plan_rebalance(area.phase, p[ev], area.swappable, home_pole=area.home_pole)
    balanced = replace(area, phase=plan.new_phase)
    out["one_tap_lower_after_rebalancing"] = hosting_capacity(balanced, seed=seed, tap_steps_down=1)
    return out
