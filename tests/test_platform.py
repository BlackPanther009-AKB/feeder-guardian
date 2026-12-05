"""Platform services: head-end safety, DLMS mapping, ledger, messages, battery, twin, health, forecast."""
import numpy as np
import pytest

from fg import config as C
from fg.platform.headend import StageCommand, VirtualHeadEnd, activation_signature, sign

KEY = b"test-key"


def _he(n=30):
    dt = np.arange(n) % 3
    return VirtualHeadEnd(KEY, dt, np.ones(n), clock=lambda: 1000.0)


def _cmd(**kw):
    base = dict(command_id="c", dt_ids=[0], threshold_kw=1.5, start_epoch_s=1600, duration_min=120,
                profile_id=1, issued_epoch_s=1000)
    base.update(kw)
    return sign(StageCommand(**base), KEY)


def test_headend_accepts_valid_command():
    assert _he().push_stage_schedule(_cmd())["accepted"]


@pytest.mark.parametrize("kw,reason", [
    (dict(threshold_kw=0.2), "floor"),
    (dict(duration_min=600), "duration"),
    (dict(dt_ids=[99]), "unknown"),
    (dict(start_epoch_s=10), "too soon"),
])
def test_headend_rejects_unsafe(kw, reason):
    r = _he().push_stage_schedule(_cmd(**kw))
    assert not r["accepted"] and reason in r["reason"]


def test_headend_rejects_tampered_command():
    c = _cmd()
    c.threshold_kw = 0.5                   # changed after signing
    assert _he().push_stage_schedule(c)["reason"] == "bad signature"


def test_headend_rate_limit():
    he = _he()
    res = [he.push_stage_schedule(_cmd(command_id=f"c{i}", profile_id=i))["accepted"] for i in range(6)]
    assert res.count(True) == he.policy.max_commands_per_dt_per_hour


def test_fast_lane_activation():
    he = _he()
    he.push_stage_schedule(_cmd(profile_id=5))
    assert he.activate_now(5, activation_signature(KEY, 5))["accepted"]
    assert not he.activate_now(5, "x")["accepted"]


def test_dlms_mapping():
    from fg.platform.dlms import stage_to_limiter
    m = stage_to_limiter(_cmd(threshold_kw=1.0))
    assert m["class_id"] == 71 and m["logical_name"] == "0-0:17.0.0.255"
    assert m["attributes"]["5_threshold_emergency_W"] == 1000
    assert m["attributes"]["6_min_over_threshold_duration_s"] == 60


def test_ledger_rebates_only_for_curtailment(district):
    from fg.platform.ledger import Ledger
    led = Ledger(district.d_hat, district.dt, district.cls_names, district.critical)
    n = district.n
    unc = np.full(n, 2.0)
    drawn = unc.copy()
    drawn[:10] = 1.0
    limited = np.zeros(n, dtype=bool)
    limited[:10] = True
    led.record_event(unc, drawn, limited, 2.0, np.zeros(n, int), np.zeros(n, int))
    audit = led.equity_audit()
    assert audit["curtailed_kwh_total"] > 0
    assert led.dt_burden(district.n_dt).shape == (district.n_dt,)


def test_no_rebate_for_a_home_whose_meter_tripped(district):
    from fg.platform.ledger import Ledger
    led = Ledger(district.d_hat, district.dt, district.cls_names, district.critical)
    n = district.n
    limited = ~district.critical
    trips = np.zeros(n, int)
    trips[:50] = 2
    led.record_event(np.full(n, 3.0), np.full(n, 0.5), limited, 2.0, trips, np.zeros(n))
    assert led.rebate_inr[:50].sum() == 0
    assert led.rebate_inr[50:][limited[50:]].sum() > 0


def test_messages_bilingual():
    from fg.platform.messages import examples
    ex = examples()
    assert "Stage 2" in ex["notice_en"] or "2" in ex["notice_en"]
    assert any("ऀ" <= ch <= "ॿ" for ch in ex["notice_hi"])     # Devanagari present


def test_battery_removes_overload():
    from fg.platform.storage import demo
    r = demo()
    assert r["overload_kwh_after"] < 0.05 * max(r["overload_kwh_before"], 1e-9) + 1e-6


def test_capacity_exchange_keeps_dt_total():
    from fg.platform.capacity_exchange import exchange
    r = exchange(np.full(6, 1.5), np.array([0.4, 0.5, 0.6, 1.4, 1.3, 0.5]), np.zeros(6, int), {3: 1.0})
    assert r["dt_total_unchanged"]
    assert r["new_limit_kw"].min() >= C.ESSENTIAL_FLOOR_KW


def test_twin_mapping_errors_found():
    from fg.platform.twin import detect_mapping_errors
    r = detect_mapping_errors()
    assert r["true_errors_found"] >= 0.8 * r["records_wrong"]
    assert r["false_alarms"] <= 2


def test_transformer_ageing_falls_after_fix():
    from fg.platform.health import ageing_demo
    r = ageing_demo(days=3)
    assert r["after"]["life_hours_used"] < r["before"]["life_hours_used"]


def test_ageing_factor_is_one_at_110c():
    from fg.platform.health import ageing_factor
    assert abs(float(ageing_factor(110.0)) - 1.0) < 1e-9


@pytest.mark.slow
def test_fault_detection_alarms_without_false_alarms():
    from fg.platform.health import fault_detection_demo
    r = fault_detection_demo()
    assert r["alarm_delay_days"] is not None and r["alarm_delay_days"] < 5
    assert not r["false_alarms_on_healthy_data"]


@pytest.mark.slow
def test_forecast_reasonable():
    from fg.platform.forecast import evaluate_radar
    r = evaluate_radar(days=400, test_days=60)
    assert r["demand_mape_p50"] < 0.10
    assert 0.6 < r["demand_p10_p90_coverage"] <= 1.0


def test_api_endpoints(district):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from fg.api import create_app
    he = VirtualHeadEnd(KEY, district.dt, district.d_hat, clock=lambda: 1000.0)
    client = TestClient(create_app(he))
    assert client.get("/health").json()["status"] == "ok"
    body = _cmd().__dict__
    assert client.post("/stage-schedules", json=body).status_code == 200
    bad = dict(body, threshold_kw=0.1)
    assert client.post("/stage-schedules", json=bad).status_code == 400


def test_lower_tap_needs_rebalancing_first():
    from fg.platform.twin import hosting_report
    r = hosting_report()
    assert r["one_tap_lower"]["total_kw"] > r["today"]["total_kw"]          # more room for solar
    # but on an unbalanced DT it worsens evening voltages; rebalancing first fixes that
    assert r["one_tap_lower"]["evening_home_steps_below_limit_share"] > r["today"]["evening_home_steps_below_limit_share"]
    assert (r["one_tap_lower_after_rebalancing"]["evening_home_steps_below_limit_share"]
            < r["one_tap_lower"]["evening_home_steps_below_limit_share"])
