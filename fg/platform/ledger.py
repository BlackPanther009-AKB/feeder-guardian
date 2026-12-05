"""
The fairness ledger: who gave up how much, what they earned, and whose turn
it is next.

Rebates use a peer baseline. A connection's baseline is the lower of
  * its own usual evening demand, and
  * the median usual demand of its peers (same transformer, same consumption band).
So a home cannot earn more by inflating its own usage before an event, and a
home that is naturally low earns nothing for doing nothing.

A home whose meter tripped during the event earns no rebate for that event:
being cut off by its own meter is not a saving it chose, and paying for it
would reward ignoring the stage.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np

from fg import config as C


def consumption_band(d_hat: np.ndarray, bands: int = 5) -> np.ndarray:
    edges = np.quantile(d_hat, np.linspace(0, 1, bands + 1)[1:-1])
    return np.searchsorted(edges, d_hat, side="right")


class Ledger:
    def __init__(self, d_hat: np.ndarray, dt: np.ndarray, cls_names: np.ndarray, critical: np.ndarray,
                 rebate_inr_per_kwh: float = C.ECON.rebate_inr_per_kwh):
        self.n = d_hat.shape[0]
        self.dt = dt
        self.cls_names = cls_names
        self.critical = critical
        self.d_hat = d_hat
        self.band = consumption_band(d_hat)
        self.rate = rebate_inr_per_kwh
        # peer baseline
        key = dt * 10 + self.band
        peer_median = np.zeros(self.n)
        for k in np.unique(key):
            sel = key == k
            peer_median[sel] = np.median(d_hat[sel])
        self.baseline_kw = np.minimum(d_hat, peer_median)
        # running totals
        self.curtailed_kwh = np.zeros(self.n)      # true curtailment (audit)
        self.rebate_kwh = np.zeros(self.n)          # curtailment against the peer baseline (paid)
        self.rebate_inr = np.zeros(self.n)
        self.trips = np.zeros(self.n, dtype=int)
        self.off_minutes = np.zeros(self.n)
        self.events_limited = np.zeros(self.n, dtype=int)
        self.events = 0

    def record_event(self, unconstrained_kwh: np.ndarray, drawn_kwh: np.ndarray, limited: np.ndarray,
                     window_h: float, trips: np.ndarray, off_minutes: np.ndarray) -> Dict[str, float]:
        curtailed = np.maximum(0.0, unconstrained_kwh - drawn_kwh)
        eligible = limited & ~self.critical & (np.asarray(trips) == 0)
        paid = np.where(eligible, np.maximum(0.0, self.baseline_kw * window_h - drawn_kwh), 0.0)
        self.curtailed_kwh += curtailed
        self.rebate_kwh += paid
        self.rebate_inr += paid * self.rate
        self.trips += trips
        self.off_minutes += off_minutes
        self.events_limited += limited.astype(int)
        self.events += 1
        self.last_paid_inr = paid * self.rate
        return {"curtailed_kwh": float(curtailed.sum()), "rebate_inr": float((paid * self.rate).sum()),
                "homes_paid": int((paid > 0).sum()), "limited_homes_not_paid_tripped": int((limited & (np.asarray(trips) > 0)).sum())}

    def dt_burden(self, n_dt: int) -> np.ndarray:
        """Mean kWh curtailed per connection on each DT: the rotation key."""
        tot = np.bincount(self.dt, weights=self.curtailed_kwh, minlength=n_dt)
        cnt = np.bincount(self.dt, minlength=n_dt)
        return tot / np.maximum(cnt, 1)

    def equity_audit(self) -> Dict:
        total = self.curtailed_kwh.sum()
        out = {"events": self.events, "curtailed_kwh_total": round(float(total), 1),
               "rebates_inr_total": round(float(self.rebate_inr.sum()), 0)}
        if total <= 0:
            return out
        out["share_by_class"] = {c: round(float(self.curtailed_kwh[self.cls_names == c].sum() / total), 3)
                                 for c in C.CLASSES}
        top = self.d_hat >= np.quantile(self.d_hat, 0.8)
        out["share_from_top_fifth"] = round(float(self.curtailed_kwh[top].sum() / total), 3)
        bottom = self.d_hat <= np.quantile(self.d_hat, 0.4)
        out["share_from_bottom_two_fifths"] = round(float(self.curtailed_kwh[bottom].sum() / total), 3)
        return out

    def receipt(self, i: int, event_curtailed_kwh: float, event_rebate_inr: float) -> Dict:
        return {"connection": int(i), "gave_up_kwh": round(float(event_curtailed_kwh), 2),
                "earned_inr": round(float(event_rebate_inr), 2),
                "season_gave_up_kwh": round(float(self.curtailed_kwh[i]), 2),
                "season_earned_inr": round(float(self.rebate_inr[i]), 2)}
