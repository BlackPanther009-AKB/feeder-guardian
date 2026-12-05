"""
The Store layer: a shared battery at a stressed transformer.

Linear programme over one day in 15-minute steps (solved with SciPy's HiGHS):
  minimise   cost of energy bought  + battery wear  + a large penalty on
             any DT load above its limit  + a penalty on unserved critical load
  subject to state-of-charge balance with charge/discharge efficiency,
             power and energy limits, start = end state of charge.
Prices follow the exchange: cheap in solar hours, dear in the evening.

The battery is installed only where it pays: where it defers a DT upgrade or
replaces a diesel generator at a clinic (blueprint, Store layer).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np
from scipy.optimize import linprog

from fg import config as C


@dataclass(frozen=True)
class Battery:
    energy_kwh: float = 100.0
    power_kw: float = 50.0
    eta_charge: float = 0.95
    eta_discharge: float = 0.95
    soc_start: float = 0.5
    wear_inr_per_kwh: float = 2.0      # second-life degradation cost per kWh discharged [assumption]


def tariff_profile(steps: int = 96) -> np.ndarray:
    """INR/kWh per 15-min step: June 2026 exchange averages (solar hours vs evening)."""
    h = np.arange(steps) * 24 / steps
    price = np.full(steps, 4.5)
    price[(h >= 8) & (h < 16)] = C.ECON.solar_price_inr_per_kwh
    price[(h >= 18) & (h < 23)] = C.ECON.evening_price_inr_per_kwh
    return price


def dispatch(dt_load_kw: np.ndarray, dt_limit_kw: float, bat: Battery = Battery(),
             price: Optional[np.ndarray] = None, step_h: float = 0.25,
             overload_penalty: float = 1000.0) -> Dict:
    """
    dt_load_kw: (T,) forecast DT load. Returns the battery schedule and what it achieved.
    Variables per step: charge c, discharge d, soc s, overload u.
    """
    T = dt_load_kw.shape[0]
    price = tariff_profile(T) if price is None else price
    nv = 4 * T
    ic, id_, is_, iu = 0, T, 2 * T, 3 * T
    cost = np.zeros(nv)
    cost[ic:ic + T] = price * step_h
    cost[id_:id_ + T] = (-price + bat.wear_inr_per_kwh) * step_h
    cost[iu:iu + T] = overload_penalty
    A_eq, b_eq = [], []
    E = bat.energy_kwh
    for t in range(T):
        row = np.zeros(nv)
        row[is_ + t] = 1.0
        if t > 0:
            row[is_ + t - 1] = -1.0
        row[ic + t] = -bat.eta_charge * step_h
        row[id_ + t] = step_h / bat.eta_discharge
        A_eq.append(row)
        b_eq.append(bat.soc_start * E if t == 0 else 0.0)
    row = np.zeros(nv)
    row[is_ + T - 1] = 1.0
    A_eq.append(row)
    b_eq.append(bat.soc_start * E)
    A_ub, b_ub = [], []
    for t in range(T):
        row = np.zeros(nv)               # load + c - d - u <= limit
        row[ic + t] = 1.0
        row[id_ + t] = -1.0
        row[iu + t] = -1.0
        A_ub.append(row)
        b_ub.append(dt_limit_kw - dt_load_kw[t])
    bounds = ([(0, bat.power_kw)] * T + [(0, bat.power_kw)] * T + [(0.1 * E, E)] * T + [(0, None)] * T)
    res = linprog(cost, A_ub=np.array(A_ub), b_ub=np.array(b_ub), A_eq=np.array(A_eq), b_eq=np.array(b_eq),
                  bounds=bounds, method="highs")
    if not res.success:
        return {"status": res.message}
    x = res.x
    c, d, s, u = x[ic:ic + T], x[id_:id_ + T], x[is_:is_ + T], x[iu:iu + T]
    net = dt_load_kw + c - d
    over_before = np.maximum(0, dt_load_kw - dt_limit_kw)
    return {"status": "optimal",
            "charge_kw": c.round(2).tolist(), "discharge_kw": d.round(2).tolist(), "soc_kwh": s.round(1).tolist(),
            "peak_before_kw": round(float(dt_load_kw.max()), 1), "peak_after_kw": round(float(net.max()), 1),
            "overload_kwh_before": round(float(over_before.sum() * step_h), 1),
            "overload_kwh_after": round(float(u.sum() * step_h), 1),
            "energy_cost_change_inr_per_day": round(float(((c - d) * price).sum() * step_h), 0),
            "discharged_kwh": round(float(d.sum() * step_h), 1)}


def demo(seed: int = 71) -> Dict:
    """A 200 kVA DT that runs 15% over its limit for two evening hours."""
    rng = np.random.default_rng(seed)
    h = np.arange(96) / 4
    base = 120 + 25 * np.exp(-((h - 8) / 2) ** 2) + 95 * np.exp(-((h - 21) / 2.2) ** 2)
    load = base * (1 + 0.03 * rng.standard_normal(96))
    limit = 200 * C.POWER_FACTOR
    r = dispatch(load, limit)
    r.pop("charge_kw"); r.pop("discharge_kw"); r.pop("soc_kwh")
    r["dt_limit_kw"] = round(limit, 1)
    return r
