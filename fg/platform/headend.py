"""
The virtual head-end: the only door between the platform and the meters.

A real DISCOM runs a head-end system (HES) and a meter data management system
(MDM), operated by its smart-meter service provider. Feeder Guardian would
integrate with them; here we simulate one so the platform is built against the
same shape of interface it will meet in a pilot.

What the platform may do through this door:
  READ   30-minute load survey per meter, DT meter readings, relay events
  WRITE  stage schedules (a limit, a start time, a duration, a meter group)
         and the fast-lane activation of a schedule already stored in meters
What it can never do:
  * send a plain disconnect,
  * set a limit below the essential floor (Stage 4),
  * send unsigned commands, or more than a set number per DT per hour.
(Trust pack, upgrade 9.)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

import numpy as np

from fg import config as C


@dataclass
class StageCommand:
    command_id: str
    dt_ids: List[int]                 # meter groups (one per DT)
    threshold_kw: float
    start_epoch_s: int                # when the limit starts (meter's own clock)
    duration_min: int
    profile_id: int                   # emergency profile id stored in the meters
    issued_epoch_s: int
    signature: str = ""

    def payload(self) -> bytes:
        d = asdict(self)
        d.pop("signature")
        return json.dumps(d, sort_keys=True, separators=(",", ":")).encode()


def sign(cmd: StageCommand, key: bytes) -> StageCommand:
    cmd.signature = hmac.new(key, cmd.payload(), hashlib.sha256).hexdigest()
    return cmd


@dataclass
class HeadEndPolicy:
    floor_kw: float = C.ESSENTIAL_FLOOR_KW
    max_duration_min: int = 240
    max_commands_per_dt_per_hour: int = 4     # schedule + up to 2 watch-and-adjust changes + 1 spare
    min_notice_s: int = 0                     # 0 allows same-day scheduling; a pilot may require more


class VirtualHeadEnd:
    """
    Holds the simulated meters' data and enforces the safety envelope on commands.
    load_survey: (N,) or (T, N) kW from the world; dt_of_meter: (N,)
    """

    def __init__(self, key: bytes, dt_of_meter: np.ndarray, load_survey_kw: np.ndarray,
                 voltage_survey_v: Optional[np.ndarray] = None, policy: HeadEndPolicy = HeadEndPolicy(),
                 clock=time.time):
        self._key = key
        self.dt_of_meter = dt_of_meter
        self._load = load_survey_kw
        self._volt = voltage_survey_v
        self.policy = policy
        self.clock = clock
        self.accepted: List[StageCommand] = []
        self.rejected: List[Dict] = []
        self.relay_events: List[Dict] = []
        self._history: Dict[int, List[float]] = {}
        self.active_profiles: Dict[int, StageCommand] = {}

    # ---------------- reads ----------------
    def load_survey(self, meter_ids: Optional[np.ndarray] = None) -> np.ndarray:
        x = self._load
        return x if meter_ids is None else x[..., meter_ids]

    def voltage_survey(self, meter_ids: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
        if self._volt is None:
            return None
        return self._volt if meter_ids is None else self._volt[..., meter_ids]

    def meters_on_dt(self, dt_id: int) -> np.ndarray:
        return np.flatnonzero(self.dt_of_meter == dt_id)

    def record_relay_event(self, meter_id: int, kind: str, epoch_s: float) -> None:
        self.relay_events.append({"meter": int(meter_id), "event": kind, "time": epoch_s})

    # ---------------- writes ----------------
    def push_stage_schedule(self, cmd: StageCommand) -> Dict:
        reason = self._check(cmd)
        if reason:
            self.rejected.append({"command_id": cmd.command_id, "reason": reason})
            return {"accepted": False, "reason": reason}
        now = self.clock()
        for j in cmd.dt_ids:
            self._history.setdefault(int(j), []).append(now)
        self.accepted.append(cmd)
        self.active_profiles[cmd.profile_id] = cmd
        return {"accepted": True, "command_id": cmd.command_id, "meters": int(np.isin(self.dt_of_meter, cmd.dt_ids).sum())}

    def activate_now(self, profile_id: int, signature: str) -> Dict:
        """Fast lane (cloud banks): start a schedule already stored in the meters, by one broadcast."""
        cmd = self.active_profiles.get(profile_id)
        if cmd is None:
            return {"accepted": False, "reason": "unknown profile"}
        expect = hmac.new(self._key, f"activate:{profile_id}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, signature):
            return {"accepted": False, "reason": "bad signature"}
        cmd.start_epoch_s = int(self.clock())
        return {"accepted": True, "profile_id": profile_id, "start_epoch_s": cmd.start_epoch_s}

    def _check(self, cmd: StageCommand) -> Optional[str]:
        expect = hmac.new(self._key, cmd.payload(), hashlib.sha256).hexdigest()
        if not cmd.signature or not hmac.compare_digest(expect, cmd.signature):
            return "bad signature"
        if cmd.threshold_kw < self.policy.floor_kw - 1e-9:
            return f"limit below the essential floor of {self.policy.floor_kw} kW"
        if not (0 < cmd.duration_min <= self.policy.max_duration_min):
            return "duration out of range"
        known = set(np.unique(self.dt_of_meter).tolist())
        if not set(cmd.dt_ids) <= known:
            return "unknown meter group"
        now = self.clock()
        if cmd.start_epoch_s < now + self.policy.min_notice_s - 1:
            return "start time too soon"
        for j in cmd.dt_ids:
            recent = [t for t in self._history.get(int(j), []) if now - t < 3600]
            if len(recent) >= self.policy.max_commands_per_dt_per_hour:
                return f"rate limit reached for DT {j}"
        return None


def activation_signature(key: bytes, profile_id: int) -> str:
    return hmac.new(key, f"activate:{profile_id}".encode(), hashlib.sha256).hexdigest()
