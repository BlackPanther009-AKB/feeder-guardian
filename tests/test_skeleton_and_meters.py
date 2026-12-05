"""The blueprint's own numbers. If these change, the deck and the form must change too."""
from fg import config as C
from fg.config import MeterSettings
from fg.skeleton import skeleton
from fg.world.meters import MeterBank, worst_case_household
import numpy as np


def test_skeleton_matches_blueprint():
    s = skeleton(0.20)
    assert s["connections"] == 9450
    assert s["district_peak_kw"] == 10350.0
    assert abs(s["district_cap_kw"] - 1.62) < 0.01
    assert s["stage"] == 2
    assert s["even_rotation_dark"] == 1890
    assert s["poorest_first_dark"] == 3520
    # a per-feeder cap on the low-income feeder would fall below the essential floor
    assert s["feeders"]["C"]["per_feeder_cap_below_floor"]
    assert s["feeders"]["C"]["district_cap_reduction_kw"] == 0.0


def test_stage_table_coverage():
    cov = [r["covers_shortfall_up_to"] for r in skeleton()["stage_table"]]
    assert cov == sorted(cov)                      # tighter stage covers more
    assert abs(cov[1] - 0.217) < 0.005             # stage 2 covers about 22%
    assert skeleton()["max_shortfall_without_dark_homes"] > 0.5


def test_worst_case_household_tables():
    assert worst_case_household(C.SPEC_METER) == {"supply_min": 12, "trips": 12, "relay_ops": 24}
    assert worst_case_household(MeterSettings(lockout_to_window_end=True)) == {"supply_min": 4, "trips": 4, "relay_ops": 8}
    assert worst_case_household(C.TUNED_METER) == {"supply_min": 12, "trips": 4, "relay_ops": 8}


def test_meter_trips_only_after_persistence():
    bank = MeterBank(1, C.SPEC_METER)
    thr = np.array([1.0])
    on = np.array([True])
    drawn = [bank.step(np.array([1.5]), thr, on)[0] for _ in range(3)]
    # draws for the persistence time, then trips
    assert drawn[0] == 1.5
    assert bank.trips[0] == 1
    assert drawn[-1] == 0.0


def test_reconnect_after_exactly_five_minutes():
    bank = MeterBank(1, C.SPEC_METER)
    on = [bank.step(np.array([3.0]), np.array([1.0]), np.array([True]))[0] > 0 for _ in range(13)]
    assert on == [True, False, False, False, False, False, True, False, False, False, False, False, True]


def test_meter_uses_normal_threshold_outside_a_stage():
    # outside a stage the engine passes the everyday (sanctioned-load) threshold, so a 5 kW home never trips
    bank = MeterBank(1, C.SPEC_METER)
    for _ in range(10):
        out = bank.step(np.array([5.0]), np.array([C.NORMAL_THRESHOLD_KW]), np.array([False]))
    assert out[0] == 5.0 and bank.trips[0] == 0


def test_lockout_follows_spec():
    bank = MeterBank(1, C.SPEC_METER)
    for _ in range(40):                    # trips at minutes 0, 6, 12, 18 (5 min off each); then locked out
        bank.step(np.array([3.0]), np.array([1.0]), np.array([True]))
    # 1 min over -> trip, 5 min off, x3 reconnects, the 4th trip locks out for 30 min
    assert bank.trips[0] == 4 and bank.in_lockout[0]
