"""
Rebalancing work orders: the fewest service-wire moves that balance a DT.

Decision: x[i, p] = 1 if home i ends up on phase p.
Minimise   number of homes moved  (+ a large penalty on any remaining imbalance)
subject to every home on exactly one phase,
           homes that cannot be moved (single-phase spurs) stay put,
           at every evening time step, each phase carries at most
           (1 + eps) x the average phase load.

Solved as a mixed-integer programme with SciPy's HiGHS solver (scipy.optimize.milp).
Every plan is then checked on the unbalanced power flow before it is issued:
hottest-phase ratio, neutral current, losses and voltages before and after.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix

from fg import config as C
from fg.world.network import LVArea, imbalance_ratio, power_flow

PHASE_NAMES = ("R", "Y", "B")


@dataclass
class RebalancePlan:
    new_phase: np.ndarray
    moves: List[Dict]
    slack_kw: float
    status: str


def plan_rebalance(phase: np.ndarray, loads_kw: np.ndarray, swappable: np.ndarray, eps: float = 0.10,
                   home_pole: Optional[np.ndarray] = None, time_limit_s: float = 60.0) -> RebalancePlan:
    """
    phase:    (H,) current (identified) phase
    loads_kw: (T, H) evening load per home from the load survey (e.g. a week of 30-minute evening readings)
    swappable:(H,) homes the lineman can move
    """
    T, H = loads_kw.shape
    nx = H * 3
    nvar = nx + 1                                      # x plus one slack s (kW)
    c = np.zeros(nvar)
    for i in range(H):
        for p in range(3):
            if p != phase[i]:
                c[i * 3 + p] = 1.0                     # cost 1 per home moved
    c[-1] = 1000.0                                     # imbalance slack is very expensive

    rows = []
    lb, ub = [], []
    # each home on exactly one phase
    A_eq = lil_matrix((H, nvar))
    for i in range(H):
        for p in range(3):
            A_eq[i, i * 3 + p] = 1.0
    rows.append(A_eq.tocsr()); lb += [1.0] * H; ub += [1.0] * H
    # phase load limits at every time step
    avg = loads_kw.sum(axis=1) / 3.0
    A_ph = lil_matrix((T * 3, nvar))
    for t in range(T):
        for p in range(3):
            r = t * 3 + p
            for i in range(H):
                A_ph[r, i * 3 + p] = loads_kw[t, i]
            A_ph[r, nx] = -1.0
    rows.append(A_ph.tocsr()); lb += [-np.inf] * (T * 3); ub += list(np.repeat((1 + eps) * avg, 3))
    from scipy.sparse import vstack
    A = vstack(rows).tocsr()
    lo = np.zeros(nvar)
    hi = np.ones(nvar)
    hi[-1] = np.inf
    for i in range(H):
        if not swappable[i]:
            for p in range(3):
                v = 1.0 if p == phase[i] else 0.0
                lo[i * 3 + p] = hi[i * 3 + p] = v
    integrality = np.ones(nvar)
    integrality[-1] = 0
    res = milp(c, constraints=LinearConstraint(A, lb, ub), integrality=integrality,
               bounds=Bounds(lo, hi), options={"time_limit": time_limit_s, "disp": False})
    if res.x is None:
        return RebalancePlan(phase.copy(), [], float("nan"), f"failed: {res.message}")
    x = res.x[:nx].reshape(H, 3)
    new = x.argmax(axis=1)
    moves = []
    for i in np.flatnonzero(new != phase):
        moves.append({"home": int(i), "pole": None if home_pole is None else int(home_pole[i]),
                      "from_phase": PHASE_NAMES[phase[i]], "to_phase": PHASE_NAMES[new[i]],
                      "evening_kw": round(float(loads_kw[:, i].mean()), 2)})
    return RebalancePlan(new, moves, float(res.x[-1]), res.message)


def evaluate(area: LVArea, loads_kw: np.ndarray, before: np.ndarray, after: np.ndarray,
             upstream: Optional[np.ndarray] = None) -> Dict:
    """Check a plan on the power flow: the numbers a DISCOM engineer will ask for."""
    out = {}
    lim_v = (area.params.v_lower_pu * area.params.v_phase_nominal, area.params.v_upper_pu * area.params.v_phase_nominal)
    for name, ph in (("before", before), ("after", after)):
        r = power_flow(area, loads_kw, phases=ph, upstream_pu=upstream)
        imb = imbalance_ratio(r.i_dt)
        vm = r.v_home_mag
        out[name] = {
            "hottest_phase_ratio_mean": round(float(imb.mean()), 3),
            "hottest_phase_ratio_worst": round(float(imb.max()), 3),
            "neutral_current_a_mean": round(float(np.abs(r.i_dt_neutral).mean()), 1),
            "loss_kw_mean": round(float(r.loss_kw.mean()), 2),
            "loss_share": round(float(r.loss_kw.sum() / r.p_phase_kw.sum()), 4),
            "min_voltage_v": round(float(vm.min()), 1),
            "home_steps_below_limit_share": round(float((vm < lim_v[0]).mean()), 4),
            "dt_capacity_usable_share": round(float(1.0 / imb.max()), 3),
        }
    b, a = out["before"], out["after"]
    out["change"] = {
        "loss_reduction_share": round(1 - a["loss_kw_mean"] / b["loss_kw_mean"], 3),
        "neutral_current_reduction_share": round(1 - a["neutral_current_a_mean"] / b["neutral_current_a_mean"], 3),
        "dt_capacity_recovered_share_of_nameplate": round(a["dt_capacity_usable_share"] - b["dt_capacity_usable_share"], 3),
        "low_voltage_steps_reduction_share": round(
            1 - a["home_steps_below_limit_share"] / max(b["home_steps_below_limit_share"], 1e-9), 3),
    }
    return out


def fix_layer(seed: int = 11, days: int = 14, unmetered_share: float = 0.05, eps: float = 0.10) -> Dict:
    """
    The Fix layer end to end on the detailed DT area:
      1. two weeks of meter data  ->  phase identification (fg/platform/phase_id.py)
      2. one week of evening readings  ->  work order (fewest moves)
      3. the work order applied to the TRUE network  ->  power flow before and after
    Step 3 uses the true phases, so a wrong identification shows up as a worse result.
    Returns the numbers plus the arrays the phase-map screen needs (area, phases, loads).
    """
    from fg.platform.phase_id import identify_phases, simulate_measurements
    from fg.world.network import build_area, upstream_series

    area = build_area(seed=seed)
    p, v_home, v_dt, i_dt, _ = simulate_measurements(area, days, seed, unmetered_share)
    ident = identify_phases(p, v_home, v_dt, i_dt)
    # evening readings, 18:00-23:00, last 7 days (30-minute load survey)
    T = p.shape[0]
    slot = np.arange(T) % 48
    evening = (slot >= 36) & (slot < 46) & (np.arange(T) >= T - 7 * 48)
    loads_ev = p[evening]
    plan = plan_rebalance(ident.phase, loads_ev, area.swappable, eps=eps, home_pole=area.home_pole)
    # apply the moves to the real network: a home the plan moves ends on the planned phase
    moved = plan.new_phase != ident.phase
    after_true = np.where(moved, plan.new_phase, area.phase)
    rng = np.random.default_rng(seed + 100)
    up = upstream_series(loads_ev.shape[0], area.params, rng)
    ev = evaluate(area, loads_ev, area.phase, after_true, upstream=up)
    # all-day losses (for the annual sustainability figure)
    up_all = upstream_series(T, area.params, np.random.default_rng(seed + 200))
    l_b = power_flow(area, p, phases=area.phase, upstream_pu=up_all).loss_kw.mean()
    l_a = power_flow(area, p, phases=after_true, upstream_pu=up_all).loss_kw.mean()
    ev["all_day"] = {"loss_kw_mean_before": round(float(l_b), 3), "loss_kw_mean_after": round(float(l_a), 3),
                     "loss_reduction_share": round(float(1 - l_a / l_b), 3)}
    summary = {"homes": area.n_homes, "dt_kva": area.params.dt_kva,
               "phase_id_accuracy": round(float((ident.phase == area.phase).mean()), 4),
               "records_accuracy": round(float((area.recorded_phase == area.phase).mean()), 4),
               "sent_to_lineman": int(ident.needs_check.sum()),
               "moves": len(plan.moves), "work_order": plan.moves, "solver": plan.status, **ev}
    arrays = {"area": area, "phase_true": area.phase, "phase_recorded": area.recorded_phase,
              "phase_identified": ident.phase, "needs_check": ident.needs_check, "phase_after": after_true,
              "evening_kw": loads_ev.mean(axis=0)}
    return {"summary": summary, "arrays": arrays}


def demo(seed: int = 11, days: int = 14, unmetered_share: float = 0.05, eps: float = 0.10) -> Dict:
    """The Fix layer's numbers (see fix_layer)."""
    return fix_layer(seed, days, unmetered_share, eps)["summary"]
