"""
Every number the prototype depends on lives in this file.

Each value says where it comes from:
  [blueprint]  agreed in the Feeder Guardian v2 blueprint
  [source]     taken from a published document (named in docs/ASSUMPTIONS.md)
  [assumption] our engineering estimate - verify or calibrate before quoting it

Change values here, never inside the modules, so every result can be traced
back to one place.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

# ---------------------------------------------------------------------------
# Consumer classes
# ---------------------------------------------------------------------------
# "low", "mid" and "upper" are home income bands; "shop" is a small shop.
CLASSES: Tuple[str, ...] = ("low", "mid", "upper", "shop")

# Average evening demand (kW) per connection at the reference temperature.
# [blueprint] round 1 reference feeder. Replace with CEEW-calibrated values
# using fg/world/calibrate.py once the dataset is downloaded.
TARGET_EVENING_KW: Dict[str, float] = {"low": 0.45, "mid": 1.2, "upper": 3.0, "shop": 1.0}

# Temperature (deg C) at which TARGET_EVENING_KW applies. [assumption]
REFERENCE_TEMP_C: float = 38.0


@dataclass(frozen=True)
class FeederSpec:
    """One 11 kV feeder in the model district."""
    feeder_id: str
    name: str
    homes: int
    shops: int
    mix: Dict[str, float]          # share of homes in each income band
    n_dts: int                     # distribution transformers on the feeder
    dt_kva: float                  # rating of each DT
    loss_rank: int                 # 1 = highest losses = shed first in the "poorest first" baseline


# [blueprint] the three-feeder district: 9,450 connections, 10,350 kW evening peak.
# DT ratings are standard Indian sizes (IS 1180) giving 75-90% average evening
# loading; the low-income feeder runs its DTs hardest, as is common. [assumption]
FEEDERS: List[FeederSpec] = [
    FeederSpec("A", "Affluent", 3000, 150, {"low": 0.10, "mid": 0.50, "upper": 0.40}, 20, 400.0, 3),
    FeederSpec("B", "Mixed", 3000, 150, {"low": 0.60, "mid": 0.30, "upper": 0.10}, 20, 200.0, 2),
    FeederSpec("C", "Low-income", 3000, 150, {"low": 0.90, "mid": 0.10, "upper": 0.00}, 20, 100.0, 1),
]

POWER_FACTOR: float = 0.95                 # household power factor [assumption]
DT_OVERLOAD_LIMIT: float = 1.10            # allowed short-term loading of a DT phase [assumption]
CRITICAL_SHARE: float = 0.01               # connections exempt as critical (clinics, medical devices, pumps) [assumption]
# How unevenly homes sit on the R, Y and B phases in the outline feeders. [assumption]
# The detailed transformer area uses a stronger imbalance (see NETWORK) to show the Fix layer.
PHASE_BIAS: Tuple[float, float, float] = (0.38, 0.33, 0.29)

# ---------------------------------------------------------------------------
# Lifeline stages  [blueprint]
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Stage:
    number: int
    limit_kw: float
    plain_words: str               # what still runs, for messages


STAGES: List[Stage] = [
    Stage(1, 2.0, "a small AC (up to about 1 ton) with fans, lights, TV and fridge"),   # a 1.5-ton AC
                                                                                     # rarely fits (see README)
    Stage(2, 1.5, "cooler, fridge, fans, lights, TV, and one heavy appliance for a short time"),
    Stage(3, 1.0, "cooler, fridge, fans, lights and TV"),
    Stage(4, 0.5, "fridge, fans, lights, TV and phone charging"),
]
ESSENTIAL_FLOOR_KW: float = 0.45   # the platform never sets a limit below this [blueprint]
NORMAL_THRESHOLD_KW: float = 99.0  # sanctioned-load limit outside events (effectively no limit) [assumption]


# ---------------------------------------------------------------------------
# Smart-meter load-limit logic
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class MeterSettings:
    """
    [source] TP Central Odisha single-phase smart meter specification:
    disconnect after 1 minute over the limit, reconnect after 5 minutes,
    lock out for 30 minutes on the fourth trip. Relay rated >= 3,000 operations.
    These are the three settings Feeder Guardian tunes (upgrade 3).
    """
    persist_min: int = 1           # minutes over the limit before the relay opens
    reconnect_min: int = 5         # minutes off before an automatic reconnect
    max_auto_reconnects: int = 3   # automatic reconnects before lockout
    lockout_min: int = 30          # lockout length after the 4th trip
    lockout_to_window_end: bool = False  # Feeder Guardian option: lockout lasts until the stage ends
    reset_after_min: int = 30      # minutes under the limit that reset the trip count [assumption]
    relay_rating_ops: int = 3000   # [source] relay endurance


SPEC_METER = MeterSettings()
# The setting we propose after the proof engine: fewer nuisance trips, less wear.
TUNED_METER = MeterSettings(persist_min=3, reconnect_min=5, max_auto_reconnects=3,
                            lockout_min=30, lockout_to_window_end=True)


# ---------------------------------------------------------------------------
# Household behaviour during a stage  [assumption - check with the survey]
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Behaviour:
    compliance_share: float = 0.85     # households that follow the stage
    learn_after_trip: float = 0.6      # chance a non-compliant home complies after its first trip
    adapt_after_trip: float = 0.9      # chance a home that follows the stage but still trips switches one more thing off
    perception_sigma: float = 0.15     # how wrong households are about appliance wattage (log-normal sigma)
    clpu_minutes: int = 20             # cold-load pickup: thermostatic loads run flat out after a long off-spell


BEHAVIOUR = Behaviour()


# ---------------------------------------------------------------------------
# Event timing
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class EventTiming:
    pre_min: int = 30          # simulated minutes before the window (gives the pre-event peak)
    window_min: int = 120      # the shortfall window
    post_min: int = 90         # simulated minutes after (restart peak); must cover max hold + soft landing
    stagger_min: int = 30      # staggered release spread (tuned with the proof engine)
    block_min: int = 15        # grid scheduling block used for target delivery


TIMING = EventTiming()


# ---------------------------------------------------------------------------
# Optimiser
# ---------------------------------------------------------------------------
SAFETY_MARGIN: float = 0.10    # plan 10% more reduction than the forecast gap [assumption]


# ---------------------------------------------------------------------------
# Low-voltage network (detailed transformer area)  [assumption, typical values]
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class NetworkParams:
    dt_kva: float = 200.0                # same size as the feeder B DTs
    v_phase_nominal: float = 240.0       # LT nominal phase voltage
    v_phase_noload: float = 250.0        # DT secondary no-load (433 V line)
    dt_r_pu: float = 0.0137              # 200 kVA DT: load loss ~2.7 kW
    dt_z_pu: float = 0.045               # IS 1180 typical %Z
    line_r_ohm_km: float = 0.55          # phase conductor, ~50 mm2 ACSR ("Rabbit")
    line_x_ohm_km: float = 0.30
    neutral_r_ohm_km: float = 0.91       # smaller neutral conductor, ~30 mm2 ("Weasel")
    neutral_x_ohm_km: float = 0.30
    service_r_ohm_km: float = 3.08       # 10 mm2 Al service cable
    service_len_km: float = 0.02
    span_km: float = 0.035               # pole spacing
    branches: int = 4
    poles_per_branch: int = 8
    homes: int = 157
    v_upper_pu: float = 1.06             # voltage limits - confirm with your state supply code
    v_lower_pu: float = 0.94
    meter_noise_v: float = 0.25          # meter voltage reading noise (V, 1 sigma)
    meter_resolution_v: float = 0.1
    upstream_sigma_pu: float = 0.006     # random 11 kV voltage movement
    non_swappable_share: float = 0.10    # homes on single-phase spurs that cannot change phase
    # Share of homes on R, Y, B: gives the 1.4 / 0.9 / 0.7 imbalance used in the blueprint.
    phase_bias: Tuple[float, float, float] = (0.467, 0.300, 0.233)
    days_default: int = 14               # days of 30-minute data for phase identification
    seed: int = 7


NETWORK = NetworkParams()


# ---------------------------------------------------------------------------
# Money and carbon
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Economics:
    platform_inr_per_conn_year: float = 20.0      # [blueprint]
    mitra_inr_per_conn_month: float = 2.0         # [blueprint]
    rebate_inr_per_kwh: float = 3.0               # [blueprint]
    events_per_year: int = 30                     # [blueprint]
    dt_failure_cost_inr: float = 250_000          # [source] Rs 2-3 lakh per failure (Gujarat analysis)
    energy_cost_inr_per_kwh: float = 6.0          # [assumption]
    evening_price_inr_per_kwh: float = 8.10       # [source] IEX DAM 18-23 h avg, June 2026 (EarthSync)
    solar_price_inr_per_kwh: float = 1.63         # [source] IEX DAM 08-16 h avg, June 2026
    bess_inr_per_mw_month: float = 197_000        # [source] SJVN 2-h BESS tender, Feb 2026
    emission_factor_t_per_mwh: float = 0.710      # [source] CEA CO2 database v21, FY 2024-25


ECON = Economics()

# Transformer thermal model (IEEE C57.91 clause 7, typical ONAN values) [assumption]
THERMAL = dict(
    top_oil_rise_rated=55.0,      # deg C
    hotspot_gradient_rated=25.0,  # deg C (hot-spot rise 80 C at rated load)
    loss_ratio_R=4.5,             # load loss / no-load loss
    n=0.8,
    m=0.8,
    tau_top_oil_min=180.0,        # top-oil time constant, ONAN distribution transformer [assumption: IEEE C57.91 typical]
    tau_winding_min=7.0,          # winding (hot-spot) time constant [assumption]
)
