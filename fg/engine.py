"""
The event engine: one evening shortfall, simulated minute by minute, under
three ways of handling it:

  lifeline       Feeder Guardian: one fair limit as Lifeline stages, enforced
                 by each home's own meter, with staggered release
  rotation       today: DTs switched off in even rotation
  poorest_first  today: high-loss (usually low-income) circuits switched off first

All three see the same homes, the same appliances and the same random draws,
so the comparison is like for like.

Timeline of one event (minutes):
  [0, pre)            normal evening, gives the pre-event peak
  [pre, pre+window)   the shortfall window
  [pre+window, end)   release and restart (cold-load pickup)
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, Optional, Sequence

import numpy as np

from fg import config as C
from fg.baselines import RotationState, new_rotation_state, shed_schedule
from fg.platform.ledger import Ledger
from fg.platform.optimiser import STAGE_LIMITS, Plan, ResponseModel, plan_event
from fg.world.district import District
from fg.world.loads import G_INDEX, GROUPS, SHIFTABLE, THERMOSTATIC, simulate_groups
from fg.world.meters import MeterBank

TH_IDX = np.array([G_INDEX[g] for g in THERMOSTATIC])
SHORT = G_INDEX["short"]
LOW = C.CLASSES.index("low")
MODE_SALT = {"lifeline": 11, "rotation": 23, "poorest_first": 37}   # fixed, so runs repeat exactly
# per-home, per-minute state in a trace (run_event(..., trace=True))
TRACE_STATES = {0: "normal supply", 1: "under a Lifeline limit", 2: "own meter tripped (reconnects in 5 min)",
                3: "own meter locked out", 4: "switched off by the utility"}


@dataclass(frozen=True)
class Event:
    shortfall: float = 0.20               # share of forecast demand that cannot be supplied
    window_min: int = 120
    temp_c: float = C.REFERENCE_TEMP_C
    compliance_share: float = C.BEHAVIOUR.compliance_share
    seed: int = 1
    shift_participation: float = 0.0      # share of homes with a pump/washer that ran it in Sun Hours instead
    store_kw: float = 0.0                 # shared batteries discharging during the window
    forecast_error_sigma: float = 0.03    # day-ahead demand forecast error (1 sigma)


@dataclass(frozen=True)
class Settings:
    meter: C.MeterSettings = C.SPEC_METER
    behaviour: C.Behaviour = C.BEHAVIOUR
    timing: C.EventTiming = C.TIMING
    stagger_min: int = C.TIMING.stagger_min
    plan_mode: str = "stages"             # "stages" or "continuous"
    margin: float = C.SAFETY_MARGIN
    slot_min: int = 30                    # rotation slot length for the baselines
    apply_fix: bool = True                # Feeder Guardian rebalances phases first (merit order: Fix before Share)
    soft_landing_min: int = 20            # after the window, limited homes step to a looser limit for this long
    soft_limit_kw: float = 3.0            # the looser limit used during the soft landing (tuned)
    soft_exit_stagger_min: int = 30       # the soft landing ends at a different minute on each DT (0-30 min later);
                                          # without it the restart peak in the worst event was +6.5%, with it +2%
    feedback: bool = True                 # watch-and-adjust: SCADA load checked every few minutes, stages moved
    feedback_every_min: int = 5           # how often the control room re-checks the substation load
    feedback_aim: float = 0.985           # aim this far under the limit when tightening
    feedback_loosen_below: float = 0.95   # loosen only when the load sits this far under the limit
    feedback_max_changes_per_dt: int = 2  # matches the head-end rate limit (schedule + 2 changes + 1 spare)
    closed_loop_release: bool = False     # option: release DTs only while the load stays under schedule (tested: the
                                          # staggered two-step release below gave lower restart peaks, so it is off)
    release_aim: float = 0.99             # release while the load is under this share of the scheduled load
    release_rebound: float = 1.3          # expected rebound of a DT on release, as a multiple of its stage reduction
    max_hold_min: int = 40                # no DT is held more than this long after the window (fairness bound)


def allowed_groups(perceived: np.ndarray, limit: np.ndarray) -> np.ndarray:
    """
    What a household that follows the stage keeps on: groups in priority order,
    as long as the wattage it *believes* they draw fits under the limit.
    'core' always stays on. Returns (G, N) bool.
    """
    G, N = perceived.shape
    allowed = np.ones((G, N), dtype=bool)
    cum = perceived[0].copy()
    for g in range(1, G):
        fits = cum + perceived[g] <= limit + 1e-9
        allowed[g] = fits | (perceived[g] <= 0)
        cum += np.where(fits, perceived[g], 0.0)
    return allowed


def _dt_over_minutes(U_win: np.ndarray, d: District, phases: np.ndarray) -> int:
    """DT-minutes in which a DT phase is above its limit, for a (N, minutes) demand matrix."""
    D = d.n_dt
    idx = d.dt * 3 + phases
    over = 0
    lim = d.dt_phase_limit_kw()
    for t in range(U_win.shape[1]):
        ph = np.bincount(idx, weights=U_win[:, t], minlength=D * 3).reshape(D, 3)
        over += int((ph.max(axis=1) > lim).sum())
    return over


def _blocks_ok(load: np.ndarray, limit_kw: float, block: int, tol: float = 0.01) -> float:
    k = len(load) // block
    if k == 0:
        return float(load.mean() <= limit_kw * (1 + tol))
    means = load[:k * block].reshape(k, block).mean(axis=1)
    return float((means <= limit_kw * (1 + tol)).mean())


def _worst_block(load: np.ndarray, limit_kw: float, block: int) -> float:
    k = len(load) // block
    if k == 0 or limit_kw <= 0:
        return float(load.mean() / max(limit_kw, 1e-9))
    return float(load[:k * block].reshape(k, block).mean(axis=1).max() / limit_kw)


def _block_max(x: np.ndarray, block: int) -> float:
    k = len(x) // block
    if k == 0:
        return float(x.mean())
    return float(x[:k * block].reshape(k, block).mean(axis=1).max())


def _movavg_max(x: np.ndarray, w: int) -> float:
    if len(x) < w:
        return float(x.mean())
    c = np.convolve(x, np.ones(w) / w, mode="valid")
    return float(c.max())


class FeedbackController:
    """
    Watch and adjust (closed loop on the substation meter).

    The day-ahead plan is built on a forecast, and a forecast is never exact.
    The supply limit itself is known in real time (the allocation from the
    state load despatch centre), and the substation's own meters (SCADA) show
    the district load every minute. So every few minutes the control room
    compares the two:

      over the aim      -> move the next DTs one stage tighter until the expected extra
                           reduction covers the excess with some room. Order: lowest
                           stage first (keeps one even limit), then least burdened,
                           then biggest expected effect
      well under, twice -> loosen DTs one stage (tightest first, then most burdened),
                           using only half of the headroom, so homes are not limited
                           more than needed
    At most feedback_max_changes_per_dt changes per DT per event (head-end rate limit).

    Each change is a new emergency threshold written to the DT's meter group
    (one head-end command, see fg/platform/headend.py). Households that follow
    the stage get a message and adjust; others are handled by their meter.
    No changes in the last few minutes of the window.
    """

    def __init__(self, d: District, dt_stage: np.ndarray, red_dt: np.ndarray, burden: np.ndarray,
                 limit_kw: float, store_kw: float, pre: int, window: int, settings: "Settings",
                 perceived: np.ndarray, schedule_kw: Optional[np.ndarray] = None,
                 open_loop_release_dt: Optional[np.ndarray] = None):
        self.d, self.red_dt, self.burden = d, red_dt, burden
        self.stage = dt_stage.copy()
        self.limit_kw, self.store_kw = limit_kw, store_kw
        self.pre, self.window = pre, window
        self.every = settings.feedback_every_min
        self.aim, self.loosen_below = settings.feedback_aim, settings.feedback_loosen_below
        self.soft_limit_kw = settings.soft_limit_kw
        self.perceived = perceived
        self.S = red_dt.shape[0] - 1
        self.under_checks = 0
        self.changes = np.zeros(d.n_dt, dtype=int)      # head-end allows a few commands per DT per hour
        self.max_changes = settings.feedback_max_changes_per_dt
        self.log = []                       # (minute into window, action, DTs changed, load/limit)
        self.ever_limited = np.zeros(d.n, dtype=bool)
        # release after the window
        self.closed_release = bool(settings.closed_loop_release and schedule_kw is not None)
        self.schedule_kw = schedule_kw
        self.release_aim, self.rebound = settings.release_aim, settings.release_rebound
        self.max_hold = settings.max_hold_min
        end = pre + window
        if self.closed_release:
            self.release_dt = np.full(d.n_dt, 10 ** 9, dtype=np.int64)
        else:
            self.release_dt = (open_loop_release_dt if open_loop_release_dt is not None
                               else np.full(d.n_dt, end)).astype(np.int64)
        self.release_log = []

    def release(self) -> np.ndarray:
        """Minute each connection's stage is lifted (per connection)."""
        return self.release_dt[self.d.dt]

    def release_step(self, t: int, load: np.ndarray) -> None:
        """
        Closed-loop release, run every minute after the window: lift stages DT by DT
        (most burdened first) while the substation load, plus the rebound expected
        from the next DT, stays under the scheduled (day-ahead forecast) load.
        Anything still held at max_hold_min is released regardless.
        """
        end = self.pre + self.window
        if not self.closed_release or t < end - 1:
            return
        waiting = np.flatnonzero((self.release_dt > t + 1) & (self.stage > 0))
        if waiting.size == 0:
            return
        if t + 1 >= end + self.max_hold:
            self.release_dt[waiting] = t + 1
            self.release_log.append({"minute_after": t + 1 - end, "dts": int(waiting.size), "forced": True})
            return
        sched = self.schedule_kw[min(t + 1, len(self.schedule_kw) - 1)]
        room = self.release_aim * sched - float(load[t])
        if room <= 0:
            return
        reb = self.rebound * self.red_dt[self.stage[waiting], waiting]
        order = np.lexsort((reb, -self.burden[waiting]))
        took = 0
        for i in order:
            if reb[i] > room:
                continue
            self.release_dt[waiting[i]] = t + 1
            room -= reb[i]
            took += 1
        if took:
            self.release_log.append({"minute_after": t + 1 - end, "dts": took, "forced": False})

    def arrays(self):
        """Per-connection limits and what compliant homes keep on, for the current stages."""
        from fg.platform.optimiser import STAGE_LIMITS
        d = self.d
        limits = np.where(d.critical, C.NORMAL_THRESHOLD_KW, STAGE_LIMITS[self.stage][d.dt])
        self.ever_limited |= limits < C.NORMAL_THRESHOLD_KW
        allowed_c = allowed_groups(self.perceived, limits)
        soft = np.maximum(limits, self.soft_limit_kw)
        return limits, allowed_c, soft, allowed_groups(self.perceived, soft)

    def step(self, t: int, load: np.ndarray):
        if t >= self.pre + self.window - 1:
            self.release_step(t, load)
            return None
        k = t - self.pre + 1                               # minutes of the window completed
        if k < self.every or k % self.every or k > self.window - self.every:
            return None
        avg = float(load[t - self.every + 1:t + 1].mean()) - self.store_kw
        ratio = avg / self.limit_kw
        changed = []
        if ratio > self.aim:
            self.under_checks = 0
            need = (avg - self.aim * self.limit_kw) * 1.25
            cand = np.flatnonzero((self.stage < self.S) & (self.changes < self.max_changes))
            gain = self.red_dt[np.minimum(self.stage[cand] + 1, self.S), cand] - self.red_dt[self.stage[cand], cand]
            ok = gain > 0.5
            cand, gain = cand[ok], gain[ok]
            # keep the limit as even as possible: lowest stage first, then least burdened, then biggest effect
            for i in np.lexsort((-gain, self.burden[cand], self.stage[cand])):
                if need <= 0:
                    break
                j = cand[i]
                self.stage[j] += 1
                self.changes[j] += 1
                need -= gain[i]
                changed.append(int(j))
            action = "tighten"
        elif ratio < self.loosen_below:
            self.under_checks += 1
            if self.under_checks < 2:
                return None
            room = (self.aim * self.limit_kw - avg) * 0.5
            cand = np.flatnonzero((self.stage > 0) & (self.changes < self.max_changes))
            loss = self.red_dt[self.stage[cand], cand] - self.red_dt[self.stage[cand] - 1, cand]
            # tightest stage first, then most burdened, then smallest loss of reduction
            for i in np.lexsort((loss, -self.burden[cand], -self.stage[cand])):
                if loss[i] > room:
                    continue
                j = cand[i]
                self.stage[j] -= 1
                self.changes[j] += 1
                room -= loss[i]
                changed.append(int(j))
            self.under_checks = 0
            action = "loosen"
        else:
            self.under_checks = 0
            return None
        if not changed:
            return None
        self.log.append({"minute": k, "action": action, "dts": len(changed), "load_vs_limit": round(ratio, 3)})
        return self.arrays()


