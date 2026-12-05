"""
Phase identification: which phase (R, Y or B) is each home really on?

Utility records are often wrong. Two signals from meters DISCOMs already have:

A. Energy balance (primary). The DT meter logs each phase's current every
   30 minutes; every home's smart meter logs its kW and voltage. Each home's
   current shows up in exactly one phase's current. Regressing the *changes*
   in each phase's current on the changes in all homes' currents
   (non-negative least squares, plus a constant) gives a coefficient near 1
   for homes on that phase and near 0 for the others. Using changes removes
   most of the slow-moving unmetered load (hooks, streetlights). A refinement
   step then enforces "one home, one phase" by moving homes one at a time
   while the fit improves.

B. Voltage correlation (cross-check). When a phase is loaded more, homes on
   it see their voltage dip together, and so does that phase at the DT.
   Steps: remove the common movement of the 11 kV supply (mean of the three
   DT phase voltages), take changes between readings, correlate each home
   with each phase, then refine with "phase signatures" averaged over the
   homes assigned so far.

Final answer: method A. A home whose fit would get only slightly worse if it
moved phase (small margin) is flagged, and flagged homes go to the lineman to
confirm on the next visit. B's answer is returned alongside (voltage_phase);
where A and B disagree is worth a look too, but it is not used to flag homes.

Measured on the simulated area (157 homes, 4 seeds, 14 days of data):
  unmetered load  5% of phase current: A right for 98.7-100% of homes
  unmetered load 15% (high-theft area): A right for ~86-93%; ~94-98% after
                                         the lineman checks the flagged homes
  B alone: roughly 80-97%, so it is used only as a cross-check.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Sequence

import numpy as np
from scipy.optimize import nnls

from fg import config as C
from fg.world.loads import daily_profiles
from fg.world.network import LVArea, build_area, meter_voltage_reading, power_flow, upstream_series


def _zscore(x: np.ndarray) -> np.ndarray:
    x = x - x.mean(axis=0, keepdims=True)
    sd = x.std(axis=0, keepdims=True)
    return x / np.where(sd > 0, sd, 1.0)


@dataclass
class PhaseIdResult:
    phase: np.ndarray        # (H,) estimated phase
    confidence: np.ndarray   # (H,) cost of moving the home to another phase, relative to its own signal
    needs_check: np.ndarray  # (H,) bool: send to the lineman
    energy_coef: Optional[np.ndarray] = None   # (H, 3) method A coefficients
    voltage_phase: Optional[np.ndarray] = None # (H,) method B answer

    @property
    def agrees_with_voltage(self) -> Optional[np.ndarray]:
        return None if self.voltage_phase is None else self.phase == self.voltage_phase


def voltage_correlation(v_home: np.ndarray, v_dt: np.ndarray, refine_iters: int = 6):
    """Method B. v_home (T, H), v_dt (T, 3) voltage magnitudes. Returns (phase, scores (H,3))."""
    common = v_dt.mean(axis=1, keepdims=True)
    du = _zscore(np.diff(v_home - common, axis=0))
    dw = _zscore(np.diff(v_dt - common, axis=0))
    n = du.shape[0]
    scores = du.T @ dw / n
    phase = scores.argmax(axis=1)
    for _ in range(refine_iters):
        sig = np.stack([du[:, phase == p].mean(axis=1) if (phase == p).any() else dw[:, p]
                        for p in range(3)], axis=1)
        scores = du.T @ _zscore(sig) / n
        new = scores.argmax(axis=1)
        if np.array_equal(new, phase):
            break
        phase = new
    return phase, scores


def energy_balance(p_home_kw: np.ndarray, v_home: np.ndarray, i_dt_phase: np.ndarray,
                   pf: float = C.POWER_FACTOR):
    """
    Method A. Returns (coef (H, 3), A, B): non-negative coefficients of each home in
    each phase's current, plus the differenced home currents A (T-1, H) and phase currents B (T-1, 3).
    """
    i_home = p_home_kw * 1e3 / (np.maximum(v_home, 1.0) * pf)
    A = np.diff(i_home, axis=0)
    B = np.diff(i_dt_phase, axis=0)
    A2 = np.hstack([A, np.ones((A.shape[0], 1)), -np.ones((A.shape[0], 1))])   # free constant
    H = A.shape[1]
    coef = np.zeros((H, 3))
    for p in range(3):
        x, _ = nnls(A2, B[:, p])
        coef[:, p] = x[:H]
    return coef, A, B


def _move_cost(R: np.ndarray, a: np.ndarray, p0: int, q: int) -> float:
    """Change in squared residual if a home with current changes `a` moves from phase p0 to q."""
    return float(((R[:, p0] + a) ** 2).sum() - (R[:, p0] ** 2).sum()
                 + ((R[:, q] - a) ** 2).sum() - (R[:, q] ** 2).sum())


def refine_assignment(phase: np.ndarray, A: np.ndarray, B: np.ndarray, iters: int = 20):
    """Enforce one home, one phase: move homes one at a time while the fit improves.
    Returns (phase, margin) where margin = cheapest move away, relative to the home's own signal."""
    phase = phase.copy()
    A = A - A.mean(axis=0)
    B = B - B.mean(axis=0)
    H = A.shape[1]
    R = B - np.stack([A[:, phase == p].sum(axis=1) for p in range(3)], axis=1)
    for _ in range(iters):
        moved = 0
        for i in range(H):
            p0 = phase[i]
            costs = [(_move_cost(R, A[:, i], p0, q), q) for q in range(3) if q != p0]
            c, q = min(costs)
            if c < -1e-9:
                R[:, p0] += A[:, i]
                R[:, q] -= A[:, i]
                phase[i] = q
                moved += 1
        if moved == 0:
            break
    margin = np.array([min(_move_cost(R, A[:, i], phase[i], q) for q in range(3) if q != phase[i])
                       / max(float((A[:, i] ** 2).sum()), 1e-9) for i in range(H)])
    return phase, margin


