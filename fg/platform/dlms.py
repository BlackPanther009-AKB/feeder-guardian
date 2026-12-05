"""
Standards-native meter control: a Lifeline stage written as DLMS/COSEM
Limiter settings (interface class 71), the object Indian smart meters
(IS 15959 Part 2, IS 16444) use for load limiting.

Limiter attributes (DLMS Blue Book):
   2 monitored_value                 what is compared to the threshold (active power)
   3 threshold_active                the limit in force now
   4 threshold_normal                the everyday limit (sanctioned load)
   5 threshold_emergency             the limit while an emergency profile runs  <- the stage
   6 min_over_threshold_duration     seconds over the limit before acting      <- 60 s in the spec
   7 min_under_threshold_duration    seconds under the limit before reconnecting
   8 emergency_profile               (id, activation_time, duration)          <- start and length
   9 emergency_profile_group_id_list groups that should obey the profile      <- one group per DT
  10 emergency_profile_active        read-only flag
  11 actions                         scripts run when over / under the threshold

A typical OBIS code for the limiter is 0-0:17.0.0.255.

VERIFY against your meter maker's IS 15959 object list before a pilot:
whether the emergency profile is enabled, the units (W vs kW), and how
reconnection attempts and lockout are configured (often in a separate
disconnect-control object, class 70, and the maker's own parameters).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from fg import config as C
from fg.platform.headend import StageCommand

LIMITER_OBIS = "0-0:17.0.0.255"
DISCONNECT_CONTROL_OBIS = "0-0:96.3.10.255"


def stage_to_limiter(cmd: StageCommand, meter: C.MeterSettings = C.SPEC_METER,
                     normal_kw: float = C.NORMAL_THRESHOLD_KW) -> Dict:
    start = datetime.fromtimestamp(cmd.start_epoch_s, tz=timezone.utc).isoformat()
    return {
        "logical_name": LIMITER_OBIS,
        "class_id": 71,
        "attributes": {
            "4_threshold_normal_W": int(normal_kw * 1000),
            "5_threshold_emergency_W": int(round(cmd.threshold_kw * 1000)),
            "6_min_over_threshold_duration_s": meter.persist_min * 60,
            "7_min_under_threshold_duration_s": meter.reconnect_min * 60,
            "8_emergency_profile": {"id": cmd.profile_id, "activation_time": start,
                                    "duration_s": cmd.duration_min * 60},
            "9_emergency_profile_group_id_list": list(cmd.dt_ids),
        },
        "related": {
            "disconnect_control": DISCONNECT_CONTROL_OBIS,
            "auto_reconnect_attempts": meter.max_auto_reconnects,
            "lockout_s": meter.lockout_min * 60,
            "note": "Reconnect attempts and lockout are usually maker parameters; confirm per meter make.",
        },
    }