def _simulate(Gt: np.ndarray, d: District, rated: np.ndarray, settings: Settings, pre: int, window: int,
              limits: Optional[np.ndarray], release: Optional[np.ndarray],
              compliant0: Optional[np.ndarray], allowed_c: Optional[np.ndarray],
              shed: Optional[np.ndarray], rng: np.random.Generator, phases: Optional[np.ndarray] = None,
              soft_until: Optional[np.ndarray] = None, soft_limits: Optional[np.ndarray] = None,
              allowed_soft: Optional[np.ndarray] = None,
              controller: Optional[FeedbackController] = None,
              perceived: Optional[np.ndarray] = None, trace: bool = False) -> Dict:
    """
    Core minute loop shared by all modes.
    limits/release: stage limit per connection and the minute it is lifted (None = no meter limits)
    soft_until/soft_limits/allowed_soft: soft landing after release (looser limit for a while)
    shed: (window, D) DTs switched off by the utility (baselines, or last-resort fallback)
    phases: phase of each connection used for the DT overload check
    controller: watch-and-adjust loop; may change limits during the window
    perceived: (G, N) what households think each group draws; a home that follows the stage
               but still trips switches one more group off (edited in place)
    trace: also return every home's minute-by-minute demand, draw, limit and state (for the demo
           screens; about 40 MB per method, so leave it off in the Monte Carlo)
    """
    T, G, N = Gt.shape
    beh = settings.behaviour
    use_meters = limits is not None
    bank = MeterBank(N, settings.meter) if use_meters else None
    compliant = compliant0.copy() if compliant0 is not None else np.zeros(N, dtype=bool)
    learn_tried = np.zeros(N, dtype=bool)
    supp = np.zeros((len(TH_IDX), N), dtype=np.int32)
    boost = np.zeros((len(TH_IDX), N), dtype=np.int32)
    closed_prev = np.ones(N, dtype=bool)
    load = np.zeros(T)
    drawn_win = np.zeros(N)
    dark_min = np.zeros(N, dtype=np.int32)
    dark_count = np.zeros(window, dtype=np.int32)
    dt_ph = d.dt * 3 + (d.phase if phases is None else phases)
    D = d.n_dt
    ph_limit = d.dt_phase_limit_kw()
    dt_over_minutes = 0
    all_true = np.ones((G, N), dtype=bool)
    if trace:
        tr_demand = np.zeros((T, N), dtype=np.float32)
        tr_drawn = np.zeros((T, N), dtype=np.float32)
        tr_thr = np.full((T, N), C.NORMAL_THRESHOLD_KW, dtype=np.float32)
        tr_state = np.zeros((T, N), dtype=np.int8)     # see TRACE_STATES
    soft_len = None
    if controller is not None and soft_until is not None:
        soft_len = soft_until - release                       # soft landing length per connection
    for t in range(T):
        in_win = pre <= t < pre + window
        if controller is not None and t >= pre + window - 1:
            release = controller.release()
            if soft_len is not None:
                soft_until = release + soft_len
        if use_meters:
            limited = limits < C.NORMAL_THRESHOLD_KW
            stage_on = (t >= pre) & (t < release) & limited
            thr = np.where(stage_on, limits, C.NORMAL_THRESHOLD_KW)
            allowed = np.where(stage_on & compliant, allowed_c, all_true)
            active = stage_on
            if soft_until is not None:
                soft_on = (t >= release) & (t < soft_until) & limited
                if soft_on.any():
                    thr = np.where(soft_on, soft_limits, thr)
                    allowed = np.where(soft_on & compliant, allowed_soft, allowed)
                    active = stage_on | soft_on
        else:
            active = None
            allowed = all_true
        shed_now = np.zeros(N, dtype=bool)
        if shed is not None and in_win:
            shed_now = shed[t - pre][d.dt]
        supplied_prev = closed_prev & ~shed_now
        # cold-load pickup of thermostatic groups
        th_allowed = allowed[TH_IDX] & supplied_prev[None, :]
        owned = rated[TH_IDX] > 0
        resume = th_allowed & (supp > 0)
        boost = np.where(resume & (supp >= 5), np.minimum(supp, beh.clpu_minutes), boost)
        supp = np.where(resume, 0, supp)
        supp = np.where(owned & ~th_allowed, supp + 1, supp)
        demand_g = Gt[t] * allowed
        boosting = boost > 0
        if boosting.any():
            demand_g[TH_IDX] = np.where(boosting, rated[TH_IDX], demand_g[TH_IDX])
            boost = np.maximum(boost - 1, 0)
        demand = demand_g.sum(axis=0)
        if shed is not None and in_win:
            demand = np.where(shed_now, 0.0, demand)          # no supply on a DT the utility switched off
        if use_meters:
            # "lockout to the end of the stage" ends when the stage ends, not when the soft landing ends
            drawn = bank.step(demand, thr, stage_on)
            closed_prev = bank.closed.copy()
            # learning: a non-compliant home that has just been reconnected may start to comply
            rec = bank.just_reconnected & ~compliant & ~learn_tried & (limits < C.NORMAL_THRESHOLD_KW)
            if rec.any():
                learn_tried |= rec
                compliant |= rec & (rng.random(N) < beh.learn_after_trip)
            # adapting: a home that was trying to follow the stage but still tripped (it misjudged its
            # appliances) sees "OVER LIMIT" on the meter and keeps one more group off from now on
            if perceived is not None and beh.adapt_after_trip > 0:
                fix = bank.just_reconnected & compliant & active
                if fix.any():
                    fix &= rng.random(N) < beh.adapt_after_trip
                    idx = np.flatnonzero(fix)
                    if idx.size:
                        al = allowed_groups(perceived[:, idx], thr[idx])     # the limit in force now
                        on = al & (rated[:, idx] > 0)
                        on[0] = False                                   # core always stays on
                        g_off = (G - 1) - np.argmax(on[::-1], axis=0)   # lowest-priority group still on
                        has = on.any(axis=0)
                        perceived[g_off[has], idx[has]] = 99.0          # never fits again this event
                        allowed_c[:, idx] = allowed_groups(perceived[:, idx], limits[idx])
                        if allowed_soft is not None:
                            allowed_soft[:, idx] = allowed_groups(perceived[:, idx], soft_limits[idx])
        else:
            drawn = demand
        if shed is not None and in_win:
            drawn = np.where(shed_now, 0.0, drawn)
            dark_min += shed_now
            dark_count[t - pre] = int(shed_now.sum())
        load[t] = drawn.sum()
        if trace:
            tr_demand[t] = demand
            tr_drawn[t] = drawn
            st = np.zeros(N, dtype=np.int8)
            if use_meters:
                tr_thr[t] = thr
                st[active] = 1
                off = ~bank.supplied                          # no supply during this minute
                st[off] = 2
                st[off & (bank.in_lockout | bank.hold)] = 3
            if shed is not None and in_win:
                st[shed_now] = 4
            tr_state[t] = st
        if in_win:
            drawn_win += drawn
            ph = np.bincount(dt_ph, weights=drawn, minlength=D * 3).reshape(D, 3)
            dt_over_minutes += int((ph.max(axis=1) > ph_limit).sum())
        if controller is not None:
            upd = controller.step(t, load)
            if upd is not None:
                limits, allowed_c, soft_limits, allowed_soft = upd
    out = {"load": load, "drawn_kwh": drawn_win / 60.0, "dark_min": dark_min, "dark_count": dark_count,
           "dt_over_minutes": dt_over_minutes, "compliant_final": compliant}
    if trace:
        out["trace"] = {"demand": tr_demand, "drawn": tr_drawn, "limit": tr_thr, "state": tr_state}
    if use_meters:
        out.update(trips=bank.trips.copy(), ops=bank.ops.copy(), off_min=bank.off_minutes.copy())
    else:
        z = np.zeros(N, dtype=np.int32)
        out.update(trips=z, ops=z, off_min=z)
    return out