def identify_phases(p_home_kw: np.ndarray, v_home: np.ndarray, v_dt: np.ndarray,
                    i_dt_phase: Optional[np.ndarray] = None, margin_threshold: float = 1.0) -> PhaseIdResult:
    """
    p_home_kw (T, H), v_home (T, H): homes' 30-minute load survey
    v_dt (T, 3), i_dt_phase (T, 3): DT meter phase voltages and currents
    If the DT meter has no phase currents, falls back to voltage correlation alone.
    """
    v_phase, v_scores = voltage_correlation(v_home, v_dt)
    if i_dt_phase is None:
        srt = np.sort(v_scores, axis=1)
        conf = np.clip((srt[:, -1] - srt[:, -2]) / 0.2, 0, 1)
        return PhaseIdResult(v_phase, conf, conf < 0.25, None, v_phase)
    coef, A, B = energy_balance(p_home_kw, v_home, i_dt_phase)
    phase, margin = refine_assignment(coef.argmax(axis=1), A, B)
    needs = margin < margin_threshold
    return PhaseIdResult(phase, margin, needs, coef, v_phase)


def simulate_measurements(area: LVArea, days: int, seed: int = 11, unmetered_share: float = 0.05,
                          current_noise: float = 0.01):
    """
    Run the detailed area for `days` days and return what meters would log:
    p (T,H) home kW, v_home (T,H), v_dt (T,3), i_dt (T,3), plus the power-flow result.
    unmetered_share: unmetered load (hooks, streetlights) as a share of each phase's current.
    """
    rng = np.random.default_rng(seed)
    p = daily_profiles(area.cls_names, days, rng).T          # (T, H)
    up = upstream_series(p.shape[0], area.params, rng)
    pf = power_flow(area, p, upstream_pu=up)
    v_home = meter_voltage_reading(pf.v_home_mag, area.params, rng)
    v_dt = meter_voltage_reading(np.abs(pf.v_bus), area.params, rng)
    i_true = np.abs(pf.i_dt)
    T = p.shape[0]
    unmet = np.empty((T, 3))
    e = rng.standard_normal((T, 3))
    unmet[0] = e[0]
    for t in range(1, T):
        unmet[t] = 0.8 * unmet[t - 1] + 0.6 * e[t]
    unmet = unmetered_share * i_true.mean(axis=0) * (1.0 + 0.5 * unmet)
    i_dt = i_true + np.maximum(unmet, 0) + current_noise * i_true * rng.standard_normal((T, 3))
    return p, v_home, v_dt, i_dt, pf


def accuracy_vs_days(days_list: Sequence[int] = (1, 3, 7, 14, 28), seed: int = 11,
                     area: Optional[LVArea] = None, unmetered_share: float = 0.05) -> Dict:
    area = area or build_area()
    max_days = max(days_list)
    p, v_home, v_dt, i_dt, _ = simulate_measurements(area, max_days, seed, unmetered_share)
    out = {"homes": area.n_homes,
           "records_wrong_share": round(float((area.recorded_phase != area.phase).mean()), 3),
           "unmetered_share": unmetered_share, "by_days": {}}
    for days in days_list:
        T = days * 48
        res = identify_phases(p[:T], v_home[:T], v_dt[:T], i_dt[:T])
        ok = res.phase == area.phase
        out["by_days"][days] = {
            "accuracy": round(float(ok.mean()), 4),
            "voltage_only_accuracy": round(float((res.voltage_phase == area.phase).mean()), 4),
            "records_accuracy": round(float((area.recorded_phase == area.phase).mean()), 4),
            "sent_to_lineman": int(res.needs_check.sum()),
            "accuracy_after_lineman_checks": round(float((ok | res.needs_check).mean()), 4),
        }
    return out
