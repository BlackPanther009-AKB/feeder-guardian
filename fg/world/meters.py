"""
Virtual smart meters: the load-limit relay logic of a real Indian smart meter.

[source] TP Central Odisha single-phase smart meter specification:
  * the meter disconnects when load stays above the limit for 1 minute,
  * reconnects automatically after 5 minutes,
  * after 3 automatic reconnects, the 4th trip locks out for 30 minutes,
  * the relay is rated for at least 3,000 operations.

The DLMS Limiter object (interface class 71) carries the same ideas:
threshold_normal, threshold_emergency, min_over_threshold_duration and an
emergency profile with an activation time and a duration. A stage is sent
ahead of time as an emergency profile; the meter then acts on its own clock.

This module simulates every meter at once (vectorised over N meters), one
minute per call to step(). Time resolution is one minute, so "over the limit
for 1 minute" means one minute whose average demand exceeds the limit.
"""
from __future__ import annotations

import numpy as np

from fg.config import MeterSettings


class MeterBank:
    def __init__(self, n: int, settings: MeterSettings):
        self.s = settings
        self.closed = np.ones(n, dtype=bool)      # relay closed = supply on
        self.over_run = np.zeros(n, dtype=np.int32)   # consecutive minutes over the limit
        self.under_run = np.zeros(n, dtype=np.int32)  # consecutive minutes under the limit
        self.trip_seq = np.zeros(n, dtype=np.int32)   # trips since the last reset
        self.off_left = np.zeros(n, dtype=np.int32)   # minutes until automatic reconnect
        self.hold = np.zeros(n, dtype=bool)           # locked out until the stage ends
        self.in_lockout = np.zeros(n, dtype=bool)
        # counters for the event
        self.trips = np.zeros(n, dtype=np.int32)
        self.ops = np.zeros(n, dtype=np.int32)
        self.off_minutes = np.zeros(n, dtype=np.int32)
        self.just_reconnected = np.zeros(n, dtype=bool)
        self.supplied = np.ones(n, dtype=bool)

    def step(self, demand_kw: np.ndarray, threshold_kw: np.ndarray, stage_active: np.ndarray) -> np.ndarray:
        """
        Advance one minute.

        demand_kw:    (N,) what each home tries to draw this minute
        threshold_kw: (N,) the limit in force this minute
        stage_active: (N,) True while the meter's emergency profile is running
        Returns drawn_kw: (N,) what the home actually draws (0 if the relay is open).
        """
        s = self.s
        # 1. reconnections due at the start of this minute. A relay that opened at the end of
        #    minute t stays open for exactly reconnect_min (or lockout_min) whole minutes,
        #    t+1 .. t+reconnect_min, and closes at the start of minute t+reconnect_min+1.
        opened = ~self.closed
        timer_done = opened & (self.off_left <= 0) & ~self.hold
        released = opened & self.hold & ~stage_active      # lockout-to-window-end ends with the stage
        self.off_left[opened & ~timer_done] -= 1
        reconnect = timer_done | released
        if reconnect.any():
            self.closed[reconnect] = True
            self.ops[reconnect] += 1
            ended_lockout = reconnect & self.in_lockout
            self.trip_seq[ended_lockout] = 0
            self.in_lockout[reconnect] = False
            self.hold[reconnect] = False
            self.over_run[reconnect] = 0
        self.just_reconnected = reconnect

        # 2. this minute's supply
        self.supplied = self.closed.copy()                  # had supply during this minute
        drawn = np.where(self.closed, demand_kw, 0.0)
        self.off_minutes += ~self.closed

        # 3. limit check on closed relays
        over = self.closed & (demand_kw > threshold_kw + 1e-6)
        self.over_run = np.where(over, self.over_run + 1, 0)
        self.under_run = np.where(self.closed & ~over, self.under_run + 1, 0)
        reset = self.under_run >= s.reset_after_min
        self.trip_seq[reset] = 0

        trip = over & (self.over_run >= s.persist_min)
        if trip.any():
            self.closed[trip] = False
            self.trips[trip] += 1
            self.ops[trip] += 1
            self.trip_seq[trip] += 1
            self.over_run[trip] = 0
            lock = trip & (self.trip_seq > s.max_auto_reconnects)
            normal = trip & ~lock
            self.off_left[normal] = s.reconnect_min
            self.off_left[lock] = s.lockout_min
            self.in_lockout[lock] = True
            if s.lockout_to_window_end:
                self.hold[lock & stage_active] = True
        return drawn


def worst_case_household(settings: MeterSettings, window_min: int = 120, tail_min: int = 60) -> dict:
    """
    A home that ignores the stage for the whole window (always over the limit).
    Returns minutes of supply in the window, trips and relay operations
    (including the final reconnect after the window).
    """
    bank = MeterBank(1, settings)
    supply, total = 0, window_min + tail_min
    for t in range(total):
        active = np.array([t < window_min])
        thr = np.array([1.0 if active[0] else 99.0])
        drawn = bank.step(np.array([3.0]), thr, active)
        if t < window_min:
            supply += int(drawn[0] > 0)
    return {"supply_min": supply, "trips": int(bank.trips[0]), "relay_ops": int(bank.ops[0])}