def _metrics(res: Dict, d: District, unconstrained_kwh: np.ndarray, pre: int, window: int,
             limit_kw: float, gap_kw: float, unconstrained_mean_kw: float, block: int,
             limited: Optional[np.ndarray] = None, compliant0: Optional[np.ndarray] = None) -> Dict:
    load = res["load"]
    win = load[pre:pre + window]
    post = load[pre + window:]
    pre_load = load[:pre]
    N = d.n
    dark_h = res["dark_min"] / 60.0
    off_h = res["off_min"] / 60.0
    curtailed = np.maximum(0.0, unconstrained_kwh - res["drawn_kwh"])
    tot_curt = curtailed.sum()
    m = {
        "gap_kw": gap_kw, "limit_kw": limit_kw, "unconstrained_mean_kw": unconstrained_mean_kw,
        "window_mean_kw": float(win.mean()),
        "delivered_vs_gap": float((unconstrained_mean_kw - win.mean()) / gap_kw) if gap_kw > 0 else 0.0,
        "target_delivery_blocks": _blocks_ok(win, limit_kw, block),
        "window_load_vs_limit": float(win.mean() / limit_kw) if limit_kw > 0 else 0.0,
        "worst_block_vs_limit": _worst_block(win, limit_kw, block),
        "connections_dark_max": int(res["dark_count"].max()) if window else 0,
        "connections_dark_mean": float(res["dark_count"].mean()) if window else 0.0,
        "dark_conn_hours": float(dark_h.sum()),
        "self_off_conn_hours": float(off_h.sum()),
        "essential_hours_lost": float(dark_h.sum() + off_h.sum()),
        "restart_peak_ratio": float(post.max() / pre_load.max()) if len(post) else 1.0,
        "restart_peak_ratio_5min": _movavg_max(post, 5) / _movavg_max(pre_load, 5) if len(post) else 1.0,
        "dt_over_dt_minutes": int(res["dt_over_minutes"]),
        "curtailed_kwh": float(tot_curt),
        "trips_total": int(res["trips"].sum()),
        "relay_ops_mean": float(res["ops"].mean()),
        "relay_ops_max": int(res["ops"].max()),
    }
    if dark_h.sum() > 0:
        m["low_income_share_of_dark"] = float(dark_h[d.cls == LOW].sum() / dark_h.sum())
    else:
        m["low_income_share_of_dark"] = 0.0
    feeder_dark = {}
    for f, spec in enumerate(d.feeder_specs):
        feeder_dark[spec.feeder_id] = float(dark_h[d.feeder == f].sum())
    m["dark_conn_hours_by_feeder"] = feeder_dark
    changed = (curtailed > 0.05 * np.maximum(unconstrained_kwh, 1e-9)) & (curtailed > 0.02)
    m["homes_changed_share_by_class"] = {c: float(changed[d.cls_names == c].mean()) for c in C.CLASSES}
    m["homes_affected_share_by_feeder"] = {
        spec.feeder_id: float((changed | (res["dark_min"] > 0))[d.feeder == f].mean())
        for f, spec in enumerate(d.feeder_specs)}
    if tot_curt > 0:
        m["curtailed_share_by_class"] = {c: float(curtailed[d.cls_names == c].sum() / tot_curt) for c in C.CLASSES}
        top = d.d_hat >= np.quantile(d.d_hat, 0.8)
        m["curtailed_share_top_fifth"] = float(curtailed[top].sum() / tot_curt)
    if limited is not None and compliant0 is not None:
        lim_comp = limited & compliant0
        lim_non = limited & ~compliant0
        m["limited_connections"] = int(limited.sum())
        m["nuisance_trip_share"] = float((res["trips"][lim_comp] > 0).mean()) if lim_comp.any() else 0.0
        m["noncompliant_tripped_share"] = float((res["trips"][lim_non] > 0).mean()) if lim_non.any() else 0.0
        m["essential_hours_lost_compliant"] = float(off_h[lim_comp].sum())
        m["essential_hours_lost_noncompliant"] = float(off_h[lim_non].sum())
    return m


