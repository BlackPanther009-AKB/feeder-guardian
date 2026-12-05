"""
Transformer health: how hard each DT is working, and early signs of a fault.

1. Thermal ageing (IEEE C57.91, clause 7, steady state).
   Hot-spot temperature from ambient and load:
       theta_H = theta_A + dTO_R * ((K^2 R + 1) / (R + 1))^n + dH_R * K^(2m)
   Ageing acceleration relative to a 110 C hot spot:
       F_AA = exp(15000/383 - 15000/(theta_H + 273))
   K is the hottest phase's load over its rated share, because unbalance
   heats the most loaded winding. Typical ONAN values in fg/config.py
   (THERMAL) are [assumption]; use the DT maker's test report where possible.

2. Early fault warning (CUSUM).
   A developing inter-turn fault changes a winding's ratio, so that phase's
   secondary voltage drifts away from what its load would predict.
   We learn, on a healthy period, how each phase's voltage deviation depends
   on its own current; then a one-sided CUSUM on the residual raises an
   alarm when the drift persists. (Idea after Oak Ridge / OSTI work on
   detecting inter-turn faults from smart-meter data.)
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np

from fg import config as C


def hotspot_c(k_load: np.ndarray, ambient_c: np.ndarray, p: dict = C.THERMAL) -> np.ndarray:
    k = np.asarray(k_load, dtype=float)
    R = p["loss_ratio_R"]
    top = p["top_oil_rise_rated"] * ((k ** 2 * R + 1) / (R + 1)) ** p["n"]
    hs = p["hotspot_gradient_rated"] * k ** (2 * p["m"])
    return np.asarray(ambient_c) + top + hs


def ageing_factor(theta_h: np.ndarray) -> np.ndarray:
    return np.exp(15000.0 / 383.0 - 15000.0 / (np.asarray(theta_h) + 273.0))


def hotspot_transient_c(k_load: np.ndarray, ambient_c: np.ndarray, step_min: float,
                        p: dict = C.THERMAL) -> np.ndarray:
    """
    IEEE C57.91 clause 7 exponential model: top-oil rise and hot-spot gradient each
    move towards their ultimate value with their own time constant. Exact for
    loads that are constant within each step. Starts from the steady state of step 0.
    """
    k = np.asarray(k_load, dtype=float)
    amb = np.broadcast_to(np.asarray(ambient_c, dtype=float), k.shape)
    R = p["loss_ratio_R"]
    to_u = p["top_oil_rise_rated"] * ((k ** 2 * R + 1) / (R + 1)) ** p["n"]
    hs_u = p["hotspot_gradient_rated"] * k ** (2 * p["m"])
    a_to = np.exp(-step_min / p["tau_top_oil_min"])
    a_w = np.exp(-step_min / p["tau_winding_min"])
    to, hs = to_u[0], hs_u[0]
    out = np.empty_like(k)
    for t in range(len(k)):
        to = to_u[t] + (to - to_u[t]) * a_to
        hs = hs_u[t] + (hs - hs_u[t]) * a_w
        out[t] = amb[t] + to + hs
    return out


def equivalent_ageing_hours(phase_kw: np.ndarray, ambient_c: np.ndarray, dt_kva: float,
                            step_h: float = 0.5, pf: float = C.POWER_FACTOR, transient: bool = True) -> Dict:
    """
    phase_kw: (T, 3) DT phase loads; ambient_c: (T,).
    Returns hours of insulation life used versus hours elapsed.
    transient=True uses the exponential (thermal-lag) model; False uses steady state at each
    step, which overstates ageing for short evening peaks.
    K is the hottest phase's load over its per-phase rating (the most loaded winding).
    """
    rated_phase_kw = dt_kva * pf / 3.0
    k = phase_kw.max(axis=1) / rated_phase_kw
    th = hotspot_transient_c(k, ambient_c, step_h * 60.0) if transient else hotspot_c(k, ambient_c)
    faa = ageing_factor(th)
    return {"hours": float(len(k) * step_h), "life_hours_used": float(faa.sum() * step_h),
            "peak_hotspot_c": float(th.max()), "peak_k": float(k.max()),
            "hours_hotspot_above_140c": float((th > 140).sum() * step_h)}


def cusum(residual: np.ndarray, k: float, h: float) -> Optional[int]:
    """One-sided (upward) CUSUM. Returns the index of the first alarm, or None."""
    s = 0.0
    for i, r in enumerate(residual):
        s = max(0.0, s + r - k)
        if s > h:
            return i
    return None


class WindingFaultDetector:
    """Learns V-deviation vs current per phase on healthy data, then watches the residual."""

    def fit(self, v_dt: np.ndarray, i_dt: np.ndarray) -> "WindingFaultDetector":
        common = v_dt.mean(axis=1, keepdims=True)
        dev = v_dt - common
        self.coef = []
        resid = []
        for p in range(3):
            X = np.c_[np.ones(len(i_dt)), i_dt[:, p], i_dt.mean(axis=1)]
            b, *_ = np.linalg.lstsq(X, dev[:, p], rcond=None)
            self.coef.append(b)
            resid.append(dev[:, p] - X @ b)
        resid = np.array(resid).T
        self.sigma = resid.std(axis=0)
        return self

    def residual(self, v_dt: np.ndarray, i_dt: np.ndarray) -> np.ndarray:
        common = v_dt.mean(axis=1, keepdims=True)
        dev = v_dt - common
        out = np.zeros_like(dev)
        for p in range(3):
            X = np.c_[np.ones(len(i_dt)), i_dt[:, p], i_dt.mean(axis=1)]
            out[:, p] = (dev[:, p] - X @ self.coef[p]) / self.sigma[p]
        return out

    def watch(self, v_dt: np.ndarray, i_dt: np.ndarray, k: float = 0.5, h: float = 8.0) -> Dict:
        r = self.residual(v_dt, i_dt)
        alarms = {}
        for p in range(3):
            up = cusum(r[:, p], k, h)
            down = cusum(-r[:, p], k, h)
            first = min([x for x in (up, down) if x is not None], default=None)
            alarms["RYB"[p]] = first
        return alarms


def fault_detection_demo(days_healthy: int = 14, days_watch: int = 14, fault_start_day: int = 5,
                         drift_v_per_day: float = 0.4, fault_phase: int = 1, seed: int = 51) -> Dict:
    """
    Simulate a DT, learn on healthy weeks, then inject a slowly growing voltage drift on one phase
    (a developing inter-turn fault) and report how fast CUSUM catches it.
    """
    from fg.world.loads import daily_profiles
    from fg.world.network import build_area, meter_voltage_reading, power_flow, upstream_series
    rng = np.random.default_rng(seed)
    area = build_area(seed=seed)
    days = days_healthy + days_watch
    p = daily_profiles(area.cls_names, days, rng).T
    up = upstream_series(p.shape[0], area.params, rng)
    r = power_flow(area, p, upstream_pu=up)
    v = meter_voltage_reading(np.abs(r.v_bus), area.params, rng)
    i = np.abs(r.i_dt) * (1 + 0.01 * rng.standard_normal(r.i_dt.shape))
    T_h = days_healthy * 48
    start = T_h + fault_start_day * 48
    drift = np.zeros(p.shape[0])
    drift[start:] = drift_v_per_day * (np.arange(p.shape[0] - start) / 48.0)
    v_fault = v.copy()
    v_fault[:, fault_phase] += drift
    det = WindingFaultDetector().fit(v[:T_h], i[:T_h])
    healthy_alarms = det.watch(v[T_h:], i[T_h:])
    alarms = det.watch(v_fault[T_h:], i[T_h:])
    a = alarms["RYB"[fault_phase]]
    delay_days = None if a is None else round((T_h + a - start) / 48.0, 2)
    return {"fault_phase": "RYB"[fault_phase], "drift_v_per_day": drift_v_per_day,
            "false_alarms_on_healthy_data": {k: v for k, v in healthy_alarms.items() if v is not None},
            "alarm_delay_days": delay_days,
            "drift_at_alarm_v": None if a is None else round(float(drift[T_h + a]), 2)}


def ageing_demo(seed: int = 11, days: int = 7, ambient_mean_c: float = 34.0, ambient_swing_c: float = 6.0,
                load_growth: float = 1.0) -> Dict:
    """
    Insulation life used by one DT over a hot week, before and after the Fix layer
    rebalances its phases. Unbalance puts the hottest winding at a higher K, and
    ageing grows steeply with K, so the same energy ages the DT much faster.
    load_growth scales every home's load (e.g. 1.2 = a summer 20% hotter than the base profiles).
    """
    from fg.platform.rebalance import plan_rebalance
    from fg.world.loads import daily_profiles
    from fg.world.network import build_area, power_flow, upstream_series
    rng = np.random.default_rng(seed)
    area = build_area(seed=seed)
    p = daily_profiles(area.cls_names, days, rng).T * load_growth
    T = p.shape[0]
    up = upstream_series(T, area.params, rng)
    hour = (np.arange(T) % 48) / 2.0
    ambient = ambient_mean_c + ambient_swing_c * np.cos((hour - 15.0) / 24.0 * 2 * np.pi)
    slot = np.arange(T) % 48
    evening = (slot >= 36) & (slot < 46)
    plan = plan_rebalance(area.phase, p[evening], area.swappable, home_pole=area.home_pole)
    out = {"dt_kva": area.params.dt_kva, "days": days, "moves": len(plan.moves)}
    for name, ph in (("before", area.phase), ("after", plan.new_phase)):
        r = power_flow(area, p, phases=ph, upstream_pu=up)
        a = equivalent_ageing_hours(r.p_phase_kw, ambient, area.params.dt_kva)
        out[name] = {k: round(v, 2) for k, v in a.items()}
    b, a = out["before"]["life_hours_used"], out["after"]["life_hours_used"]
    out["ageing_reduction_share"] = round(1 - a / b, 3) if b > 0 else 0.0
    return out
