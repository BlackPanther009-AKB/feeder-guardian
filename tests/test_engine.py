"""The event engine: the claims the pitch rests on."""
import numpy as np
import pytest

from fg.engine import Event, Settings, allowed_groups, run_event
from fg.platform.optimiser import plan_event


@pytest.fixture(scope="module")
def event20(district, response):
    return run_event(district, Event(shortfall=0.20, seed=5), response)


def test_lifeline_keeps_everyone_connected(event20):
    assert event20["lifeline"]["connections_dark_max"] == 0
    assert event20["lifeline"]["plan"]["fallback_kw"] == 0


def test_lifeline_meets_limit_every_block(event20):
    L = event20["lifeline"]
    assert L["target_delivery_blocks"] == 1.0
    assert L["worst_block_vs_limit"] <= 1.01


def test_baselines_leave_homes_dark(event20):
    rot, poor = event20["rotation"], event20["poorest_first"]
    assert 1500 < rot["connections_dark_max"] < 2600
    assert poor["connections_dark_max"] > rot["connections_dark_max"]
    assert poor["low_income_share_of_dark"] > 0.7          # poorest-first falls on low-income homes


def test_low_income_homes_barely_change(event20):
    ch = event20["lifeline"]["homes_changed_share_by_class"]
    assert ch["low"] < 0.05
    assert ch["upper"] > ch["mid"] > ch["low"]


def test_restart_no_worse_than_rotation(event20):
    assert event20["lifeline"]["restart_excess_1min"] <= event20["rotation"]["restart_excess_1min"] + 0.005


def test_deep_shortfall_still_no_dark_homes(district, response):
    r = run_event(district, Event(shortfall=0.45, seed=8), response, modes=("lifeline",))["lifeline"]
    assert r["connections_dark_max"] == 0
    assert r["target_delivery_blocks"] >= 0.75


def test_same_seed_same_result(district, response):
    a = run_event(district, Event(shortfall=0.15, seed=3, window_min=60), response, modes=("lifeline",))
    b = run_event(district, Event(shortfall=0.15, seed=3, window_min=60), response, modes=("lifeline",))
    assert a["lifeline"]["window_mean_kw"] == b["lifeline"]["window_mean_kw"]


def test_compliant_household_never_plans_above_limit():
    perceived = np.array([[0.3, 0.3], [0.2, 0.2], [0.8, 0.1], [1.5, 0.0]])   # (G, N)
    allowed = allowed_groups(perceived, np.array([1.0, 1.0]))
    kept = (perceived * allowed).sum(axis=0)
    assert np.all(kept <= 1.0 + 1e-9)
    assert allowed[0].all()                              # core stays on


def test_plan_follows_merit_order(district, response):
    p = plan_event(district.d_hat, district.dt, district.phase_fixed, district.critical,
                   district.dt_phase_limit_kw(), gap_kw=1000.0, response=response,
                   shift_kw=200.0, store_kw=300.0)
    assert abs(p.target_kw - (1000 - 200 - 300) * 1.10) < 1e-6   # Shift and Store first, then Share (+10% margin)
    assert p.fallback_kw == 0


def test_rebalanced_phases_avoid_thermal_tightening(district, response):
    p = plan_event(district.d_hat, district.dt, district.phase_fixed, district.critical,
                   district.dt_phase_limit_kw(), gap_kw=0.2 * district.d_hat.sum(), response=response)
    assert len(p.thermal_tightened) == 0


def test_homes_that_trip_switch_something_off(district, response):
    from dataclasses import replace
    from fg import config as C
    ev = Event(shortfall=0.25, seed=12, window_min=90)
    lost = []
    for a in (0.0, 0.9):
        s = Settings(behaviour=replace(C.BEHAVIOUR, adapt_after_trip=a))
        lost.append(run_event(district, ev, response, s, modes=("lifeline",))["lifeline"]["essential_hours_lost_compliant"])
    assert lost[1] < lost[0]


def test_response_cache_is_per_setting(district):
    from fg import config as C
    from fg.engine import response_fingerprint
    assert response_fingerprint(district, Settings()) != response_fingerprint(district, Settings(meter=C.TUNED_METER))


def test_tuned_lockout_ends_with_the_stage(district, response):
    """With lockout-to-end, a locked-out home is back by the time its stage is lifted (not after the soft landing)."""
    from fg import config as C
    r = run_event(district, Event(shortfall=0.25, seed=4, window_min=60), response,
                  Settings(meter=C.TUNED_METER), modes=("lifeline",), trace=True)["lifeline"]["_trace"]
    st = r["state"]
    for i in np.flatnonzero((st == 3).any(axis=0)):
        rel = r["release_minute"][i]
        runs = np.flatnonzero(np.diff(np.r_[0, (st[:, i] == 3).astype(int), 0]))
        for start, end in zip(runs[::2], runs[1::2]):        # [start, end) minutes locked out
            if start < rel:                                   # began while the stage was on
                assert end <= rel