def run_event(d: District, ev: Event, response: ResponseModel, settings: Settings = Settings(),
              modes: Sequence[str] = ("lifeline", "rotation", "poorest_first"),
              ledger: Optional[Ledger] = None, rotation: Optional[RotationState] = None,
              dt_stage_override: Optional[np.ndarray] = None, record: bool = False,
              keep_arrays: bool = False, trace: bool = False) -> Dict[str, Dict]:
    """
    Simulate one shortfall evening under each mode.
    ledger / rotation: carry fairness and rotation state across events in a summer.
    dt_stage_override: force a stage per DT (calibration and what-if runs).
    record: include minute-by-minute load series (for charts).
    keep_arrays: include per-connection relay operations and off-minutes (numpy, not JSON).
    trace: include every home's minute-by-minute record under "_trace" (numpy; see fg/demo.py).
    """
    tm = settings.timing
    pre, W, post = tm.pre_min, ev.window_min, tm.post_min
    T = pre + W + post
    rng = np.random.default_rng(ev.seed)
    G, G_shift = simulate_groups(d.inventory, T, ev.temp_c, rng, return_shiftable=True)
    U = G.sum(axis=0)                                    # (N, T) unconstrained demand
    unconstrained_kwh = U[:, pre:pre + W].sum(axis=1) / 60.0
    unconstrained_mean = float(U[:, pre:pre + W].sum(axis=0).mean())
    forecast = unconstrained_mean * (1.0 + ev.forecast_error_sigma * rng.standard_normal())
    gap = ev.shortfall * forecast
    limit_kw = forecast - gap
    demand_scale = forecast / d.d_hat.sum()
    rated = d.rated
    results: Dict[str, Dict] = {}
    if rotation is None:
        rotation = new_rotation_state(d.n_dt, rng)
    dt_load = np.bincount(d.dt, weights=d.d_hat * demand_scale, minlength=d.n_dt)
    loss_rank = [s.loss_rank for s in d.feeder_specs]
    # reference: what the evening would look like with no event at all
    u_load = U.sum(axis=0)
    ref = {"restart_peak_ratio_no_event": float(u_load[pre + W:].max() / u_load[:pre].max()),
           "dt_over_dt_minutes_no_event": _dt_over_minutes(U[:, pre:pre + W], d, d.phase),
           "dt_over_dt_minutes_no_event_after_fix": _dt_over_minutes(U[:, pre:pre + W], d, d.phase_fixed)}

    for mode in modes:
        mrng = np.random.default_rng(ev.seed * 1000 + MODE_SALT[mode])
        if mode == "lifeline":
            Gm = G.copy()
            shift_kw = 0.0
            if ev.shift_participation > 0:
                has_shift = G_shift.sum(axis=1) > 0
                part = has_shift & (mrng.random(d.n) < ev.shift_participation)
                Gm[SHORT] -= G_shift * part[:, None]
                shift_kw = float((G_shift[part][:, pre:pre + W]).sum(axis=0).mean())
            burden = ledger.dt_burden(d.n_dt) if ledger is not None else None
            ph_life = d.phase_fixed if settings.apply_fix else d.phase
            plan = plan_event(d.d_hat, d.dt, ph_life, d.critical, d.dt_phase_limit_kw(), gap, response,
                              dt_burden=burden, shift_kw=shift_kw, store_kw=ev.store_kw,
                              margin=settings.margin, demand_scale=demand_scale, mode=settings.plan_mode)
            if dt_stage_override is not None:
                plan.dt_stage = np.asarray(dt_stage_override, dtype=int)
                plan.fallback_kw = 0.0
            lim_dt = plan.dt_limit_kw()
            limits = np.where(d.critical, C.NORMAL_THRESHOLD_KW, lim_dt[d.dt])
            rel_dt = pre + W + mrng.integers(0, max(1, settings.stagger_min + 1), d.n_dt)
            release = rel_dt[d.dt]
            compliant0 = (mrng.random(d.n) < ev.compliance_share) & ~d.critical
            perceived = rated * mrng.lognormal(0.0, settings.behaviour.perception_sigma, rated.shape)
            allowed_c = allowed_groups(perceived, limits)
            controller = None
            if (settings.feedback or settings.closed_loop_release) and settings.plan_mode == "stages" \
                    and dt_stage_override is None:
                resp = response.predict(d.d_hat) * demand_scale
                resp[:, d.critical] = 0.0
                red_dt = np.stack([np.bincount(d.dt, weights=resp[s], minlength=d.n_dt)
                                   for s in range(resp.shape[0])])
                schedule = u_load * (forecast / unconstrained_mean)       # day-ahead schedule, same forecast error
                fb_settings = settings if settings.feedback else replace(settings, feedback_every_min=10 ** 6)
                controller = FeedbackController(d, plan.dt_stage, red_dt,
                                                burden if burden is not None else np.zeros(d.n_dt),
                                                limit_kw, ev.store_kw, pre, W, fb_settings, perceived,
                                                schedule_kw=schedule, open_loop_release_dt=rel_dt)
                controller.ever_limited |= limits < C.NORMAL_THRESHOLD_KW
            shed = None
            if plan.fallback_kw > 0:
                st = RotationState(order=np.argsort(burden if burden is not None else np.zeros(d.n_dt)))
                shed = shed_schedule(dt_load, d.dt_feeder, loss_rank, plan.fallback_kw, W,
                                     settings.slot_min, st, "even")
            soft_until = soft_limits = allowed_soft = None
            if settings.soft_landing_min > 0:
                soft_extra = mrng.integers(0, settings.soft_exit_stagger_min + 1, d.n_dt)[d.dt] \
                    if settings.soft_exit_stagger_min > 0 else 0
                soft_until = release + settings.soft_landing_min + soft_extra
                soft_limits = np.maximum(limits, settings.soft_limit_kw)
                allowed_soft = allowed_groups(perceived, soft_limits)
            Gt = np.ascontiguousarray(Gm.transpose(2, 0, 1))
            res = _simulate(Gt, d, rated, settings, pre, W, limits, release, compliant0, allowed_c, shed, mrng,
                            phases=ph_life, soft_until=soft_until, soft_limits=soft_limits,
                            allowed_soft=allowed_soft, controller=controller, perceived=perceived,
                            trace=trace)
            res["load"] -= np.where((np.arange(T) >= pre) & (np.arange(T) < pre + W), ev.store_kw, 0.0)
            limited = controller.ever_limited if controller is not None else (limits < C.NORMAL_THRESHOLD_KW)
            m = _metrics(res, d, unconstrained_kwh, pre, W, limit_kw, gap, unconstrained_mean,
                         tm.block_min, limited, compliant0)
            m["plan"] = plan.summary()
            if soft_until is not None:
                m["release_complete_min_after_window"] = int(soft_until[limited].max() - (pre + W)) \
                    if limited.any() else 0
            if controller is not None:
                m["feedback_actions"] = controller.log
                m["release_log"] = controller.release_log
                rel = controller.release_dt[controller.release_dt < 10 ** 9]
                m["last_release_min_after_window"] = int(rel.max() - (pre + W)) if rel.size else 0
                m["dts_per_stage_final"] = {f"stage_{k}": int((controller.stage == k).sum())
                                            for k in range(len(STAGE_LIMITS))}
            if ledger is not None:
                led = ledger.record_event(unconstrained_kwh, res["drawn_kwh"], limited, W / 60.0,
                                          res["trips"], res["off_min"])
                m["ledger"] = led
        else:
            policy = "even" if mode == "rotation" else "poorest_first"
            shed = shed_schedule(dt_load, d.dt_feeder, loss_rank, gap, W, settings.slot_min, rotation, policy)
            Gt = np.ascontiguousarray(G.transpose(2, 0, 1))
            res = _simulate(Gt, d, rated, settings, pre, W, None, None, None, None, shed, mrng, trace=trace)
            m = _metrics(res, d, unconstrained_kwh, pre, W, limit_kw, gap, unconstrained_mean, tm.block_min)
        m.update(ref)
        post_l, post_u = res["load"][pre + W:], u_load[pre + W:]
        m["restart_excess_1min"] = float(post_l.max() / post_u.max() - 1.0)
        m["restart_excess_15min"] = float(_block_max(post_l, tm.block_min) / _block_max(post_u, tm.block_min) - 1.0)
        # the price of a gentle restart: energy still held back after the shortfall has ended
        held_post = float(np.maximum(0.0, post_u - post_l).sum() / 60.0)
        held_win = float(np.maximum(0.0, u_load[pre:pre + W] - res["load"][pre:pre + W]).sum() / 60.0)
        m["post_window_held_back_kwh"] = held_post
        m["post_window_held_back_vs_window"] = held_post / held_win if held_win > 0 else 0.0
        if keep_arrays:
            m["_ops"] = res["ops"]
            m["_off_min"] = res["off_min"]
            m["_dark_min"] = res["dark_min"]
        if trace:
            tr = res["trace"]
            tr["unconstrained"] = np.ascontiguousarray(U.T)              # (T, N) what each home would draw
            tr["pre"], tr["window"], tr["limit_kw"] = pre, W, limit_kw
            tr["load"], tr["no_event_load"] = res["load"].copy(), u_load.copy()
            tr["trips"], tr["ops"], tr["off_min"] = res["trips"], res["ops"], res["off_min"]
            if mode == "lifeline":
                tr["compliant_at_start"] = compliant0
                tr["compliant_at_end"] = res["compliant_final"]
                tr["dt_stage_planned"] = plan.dt_stage.copy()
                tr["dt_stage_final"] = controller.stage.copy() if controller is not None else plan.dt_stage.copy()
                tr["release_minute"] = release.copy()
                tr["soft_until_minute"] = None if soft_until is None else np.asarray(soft_until).copy()
                tr["forecast_kw"], tr["gap_kw"] = forecast, gap
                tr["demand_scale"] = demand_scale
            else:
                tr["shed"] = shed
            m["_trace"] = tr
        if record:
            m["load_series_kw"] = res["load"].round(1).tolist()
            m["no_event_series_kw"] = u_load.round(1).tolist()
        results[mode] = m
    return results


