"""
Capacity Rights Exchange (moonshot, experimental).

During a stage every connection on a DT holds the same limit. A home that
will use less can lend spare headroom to a neighbour who needs more (a shop,
a home with a medical need), for a bill credit. The DT's total never changes
and no energy is traded, so no trading licence is needed: two meters' limits
simply move in opposite directions.

Rules here (all [assumption], to be designed with the regulator):
  * lenders keep a buffer above their forecast use, and never go below the floor
  * a borrower's limit rises by at most max_borrow_kw
  * matching happens only within one DT
  * price per kW of headroom for the window, paid by the borrower to the lender
"""
from __future__ import annotations

from typing import Dict

import numpy as np

from fg import config as C


def exchange(limit_kw: np.ndarray, forecast_peak_kw: np.ndarray, dt: np.ndarray, requests_kw: Dict[int, float],
             buffer_kw: float = 0.2, max_borrow_kw: float = 1.0, price_inr_per_kw: float = 4.0) -> Dict:
    """
    limit_kw: (N,) stage limit per connection; forecast_peak_kw: (N,) expected peak use in the window
    requests_kw: {connection index: extra kW wanted}
    """
    new = limit_kw.astype(float).copy()
    spare = np.maximum(0.0, limit_kw - np.maximum(forecast_peak_kw + buffer_kw, C.ESSENTIAL_FLOOR_KW))
    trades = []
    for i, want in sorted(requests_kw.items(), key=lambda kv: -kv[1]):
        want = min(want, max_borrow_kw)
        lenders = np.flatnonzero((dt == dt[i]) & (spare > 0) & (np.arange(len(dt)) != i))
        lenders = lenders[np.argsort(-spare[lenders])]
        got = 0.0
        for j in lenders:
            if got >= want - 1e-9:
                break
            take = min(spare[j], want - got)
            spare[j] -= take
            new[j] -= take
            got += take
            trades.append({"from": int(j), "to": int(i), "kw": round(float(take), 3),
                           "credit_inr": round(float(take * price_inr_per_kw), 2)})
        new[i] += got
    per_dt_before = np.bincount(dt, weights=limit_kw)
    per_dt_after = np.bincount(dt, weights=new)
    return {"new_limit_kw": new, "trades": trades,
            "dt_total_unchanged": bool(np.allclose(per_dt_before, per_dt_after)),
            "granted_kw": {int(i): round(float(new[i] - limit_kw[i]), 3) for i in requests_kw}}
