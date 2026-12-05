"""Fix layer: power flow sanity, phase identification, rebalancing."""
import numpy as np
import pytest

from fg import config as C
from fg.world.loads import daily_profiles
from fg.world.network import build_area, imbalance_ratio, power_flow


def test_power_flow_balanced_no_neutral_current():
    area = build_area(seed=1)
    p = np.full((2, area.n_homes), 0.5)
    ph = np.arange(area.n_homes) % 3
    r = power_flow(area, p, phases=ph)
    assert r.iterations < 50
    assert r.v_home_mag.min() > 0.9 * area.params.v_phase_nominal


def test_power_flow_losses_grow_with_unbalance():
    area = build_area(seed=1)
    p = np.full((1, area.n_homes), 0.8)
    balanced = power_flow(area, p, phases=np.arange(area.n_homes) % 3)
    skewed = power_flow(area, p, phases=np.where(np.arange(area.n_homes) % 4 == 0, 1, 0))
    assert skewed.loss_kw.sum() > balanced.loss_kw.sum()
    assert np.abs(skewed.i_dt_neutral).mean() > np.abs(balanced.i_dt_neutral).mean()
    assert imbalance_ratio(skewed.i_dt).mean() > imbalance_ratio(balanced.i_dt).mean()


def test_energy_conserved():
    area = build_area(seed=2)
    rng = np.random.default_rng(0)
    p = daily_profiles(area.cls_names, 1, rng).T
    r = power_flow(area, p)
    supplied = r.p_phase_kw.sum(axis=1)
    assert np.allclose(supplied, p.sum(axis=1) + r.loss_kw, rtol=0.02)


@pytest.mark.slow
def test_phase_id_beats_records():
    from fg.platform.phase_id import accuracy_vs_days
    r = accuracy_vs_days((14,), unmetered_share=0.05)
    assert r["by_days"][14]["accuracy"] >= 0.95
    assert r["by_days"][14]["accuracy"] > r["by_days"][14]["records_accuracy"]


def test_rebalance_improves_dt():
    from fg.platform.rebalance import demo
    r = demo()
    c = r["change"]
    assert r["moves"] <= 15
    assert c["neutral_current_reduction_share"] > 0.5
    assert c["loss_reduction_share"] > 0.1
    assert c["dt_capacity_recovered_share_of_nameplate"] > 0.1
    assert r["after"]["min_voltage_v"] >= r["before"]["min_voltage_v"]