# ---------------------------------------------------------------------------
# Learning the stage response (what each stage really saves)
# ---------------------------------------------------------------------------
def calibrate_response(d: District, seeds: Sequence[int] = (101, 102), bins: int = 24,
                       settings: Settings = Settings(), temp_c: float = C.REFERENCE_TEMP_C) -> ResponseModel:
    """
    Run each stage on every DT for a few evenings and record, per connection,
    how much its window-average demand fell. Average by usual-demand bin.
    In a real deployment the same table is learned from past events.
    """
    edges = np.unique(np.quantile(d.d_hat, np.linspace(0, 1, bins + 1)))
    edges[0], edges[-1] = 0.0, max(edges[-1] * 1.5, 50.0)
    B = len(edges) - 1
    b = np.clip(np.searchsorted(edges, d.d_hat, side="right") - 1, 0, B - 1)
    S = len(STAGE_LIMITS) - 1
    red = np.zeros((S + 1, B))
    for s in range(1, S + 1):
        acc = np.zeros(d.n)
        for seed in seeds:
            ev = Event(shortfall=0.0, seed=seed, temp_c=temp_c, forecast_error_sigma=0.0)
            acc += _per_connection_reduction(d, ev, s, settings)
        per_conn = acc / len(seeds)
        per_conn[d.critical] = 0.0
        sums = np.bincount(b, weights=per_conn, minlength=B)
        cnts = np.bincount(b, minlength=B)
        red[s] = sums / np.maximum(cnts, 1)
    return ResponseModel(edges, red)


