"""
Household loads, built up appliance by appliance, minute by minute.

Why appliances and not averages: a meter trips on what a home draws in a
minute, not on its evening average. A home averaging 1.2 kW can still pass
1.5 kW for a few minutes when the iron and the AC compressor overlap. The
proof engine needs those minutes to count nuisance trips honestly.

Appliances are grouped. Groups are what a household switches off, in this
order, when asked to keep under a limit (first = most essential):

    core   lights, two fans, TV, phone charging
    fridge
    extra  more lights and fans, everything else in the home ("base")
    cooler air cooler
    ac1    first air-conditioner
    ac2    second air-conditioner
    short  iron, mixer, microwave, water pump, washing machine (one at a time)

Every figure here is an [assumption] to be calibrated against the CEEW
smart-meter data with fg/world/calibrate.py. The residual "base" load is set
so that each class averages exactly TARGET_EVENING_KW at REFERENCE_TEMP_C.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np

from fg import config as C

GROUPS = ("core", "fridge", "extra", "cooler", "ac1", "ac2", "short")
G_INDEX = {g: i for i, g in enumerate(GROUPS)}
THERMOSTATIC = ("fridge", "ac1", "ac2")     # groups that show cold-load pickup
EVENING_MIN = 120                            # usage probabilities refer to a 120-minute evening


@dataclass(frozen=True)
class Appliance:
    name: str
    group: str
    kind: str                                  # constant | spell | thermo | event
    kw: Dict[str, float]                       # rated kW by class
    own: Dict[str, float]                      # probability a connection owns it
    p_on: float = 1.0                          # spell: share of time on
    mean_on_min: float = 60.0                  # spell: average length of an on-spell
    period_min: float = 30.0                   # thermo: compressor cycle length
    duty_ref: Optional[float] = None           # thermo: duty at REFERENCE_TEMP_C (None = AC curve)
    use_prob: Dict[str, float] = field(default_factory=dict)  # event: chance of use per evening
    dur_min: float = 10.0                      # event: minutes of use
    inner_duty: float = 1.0                    # event: share of minutes drawing power (iron thermostat)
    kw_spread: float = 0.0                     # rating drawn uniformly in kw +/- spread
    count_lambda: Optional[Dict[str, float]] = None  # spell: Poisson count of identical units


def _c(low, mid, upper, shop):
    return {"low": low, "mid": mid, "upper": upper, "shop": shop}


CATALOGUE = (
    Appliance("lights", "core", "spell", _c(.06, .10, .15, .15), _c(1, 1, 1, 1), p_on=.97, mean_on_min=90),
    Appliance("fan1", "core", "spell", _c(.075, .075, .075, .075), _c(1, 1, 1, 1), p_on=.95, mean_on_min=90),
    Appliance("fan2", "core", "spell", _c(.075, .075, .075, .075), _c(.8, 1, 1, 1), p_on=.90, mean_on_min=60),
    Appliance("tv", "core", "spell", _c(.08, .10, .15, 0), _c(.85, .95, 1, 0), p_on=.70, mean_on_min=50),
    Appliance("phone", "core", "constant", _c(.02, .03, .05, .05), _c(1, 1, 1, 1)),
    Appliance("fridge", "fridge", "thermo", _c(.12, .15, .20, .30), _c(.5, .9, 1, .9), period_min=30, duty_ref=.40),
    Appliance("lights_extra", "extra", "spell", _c(0, .04, .10, .10), _c(0, 1, 1, 1), p_on=.80, mean_on_min=45),
    Appliance("fans_extra", "extra", "spell", _c(.075, .075, .075, 0), _c(1, 1, 1, 0), p_on=.85,
              mean_on_min=60, count_lambda=_c(.3, 1.2, 2.0, 0)),
    Appliance("cooler", "cooler", "spell", _c(.18, .18, .18, 0), _c(.35, .5, .3, 0), p_on=.85, mean_on_min=60),
    Appliance("ac1", "ac1", "thermo", _c(1.45, 1.45, 1.45, 1.45), _c(0, .35, 1, .25), period_min=20, kw_spread=.25),
    Appliance("ac2", "ac2", "thermo", _c(1.45, 1.45, 1.45, 1.45), _c(0, 0, .65, 0), period_min=20, kw_spread=.25),
    Appliance("iron", "short", "event", _c(1.0, 1.0, 1.0, 0), _c(1, 1, 1, 0), use_prob=_c(.08, .15, .20, 0),
              dur_min=15, inner_duty=.7),
    Appliance("mixer", "short", "event", _c(.5, .5, .5, 0), _c(1, 1, 1, 0), use_prob=_c(.30, .35, .30, 0), dur_min=3),
    Appliance("microwave", "short", "event", _c(1.2, 1.2, 1.2, 0), _c(1, 1, 1, 0), use_prob=_c(.05, .20, .40, 0),
              dur_min=6),
    Appliance("pump", "short", "event", _c(.75, .75, .75, 0), _c(1, 1, 1, 0), use_prob=_c(.10, .25, .30, 0),
              dur_min=15),
    Appliance("washer", "short", "event", _c(.5, .5, .5, 0), _c(1, 1, 1, 0), use_prob=_c(.02, .12, .15, 0),
              dur_min=40),
)
SHIFTABLE = ("pump", "washer")   # loads the Shift layer moves into Sun Hours


def ac_duty(temp_c: float) -> float:
    """Share of time an AC compressor runs. 0.8 at 38 C. [assumption]"""
    return float(np.clip(0.4 + 0.04 * (temp_c - 28.0), 0.3, 0.95))


def fridge_duty(temp_c: float, shop: bool = False) -> float:
    base = 0.35 + 0.005 * (temp_c - 28.0)
    return float(np.clip(base + (0.10 if shop else 0.0), 0.3, 0.7))


def expected_kw(app: Appliance, cls: str, temp_c: float) -> float:
    """Expected draw of one appliance over the evening, averaged over all connections of a class."""
    kw, own = app.kw[cls], app.own[cls]
    if kw == 0 or own == 0:
        return 0.0
    if app.count_lambda is not None:
        own = app.count_lambda[cls]           # expected number of units
    if app.kind == "constant":
        return own * kw
    if app.kind == "spell":
        return own * kw * app.p_on
    if app.kind == "thermo":
        duty = ac_duty(temp_c) if app.duty_ref is None else fridge_duty(temp_c, cls == "shop")
        return own * kw * duty
    if app.kind == "event":
        return own * kw * app.use_prob[cls] * app.dur_min / EVENING_MIN * app.inner_duty
    raise ValueError(app.kind)


def base_residual_kw(temp_c: float = C.REFERENCE_TEMP_C) -> Dict[str, float]:
    """The 'everything else' load that makes each class hit its target average."""
    out = {}
    for cls in C.CLASSES:
        modelled = sum(expected_kw(a, cls, temp_c) for a in CATALOGUE)
        resid = C.TARGET_EVENING_KW[cls] - modelled
        if resid < -1e-9:
            raise ValueError(f"Appliance model for '{cls}' exceeds its target by {-resid:.3f} kW; "
                             f"lower ownership or ratings in fg/world/loads.py")
        out[cls] = max(resid, 0.0)
    return out


# ---------------------------------------------------------------------------
# Inventory: which appliances each connection owns (fixed for the district)
# ---------------------------------------------------------------------------
@dataclass
class Inventory:
    """kW rating of every appliance in every connection (0 = not owned)."""
    kw: Dict[str, np.ndarray]          # appliance name -> (N,) rated kW
    base_kw: np.ndarray                # (N,) residual constant load
    cls_names: np.ndarray              # (N,) class name per connection

    def group_rated_kw(self) -> np.ndarray:
        """(G, N) rated kW per group: what a household thinks the group draws when on.
        For 'short' it is the largest short appliance (they are used one at a time)."""
        n = self.base_kw.shape[0]
        out = np.zeros((len(GROUPS), n), dtype=np.float32)
        for app in CATALOGUE:
            g = G_INDEX[app.group]
            if app.group == "short":
                out[g] = np.maximum(out[g], self.kw[app.name])
            else:
                out[g] += self.kw[app.name]
        out[G_INDEX["extra"]] += self.base_kw
        return out


def build_inventory(cls_names: np.ndarray, rng: np.random.Generator) -> Inventory:
    n = cls_names.shape[0]
    kw = {}
    for app in CATALOGUE:
        rated = np.array([app.kw[c] for c in cls_names], dtype=np.float32)
        own_p = np.array([app.own[c] for c in cls_names])
        owned = rng.random(n) < own_p
        if app.count_lambda is not None:
            lam = np.array([app.count_lambda[c] for c in cls_names])
            count = rng.poisson(lam)
            rated = rated * count
            owned = owned & (count > 0)
        if app.kw_spread:
            rated = rated + rng.uniform(-app.kw_spread, app.kw_spread, n).astype(np.float32)
        kw[app.name] = np.where(owned, rated, 0.0).astype(np.float32)
    resid = base_residual_kw()
    base = np.array([resid[c] for c in cls_names], dtype=np.float32)
    return Inventory(kw=kw, base_kw=base, cls_names=cls_names)


# ---------------------------------------------------------------------------
# Minute-level simulation
# ---------------------------------------------------------------------------
def _spells(n: int, minutes: int, p_on: float, mean_on: float, rng) -> np.ndarray:
    """Two-state Markov chain per connection: on-spells of mean length mean_on, on p_on of the time."""
    a = 1.0 / mean_on                          # on -> off per minute
    b = a * p_on / max(1e-9, 1.0 - p_on)       # off -> on per minute
    out = np.empty((n, minutes), dtype=bool)
    state = rng.random(n) < p_on
    u = rng.random((n, minutes))
    for t in range(minutes):
        state = np.where(state, u[:, t] >= a, u[:, t] < b)
        out[:, t] = state
    return out


def _thermo(n: int, minutes: int, period: float, duty: float, rng) -> np.ndarray:
    per = period * rng.uniform(0.8, 1.2, n)
    offset = rng.uniform(0, 1, n) * per
    t = np.arange(minutes)[None, :]
    phase = np.mod(t + offset[:, None], per[:, None])
    return phase < duty * per[:, None]


def _events(n: int, minutes: int, use_p: np.ndarray, dur: float, inner: float, rng) -> np.ndarray:
    p = np.clip(use_p * minutes / EVENING_MIN, 0, 1)
    used = rng.random(n) < p
    start = rng.integers(0, minutes, n)
    length = np.maximum(1, np.round(dur * rng.uniform(0.7, 1.3, n))).astype(int)
    t = np.arange(minutes)[None, :]
    on = used[:, None] & (t >= start[:, None]) & (t < (start + length)[:, None])
    if inner < 1.0:
        on &= rng.random((n, minutes)) < inner
    return on


def simulate_groups(inv: Inventory, minutes: int, temp_c: float, rng: np.random.Generator,
                    shift_mask: Optional[np.ndarray] = None, return_shiftable: bool = False):
    """
    Unconstrained demand of every group, every connection, every minute.

    Returns float32 array (G, N, T) in kW.
    shift_mask: (N,) True for homes that moved shiftable loads (pump, washer) to Sun Hours.
    return_shiftable: also return the (N, T) part of 'short' that is shiftable, so the
                      engine can remove it for homes that took part in Sun Hours.
    """
    n = inv.base_kw.shape[0]
    out = np.zeros((len(GROUPS), n, minutes), dtype=np.float32)
    shiftable = np.zeros((n, minutes), dtype=np.float32) if return_shiftable else None
    is_shop = inv.cls_names == "shop"
    for app in CATALOGUE:
        kw = inv.kw[app.name]
        has = kw > 0
        if not has.any():
            continue
        idx = np.flatnonzero(has)
        m = idx.shape[0]
        if app.kind == "constant":
            on = np.ones((m, minutes), dtype=bool)
        elif app.kind == "spell":
            on = _spells(m, minutes, app.p_on, app.mean_on_min, rng)
        elif app.kind == "thermo":
            if app.duty_ref is None:
                duty = np.full(m, ac_duty(temp_c))
            else:
                duty = np.where(is_shop[idx], fridge_duty(temp_c, True), fridge_duty(temp_c, False))
            on = np.zeros((m, minutes), dtype=bool)
            for d in np.unique(duty):
                sel = duty == d
                on[sel] = _thermo(int(sel.sum()), minutes, app.period_min, float(d), rng)
        else:  # event
            use_p = np.array([app.use_prob[c] for c in inv.cls_names[idx]])
            if shift_mask is not None and app.name in SHIFTABLE:
                use_p = np.where(shift_mask[idx], 0.0, use_p)
            on = _events(m, minutes, use_p, app.dur_min, app.inner_duty, rng)
        out[G_INDEX[app.group], idx, :] += on * kw[idx, None]
        if shiftable is not None and app.name in SHIFTABLE:
            shiftable[idx, :] += on * kw[idx, None]
    out[G_INDEX["extra"]] += inv.base_kw[:, None]
    if return_shiftable:
        return out, shiftable
    return out


# ---------------------------------------------------------------------------
# Day-long profiles at 30-minute resolution (for the detailed network area)
# ---------------------------------------------------------------------------
def _class_shape(cls: str) -> np.ndarray:
    """Typical 24-hour shape (48 half-hours), scaled so 19:00-21:00 averages the class target."""
    h = (np.arange(48) + 0.5) / 2.0
    night = 0.55 * np.exp(-((h - 2.0) / 3.0) ** 2) + 0.55 * np.exp(-((h - 25.0) / 3.0) ** 2)
    morning = 0.45 * np.exp(-((h - 7.5) / 1.5) ** 2)
    evening = 1.0 * np.exp(-((h - 20.5) / 2.2) ** 2)
    day = 0.25 + (0.25 if cls in ("upper", "shop") else 0.10) * np.exp(-((h - 14.0) / 3.0) ** 2)
    if cls == "shop":
        shape = 0.15 + 0.85 * ((h > 9) & (h < 22)) * (0.6 + 0.4 * np.exp(-((h - 20.0) / 2.5) ** 2))
    else:
        shape = day + morning + evening + night
    ev = shape[38:42].mean()                   # 19:00-21:00
    return shape / ev * C.TARGET_EVENING_KW[cls]


def daily_profiles(cls_names: np.ndarray, days: int, rng: np.random.Generator,
                   temps: Optional[np.ndarray] = None) -> np.ndarray:
    """
    (N, days*48) kW at 30-minute resolution: class shape x home scale x weather x noise,
    plus occasional heavy-appliance half-hours. Used for phase identification,
    rebalancing and the twin, where the 30-minute load survey is all the platform sees.
    """
    n = cls_names.shape[0]
    T = days * 48
    shapes = np.stack([_class_shape(c) for c in C.CLASSES])
    cls_idx = np.array([C.CLASSES.index(c) for c in cls_names])
    base = np.tile(shapes[cls_idx], (1, days))
    scale = rng.lognormal(0.0, 0.25, n)[:, None]
    if temps is None:
        temps = 36.0 + 3.0 * rng.standard_normal(days)
    weather = np.repeat(1.0 + 0.02 * (temps - C.REFERENCE_TEMP_C), 48)[None, :]
    noise = np.empty((n, T))
    e = rng.standard_normal((n, T)) * 0.18
    noise[:, 0] = e[:, 0]
    for t in range(1, T):
        noise[:, t] = 0.6 * noise[:, t - 1] + e[:, t]
    spikes = (rng.random((n, T)) < 0.03) * rng.uniform(0.2, 0.6, (n, T))
    prof = base * scale * weather * np.exp(noise - 0.5 * 0.18 ** 2 / (1 - 0.36)) + spikes
    return np.maximum(prof, 0.02)
