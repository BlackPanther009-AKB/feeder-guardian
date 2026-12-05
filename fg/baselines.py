"""
Today's practice, modelled fairly so we beat a real baseline, not a straw man.

When the state is short, the DISCOM switches off whole circuits in rotation.
We model shedding at distribution-transformer level, in 30-minute slots:

* even rotation  - every DT takes its turn; over a summer each loses supply
                   for a similar share of time.
* poorest first  - circuits are shed in order of their losses, highest first.
                   [source] an MSEDCL circular of April 2022 set 1.5 hours of
                   shedding for the best feeder group and 5 hours for the worst
                   (reported by Nagpur Today). High-loss feeders are usually
                   the low-income ones.

Real shedding is usually at 11 kV feeder level, which is coarser. DT-level
rotation is the kindest version of today's practice, so our comparison is
conservative.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

import numpy as np


@dataclass
class RotationState:
    """Remembers whose turn it is, across events in a summer."""
    order: np.ndarray                       # DT order for even rotation
    pointer: int = 0
    feeder_pointer: Dict[int, int] = field(default_factory=dict)


def new_rotation_state(n_dt: int, rng: np.random.Generator) -> RotationState:
    return RotationState(order=rng.permutation(n_dt))


def shed_schedule(dt_load_kw: np.ndarray, dt_feeder: np.ndarray, feeder_loss_rank: List[int],
                  target_kw: float, window_min: int, slot_min: int, state: RotationState,
                  policy: str) -> np.ndarray:
    """
    (window_min, D) bool: True where a DT is switched off.
    dt_load_kw: forecast load per DT (what the control room would use).
    policy: "even" or "poorest_first".
    """
    D = dt_load_kw.shape[0]
    n_slots = int(np.ceil(window_min / slot_min))
    sched = np.zeros((window_min, D), dtype=bool)
    if target_kw <= 0:
        return sched
    for k in range(n_slots):
        shed = np.zeros(D, dtype=bool)
        total = 0.0
        if policy == "even":
            guard = 0
            while total < target_kw and guard < D:
                j = state.order[state.pointer % D]
                state.pointer += 1
                guard += 1
                if not shed[j]:
                    shed[j] = True
                    total += dt_load_kw[j]
        elif policy == "poorest_first":
            # feeders from highest loss (rank 1) to lowest
            for f in np.argsort(feeder_loss_rank):
                dts = np.flatnonzero(dt_feeder == f)
                ptr = state.feeder_pointer.get(int(f), 0)
                for step in range(len(dts)):
                    if total >= target_kw:
                        break
                    j = dts[(ptr + step) % len(dts)]
                    shed[j] = True
                    total += dt_load_kw[j]
                    state.feeder_pointer[int(f)] = ptr + step + 1
                if total >= target_kw:
                    break
        else:
            raise ValueError(policy)
        sched[k * slot_min:(k + 1) * slot_min, :] = shed
    return sched
