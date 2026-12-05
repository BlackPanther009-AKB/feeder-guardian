"""
The model district: one substation, three 11 kV feeders, 60 distribution
transformers (DTs) and 9,450 connections.

Everything here is the *simulated world*. The platform must never read these
arrays directly in the product; it sees the world only through the head-end
(fg/platform/headend.py). The engine and tests may read them to score results.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from fg import config as C
from fg.world.loads import GROUPS, Inventory, build_inventory, simulate_groups


@dataclass
class District:
    # --- connections (length N) ---
    feeder: np.ndarray          # feeder index 0..F-1
    dt: np.ndarray              # global DT index 0..D-1 (also the meter group id)
    cls: np.ndarray             # class index into C.CLASSES
    cls_names: np.ndarray       # class name
    phase: np.ndarray           # true phase 0=R 1=Y 2=B, as found today
    phase_fixed: np.ndarray     # phase after the Fix layer's rebalancing work orders
    critical: np.ndarray        # exempt from limits
    inventory: Inventory
    rated: np.ndarray           # (G, N) rated kW per appliance group
    d_hat: np.ndarray           # platform's estimate of evening demand per connection (kW), from history
    # --- DTs (length D) ---
    dt_feeder: np.ndarray
    dt_kva: np.ndarray
    # --- feeders ---
    feeder_specs: list

    @property
    def n(self) -> int:
        return int(self.feeder.shape[0])

    @property
    def n_dt(self) -> int:
        return int(self.dt_feeder.shape[0])

    def dt_phase_limit_kw(self) -> np.ndarray:
        """(D,) maximum kW one phase of each DT may carry during an event."""
        return self.dt_kva * C.POWER_FACTOR / 3.0 * C.DT_OVERLOAD_LIMIT

    def summary(self) -> dict:
        out = {"connections": self.n, "dts": self.n_dt}
        for f, spec in enumerate(self.feeder_specs):
            sel = self.feeder == f
            out[spec.feeder_id] = {
                "connections": int(sel.sum()),
                "expected_peak_kw": float(self.expected_kw()[sel].sum()),
            }
        return out

    def expected_kw(self) -> np.ndarray:
        """Class-average evening demand per connection (the blueprint's averages)."""
        return np.array([C.TARGET_EVENING_KW[c] for c in self.cls_names])


def build_district(seed: int = 2026, feeders=None, history_evenings: int = 4,
                   history_temp_c: float = C.REFERENCE_TEMP_C) -> District:
    """
    Build the district. history_evenings: how many past evenings the platform
    has seen in its 30-minute load survey; d_hat is each connection's average
    over those evenings (what a DISCOM can actually know).
    """
    rng = np.random.default_rng(seed)
    feeders = feeders or C.FEEDERS
    feeder_l, dt_l, cls_l, dt_feeder, dt_kva = [], [], [], [], []
    dt_base = 0
    for f, spec in enumerate(feeders):
        homes = []
        counts = np.round(np.array([spec.mix[c] for c in ("low", "mid", "upper")]) * spec.homes).astype(int)
        counts[0] += spec.homes - counts.sum()
        for ci, k in enumerate(counts):
            homes += [ci] * int(k)
        homes += [C.CLASSES.index("shop")] * spec.shops
        homes = np.array(homes)
        rng.shuffle(homes)
        dts = np.array_split(np.arange(homes.shape[0]), spec.n_dts)
        for j, idx in enumerate(dts):
            feeder_l.append(np.full(idx.shape[0], f))
            dt_l.append(np.full(idx.shape[0], dt_base + j))
            cls_l.append(homes[idx])
            dt_feeder.append(f)
            dt_kva.append(spec.dt_kva)
        dt_base += spec.n_dts
    feeder = np.concatenate(feeder_l)
    dt = np.concatenate(dt_l)
    cls = np.concatenate(cls_l)
    cls_names = np.array([C.CLASSES[i] for i in cls])
    n = feeder.shape[0]
    phase = rng.choice(3, size=n, p=np.array(C.PHASE_BIAS) / sum(C.PHASE_BIAS))
    critical = rng.random(n) < C.CRITICAL_SHARE
    inv = build_inventory(cls_names, rng)
    rated = inv.group_rated_kw()

    # The platform's view of each connection: average of a few past evenings.
    hist = np.zeros(n)
    for _ in range(history_evenings):
        g = simulate_groups(inv, 120, history_temp_c, rng)
        hist += g.sum(axis=0).mean(axis=1)
    d_hat = hist / history_evenings
    swappable = rng.random(n) >= C.NETWORK.non_swappable_share
    phase_fixed = rebalance_greedy(dt, phase, d_hat, swappable)

    return District(feeder=feeder, dt=dt, cls=cls, cls_names=cls_names, phase=phase,
                    phase_fixed=phase_fixed, critical=critical, inventory=inv, rated=rated, d_hat=d_hat,
                    dt_feeder=np.array(dt_feeder), dt_kva=np.array(dt_kva, dtype=float),
                    feeder_specs=list(feeders))


def rebalance_greedy(dt: np.ndarray, phase: np.ndarray, load: np.ndarray, swappable: np.ndarray) -> np.ndarray:
    """
    Quick rebalancing for the outline feeders: within each DT, homes that can be
    moved are re-placed, largest first, on the lightest phase. (The detailed
    area uses the exact optimiser in fg/platform/rebalance.py, which also
    minimises the number of moves.)
    """
    out = phase.copy()
    for j in np.unique(dt):
        idx = np.flatnonzero(dt == j)
        fixed = idx[~swappable[idx]]
        movable = idx[swappable[idx]]
        ph_load = np.bincount(phase[fixed], weights=load[fixed], minlength=3).astype(float)
        for i in movable[np.argsort(-load[movable])]:
            p = int(np.argmin(ph_load))
            out[i] = p
            ph_load[p] += load[i]
    return out