def _per_connection_reduction(d: District, ev: Event, stage: int, settings: Settings) -> np.ndarray:
    """Unconstrained minus drawn window-average kW per connection, all DTs at one stage."""
    tm = settings.timing
    pre, W, post = tm.pre_min, ev.window_min, tm.post_min
    T = pre + W + post
    rng = np.random.default_rng(ev.seed)
    G, _ = simulate_groups(d.inventory, T, ev.temp_c, rng, return_shiftable=True)
    U = G.sum(axis=0)
    mrng = np.random.default_rng(ev.seed * 1000 + MODE_SALT["lifeline"])
    limits = np.where(d.critical, C.NORMAL_THRESHOLD_KW, STAGE_LIMITS[stage])
    release = np.full(d.n, pre + W)
    compliant0 = (mrng.random(d.n) < ev.compliance_share) & ~d.critical
    perceived = d.rated * mrng.lognormal(0.0, settings.behaviour.perception_sigma, d.rated.shape)
    allowed_c = allowed_groups(perceived, limits)
    Gt = np.ascontiguousarray(G.transpose(2, 0, 1))
    res = _simulate(Gt, d, d.rated, settings, pre, W, limits, release, compliant0, allowed_c, None, mrng,
                    perceived=perceived)
    return U[:, pre:pre + W].mean(axis=1) - res["drawn_kwh"] * 60.0 / W


