"""
The stage optimiser: turns a forecast shortfall into one fair limit for the
whole district, expressed as a Lifeline stage per distribution transformer.

Two ways to estimate what a limit will save:

1. Water-filling on averages (the blueprint's skeleton).
   A connection averaging d kW under a cap C gives up max(0, d - C).
   Fast and easy to explain, but optimistic: a home averaging 1.2 kW often
   passes 1.5 kW for a few minutes, so it has to change more than its
   average suggests.

2. A learned stage response (what the product uses).
   For each stage, the expected reduction of a connection as a function of
   its usual evening demand, learned from past events. In the prototype it is
   learned from calibration runs of the minute-level engine
   (fg/engine.py: calibrate_response).

The plan follows the merit order: Shift and Store reduce the gap first; the
Share layer (Lifeline) covers what is left; rotation is only a last resort
when even Stage 4 everywhere cannot close the gap.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from fg import config as C

STAGE_LIMITS = np.array([C.NORMAL_THRESHOLD_KW] + [s.limit_kw for s in C.STAGES])  # index 0 = no stage


# ---------------------------------------------------------------------------
# 1. Water-filling (skeleton)
# ---------------------------------------------------------------------------
def waterfill_reduction(d_kw: np.ndarray, cap_kw: float) -> float:
    return float(np.maximum(0.0, d_kw - cap_kw).sum())


def waterfill_cap(d_kw: np.ndarray, target_kw: float, floor_kw: float = C.ESSENTIAL_FLOOR_KW,
                  iters: int = 60) -> Optional[float]:
    """Highest cap C >= floor whose water-filling reduction covers target. None if even the floor cannot."""
    if waterfill_reduction(d_kw, floor_kw) < target_kw:
        return None
    lo, hi = floor_kw, float(d_kw.max())
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if waterfill_reduction(d_kw, mid) >= target_kw:
            lo = mid
        else:
            hi = mid
    return lo


def loosest_stage_waterfill(d_kw: np.ndarray, target_kw: float) -> Optional[int]:
    """Loosest stage whose water-filling reduction covers the target."""
    for st in C.STAGES:
        if waterfill_reduction(d_kw, st.limit_kw) >= target_kw:
            return st.number
    return None


# ---------------------------------------------------------------------------
# 2. Learned stage response
# ---------------------------------------------------------------------------
@dataclass
class ResponseModel:
    """Expected reduction (kW) of a connection under each stage, by usual-demand bin."""
    bin_edges: np.ndarray          # (B+1,) on d_hat, kW
    reduction: np.ndarray          # (S+1, B) kW; row 0 (no stage) is zeros

    def predict(self, d_hat: np.ndarray) -> np.ndarray:
        """(S+1, N) expected reduction per stage per connection."""
        b = np.clip(np.searchsorted(self.bin_edges, d_hat, side="right") - 1, 0, self.reduction.shape[1] - 1)
        return self.reduction[:, b]

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"bin_edges": self.bin_edges.tolist(),
                                    "reduction": self.reduction.tolist()}, indent=1), encoding="utf-8")

    @staticmethod
    def load(path: Path) -> "ResponseModel":
        d = json.loads(path.read_text(encoding="utf-8"))
        return ResponseModel(np.array(d["bin_edges"]), np.array(d["reduction"]))

    @staticmethod
    def waterfill(d_hat: np.ndarray, bins: int = 24) -> "ResponseModel":
        """A response model that assumes water-filling on averages (used before calibration)."""
        edges = np.unique(np.quantile(d_hat, np.linspace(0, 1, bins + 1)))
        edges[0], edges[-1] = 0.0, max(edges[-1], 50.0)
        centres = np.array([d_hat[(d_hat >= edges[i]) & (d_hat < edges[i + 1])].mean()
                            if ((d_hat >= edges[i]) & (d_hat < edges[i + 1])).any() else edges[i]
                            for i in range(len(edges) - 1)])
        red = np.zeros((len(STAGE_LIMITS), len(centres)))
        for s in range(1, len(STAGE_LIMITS)):
            red[s] = np.maximum(0, centres - STAGE_LIMITS[s])
        return ResponseModel(edges, red)


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------
@dataclass
class Plan:
    target_kw: float                     # gap the Share layer must close (after Shift and Store), incl. margin
    gap_kw: float                        # the forecast gap before Shift and Store
    shift_kw: float
    store_kw: float
    dt_stage: np.ndarray                 # (D,) stage number per DT, 0 = no stage
    expected_reduction_kw: float
    fallback_kw: float = 0.0             # shortfall left for last-resort rotation
    thermal_tightened: List[int] = field(default_factory=list)
    mode: str = "stages"
    cap_kw: Optional[float] = None       # continuous mode only

    def dt_limit_kw(self) -> np.ndarray:
        if self.mode == "continuous" and self.cap_kw is not None:
            lim = np.full(self.dt_stage.shape, self.cap_kw)
            lim[self.dt_stage == 0] = C.NORMAL_THRESHOLD_KW
            return lim
        return STAGE_LIMITS[self.dt_stage]

    def summary(self) -> Dict:
        counts = {f"stage_{s}": int((self.dt_stage == s).sum()) for s in range(0, len(STAGE_LIMITS))}
        return {"gap_kw": round(self.gap_kw, 1), "shift_kw": round(self.shift_kw, 1),
                "store_kw": round(self.store_kw, 1), "share_target_kw": round(self.target_kw, 1),
                "expected_reduction_kw": round(self.expected_reduction_kw, 1),
                "fallback_kw": round(self.fallback_kw, 1), "dts_per_stage": counts,
                "thermal_tightened_dts": self.thermal_tightened, "mode": self.mode,
                "cap_kw": None if self.cap_kw is None else round(self.cap_kw, 3)}


def plan_event(d_hat: np.ndarray, dt: np.ndarray, phase: np.ndarray, critical: np.ndarray,
               dt_phase_limit_kw: np.ndarray, gap_kw: float, response: ResponseModel,
               dt_burden: Optional[np.ndarray] = None, shift_kw: float = 0.0, store_kw: float = 0.0,
               margin: float = C.SAFETY_MARGIN, demand_scale: float = 1.0,
               mode: str = "stages") -> Plan:
    """
    d_hat:  (N,) usual evening demand per connection (from the 30-minute load survey)
    dt, phase: (N,) DT and phase of each connection (phase from phase identification)
    gap_kw: forecast shortfall for the window
    dt_burden: (D,) ledger burden per DT (kWh curtailed per connection so far); lower = picked first
    demand_scale: forecast demand / usual demand (e.g. hotter than usual)
    """
    D = dt_phase_limit_kw.shape[0]
    d = d_hat * demand_scale
    share_gap = max(0.0, gap_kw - shift_kw - store_kw)
    target = share_gap * (1.0 + margin)
    burden = np.zeros(D) if dt_burden is None else dt_burden
    eligible = ~critical

    if target <= 0:
        return Plan(target, gap_kw, shift_kw, store_kw, np.zeros(D, dtype=int), 0.0, mode=mode)

    if mode == "continuous":
        cap = waterfill_cap(d[eligible], target)
        stage = np.ones(D, dtype=int)
        if cap is None:
            cap = C.ESSENTIAL_FLOOR_KW
            fallback = target - waterfill_reduction(d[eligible], cap)
        else:
            fallback = 0.0
        exp_red = waterfill_reduction(d[eligible], cap)
        return Plan(target, gap_kw, shift_kw, store_kw, stage, exp_red, fallback, mode=mode, cap_kw=cap)

    resp = response.predict(d_hat) * demand_scale              # (S+1, N)
    resp[:, ~eligible] = 0.0
    S = resp.shape[0] - 1
    red_dt = np.zeros((S + 1, D))
    for s in range(1, S + 1):
        red_dt[s] = np.bincount(dt, weights=resp[s], minlength=D)
    totals = red_dt.sum(axis=1)

    s_star = next((s for s in range(1, S + 1) if totals[s] >= target), None)
    fallback = 0.0
    if s_star is None:
        stage = np.full(D, S)
        fallback = target - totals[S]
    else:
        stage = np.full(D, s_star - 1)
        achieved = totals[s_star - 1]
        gain = red_dt[s_star] - red_dt[s_star - 1]
        order = np.lexsort((-gain, burden))          # least burdened first, then biggest gain
        for j in order:
            if achieved >= target:
                break
            if gain[j] < 0.5:                         # tightening here changes nothing
                continue
            stage[j] = s_star
            achieved += gain[j]

    # Thermal check: every DT phase must stay under its limit after the stage.
    tightened = []
    for j in range(D):
        sel = dt == j
        while True:
            after = d[sel] - resp[stage[j], sel]
            ph_load = np.bincount(phase[sel], weights=after, minlength=3)
            if ph_load.max() <= dt_phase_limit_kw[j] or stage[j] >= S:
                break
            stage[j] += 1
            if j not in tightened:
                tightened.append(j)

    expected = float(sum(red_dt[stage[j], j] for j in range(D)))
    return Plan(target, gap_kw, shift_kw, store_kw, stage.astype(int), expected, max(0.0, fallback),
                tightened, mode)
