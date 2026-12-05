"""
The walking skeleton: the blueprint's numbers from class averages alone,
in well under a second. This is what Day 3 of the plan must show on screen,
and what the tests check first.

It uses each class's average evening demand (no minutes, no meters), so it is
the optimistic, easy-to-explain version. The event engine (fg/engine.py) is
the honest version; present the engine's numbers once it runs.
"""
from __future__ import annotations

from typing import Dict

import numpy as np

from fg import config as C
from fg.config import MeterSettings
from fg.platform.optimiser import loosest_stage_waterfill, waterfill_cap, waterfill_reduction
from fg.world.meters import worst_case_household


def _feeder_counts():
    rows = []
    for spec in C.FEEDERS:
        homes = {c: spec.mix.get(c, 0.0) * spec.homes for c in ("low", "mid", "upper")}
        homes["shop"] = spec.shops
        rows.append((spec, homes))
    return rows


def district_loads():
    """(per-connection average kW array, feeder index, class names)"""
    d, f, cl = [], [], []
    for fi, (spec, homes) in enumerate(_feeder_counts()):
        for c, n in homes.items():
            n = int(round(n))
            d += [C.TARGET_EVENING_KW[c]] * n
            f += [fi] * n
            cl += [c] * n
    return np.array(d), np.array(f), np.array(cl)


def skeleton(shortfall: float = 0.20) -> Dict:
    d, f, cl = district_loads()
    peak = d.sum()
    R = shortfall * peak
    out = {"connections": int(len(d)), "district_peak_kw": round(float(peak), 1), "shortfall": shortfall,
           "gap_kw": round(float(R), 1), "feeders": {}}
    # baselines
    avg = peak / len(d)
    out["even_rotation_dark"] = int(round(R / avg))
    order = np.argsort([s.loss_rank for s in C.FEEDERS])
    left, dark = R, 0.0
    for fi in order:
        sel = f == fi
        load = d[sel].sum()
        if left >= load:
            dark += sel.sum()
            left -= load
        else:
            dark += sel.sum() * left / load
            left = 0
            break
    out["poorest_first_dark"] = int(round(dark))
    # district cap vs per-feeder caps
    cap = waterfill_cap(d, R)
    out["district_cap_kw"] = None if cap is None else round(cap, 3)
    for fi, spec in enumerate(C.FEEDERS):
        sel = f == fi
        own_cap = waterfill_cap(d[sel], shortfall * d[sel].sum(), floor_kw=0.0)   # no floor: shows the squeeze
        out["feeders"][spec.feeder_id] = {
            "name": spec.name, "peak_kw": round(float(d[sel].sum()), 1),
            "per_feeder_cap_kw": None if own_cap is None else round(own_cap, 3),
            "per_feeder_cap_below_floor": bool(own_cap is not None and own_cap < C.ESSENTIAL_FLOOR_KW),
            "district_cap_reduction_kw": None if cap is None else round(waterfill_reduction(d[sel], cap), 1),
            "trimmed_connections_district_cap": int((d[sel] > (cap or 0)).sum()),
        }
    st = loosest_stage_waterfill(d, R)
    out["stage"] = st
    if st is not None:
        lim = C.STAGES[st - 1].limit_kw
        out["stage_reduction_kw"] = round(waterfill_reduction(d, lim), 1)
        out["stage_overshoot"] = round(waterfill_reduction(d, lim) / R - 1, 3)
    out["stage_table"] = [{"stage": s.number, "limit_kw": s.limit_kw,
                           "covers_shortfall_up_to": round(waterfill_reduction(d, s.limit_kw) / peak, 3),
                           "connections_at_limit": int((d > s.limit_kw).sum())} for s in C.STAGES]
    out["max_shortfall_without_dark_homes"] = round(waterfill_reduction(d, C.ESSENTIAL_FLOOR_KW) / peak, 3)
    out["worst_case_household"] = {
        "spec_meter": worst_case_household(C.SPEC_METER),
        "lockout_to_window_end": worst_case_household(MeterSettings(lockout_to_window_end=True)),
        "tuned_meter": worst_case_household(C.TUNED_METER),
    }
    return out