def response_fingerprint(d: District, settings: Settings = Settings()) -> str:
    """
    A short id of everything the learned response depends on: the loads, the district,
    the stages, the meter, behaviour and timing settings. Change any of them in
    fg/config.py (or use the tuned meter) and a new response is learned automatically,
    instead of an old cached one being used by mistake.
    """
    import hashlib
    import fg.world.loads as L
    parts = [repr(C.TARGET_EVENING_KW), repr(C.REFERENCE_TEMP_C), repr(C.FEEDERS), repr(C.STAGES),
             repr(settings.meter), repr(settings.behaviour), repr(settings.timing), repr(L.CATALOGUE), repr(L.GROUPS),
             f"{d.n}:{float(d.d_hat.sum()):.4f}:{float(d.rated.sum()):.3f}"]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:10]


def response_cache_path(base: Path, d: District, settings: Settings = Settings()) -> Path:
    """results/response_model.json -> results/response_model_<fingerprint>.json"""
    base = Path(base)
    return base.with_name(f"{base.stem}_{response_fingerprint(d, settings)}{base.suffix}")


def default_response(d: District, cache: Optional[Path] = None, settings: Settings = Settings()) -> ResponseModel:
    """Load the learned response for these settings from cache, or learn it once (~10 s) and save it."""
    path = None if cache is None else response_cache_path(cache, d, settings)
    if path is not None and path.exists():
        return ResponseModel.load(path)
    rm = calibrate_response(d, settings=settings)
    if path is not None:
        rm.save(path)
    return rm
