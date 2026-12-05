"""The website's data export (fg/web_export.py): packing, sizes, and numbers that match the engine."""
import gzip
import json

import numpy as np
import pytest

from fg import web_export as W


# ---------------------------------------------------------------------------
# Packing round trips (the TypeScript decoders have the same tests in web/src/data/decode.test.ts)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("n_frames,n_homes", [(1, 1), (3, 5), (17, 9450), (240, 103)])
def test_status_pack_round_trip(n_frames, n_homes):
    rng = np.random.default_rng(n_frames * 1000 + n_homes)
    frames = rng.integers(0, 4, (n_frames, n_homes), dtype=np.uint8)
    b64 = W.pack_status(frames)
    assert np.array_equal(W.unpack_status(b64, n_frames, n_homes), frames)


def test_status_pack_known_bytes():
    # home 0 -> bits 0-1, home 1 -> bits 2-3, ...; frame 1 is XOR-ed with frame 0
    frames = np.array([[1, 2, 3, 0, 1], [1, 2, 3, 0, 0]], dtype=np.uint8)
    raw = np.frombuffer(__import__("base64").b64decode(W.pack_status(frames)), dtype=np.uint8)
    assert raw.tolist() == [1 | 2 << 2 | 3 << 4, 1, 0, 1]


def test_status_pack_rejects_bad_values():
    with pytest.raises(ValueError):
        W.pack_status(np.array([[0, 4]]))


def test_bytes_round_trip():
    g = np.arange(60 * 7, dtype=np.int64).reshape(7, 60) % 256
    assert np.array_equal(W.unpack_bytes(W.pack_bytes(g), 7, 60), g)
    with pytest.raises(ValueError):
        W.pack_bytes(np.array([[256]]))


# ---------------------------------------------------------------------------
# One scenario against the engine
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sc():
    return W.scenario(0.20)


@pytest.fixture(scope="module")
def evs():
    from fg import demo
    return {b: demo.run_demo_event(0.20, b, meter=W.DEMO_METER) for b in W.BASELINES}


def test_scenario_is_labelled_and_within_budget(sc):
    assert sc["label"] == "simulated district"
    raw = json.dumps(sc, ensure_ascii=False, default=W._plain).encode("utf-8")
    assert len(gzip.compress(raw, 9)) <= W.SCENARIO_GZIP_BUDGET
    assert sc["minutes"] == len(sc["clock"]) == len(sc["load_kw"]["lifeline"])
    assert sc["clock"][sc["window"][0]] == sc["start_clock"] == "19:00"


def test_scenario_statuses_match_the_engine(sc, evs):
    from fg import demo
    n = evs["rotation"].district.n
    T = sc["minutes"]
    traces = {"lifeline": evs["rotation"].life, "rotation": evs["rotation"].base,
              "poorest_first": evs["poorest_first"].base}
    for side, tr in traces.items():
        frames = W.unpack_status(sc["status"][side], T, n)
        for t in (0, sc["window"][0] + 3, (sc["window"][0] + sc["window"][1]) // 2, T - 1):
            assert np.array_equal(frames[t], demo._status(tr, t)), (side, t)


def test_scenario_counters_match_the_timeline(sc, evs):
    from fg import demo
    tl = {b: demo.timeline(e) for b, e in evs.items()}
    pairs = {"lifeline": tl["rotation"]["counters"]["right"], "rotation": tl["rotation"]["counters"]["left"],
             "poorest_first": tl["poorest_first"]["counters"]["left"]}
    for side, ref in pairs.items():
        for k in ("lit", "trimmed", "tripped", "dark"):
            assert sc["counters"][side][k] == ref[k], (side, k)
    # Feeder Guardian never switches a home off; both baselines do
    assert max(sc["counters"]["lifeline"]["dark"]) == 0 == sc["dark_max_in_event"]["lifeline"]
    for b in W.BASELINES:
        assert max(sc["counters"][b]["dark"]) == sc["dark_max_in_event"][b] > 0


def test_scenario_plan_matches_the_engine(sc, evs):
    ev = evs["rotation"]
    plan = ev.result["lifeline"]["plan"]
    assert sc["cockpit"]["plan_card"]["dts_per_stage"] == plan["dts_per_stage"]
    assert sc["stage_by_dt_planned"].tolist() == ev.life["dt_stage_planned"].tolist()
    stage = W.unpack_bytes(sc["dt_stage"], sc["minutes"], ev.district.n_dt)
    mid = (sc["window"][0] + sc["window"][1]) // 2
    assert set(np.unique(stage[mid])) <= {0, 1, 2, 3, 4}
    assert stage[0].max() == 0                         # no limit before the shortfall
    load = W.unpack_bytes(sc["dt_loading_pct"]["rotation"], sc["minutes"], ev.district.n_dt)
    assert (load[mid] == 0).any()                      # rotation has DTs switched off


def test_scenario_households(sc):
    hh = sc["households"]
    assert {"bungalow_ignores_stage", "low_income_home"} <= set(hh)
    b = hh["bungalow_ignores_stage"]
    assert b["trips"] > 0 and b["rebate_inr"] == 0             # no rebate in an evening the meter tripped
    assert set(b["messages"]) == {"en", "hi"} and b["meter_display_same_in_hi"]
    for h in hh.values():
        assert len(h["series"]["draws_kw"]) == sc["minutes"]
    assert hh["low_income_home"]["trips"] == 0


# ---------------------------------------------------------------------------
# Layout, results, Fix layer
# ---------------------------------------------------------------------------
def test_city_layout():
    from fg import demo
    lay = W.city_layout()
    d = demo._district()
    h = lay["homes"]
    assert lay["n_homes"] == d.n == len(h["x"]) == len(h["cls"])
    assert h["dt"] == d.dt.tolist() and h["feeder"] == d.feeder.tolist()
    x, z = np.array(h["x"]), np.array(h["z"])
    for f in lay["feeders"]:
        sel = np.array(h["feeder"]) == f["index"]
        bb = f["bounds"]
        assert (x[sel] >= bb["min_x"]).all() and (x[sel] <= bb["max_x"]).all()
        assert (z[sel] >= bb["min_z"]).all() and (z[sel] <= bb["max_z"]).all()
    # denser homes in the low-income neighbourhood than in the affluent one
    area = [(f["bounds"]["max_x"] - f["bounds"]["min_x"]) * (f["bounds"]["max_z"] - f["bounds"]["min_z"])
            for f in lay["feeders"]]
    assert area[2] < area[1] < area[0]
    assert len(lay["dts"]["x"]) == d.n_dt == sum(len(f["taps"]) for f in lay["feeders"])
    assert W.city_layout() == lay                     # seeded: same layout every time


def test_results_and_fix_export():
    r = W.results_export()
    assert r["meters"], "results/results*.json missing"
    for m in r["meters"].values():
        assert m["targets"] and all({"p10", "p50", "p90"} <= set(v) for v in m["metrics"].values())
    fx = W.fix_export()
    assert fx["numbers"]["moves"] == len(fx["work_order"])
    assert fx["ageing"]["after"]["peak_k"] < fx["ageing"]["before"]["peak_k"]
    assert fx["hosting"]["one_tap_lower"]["total_kw"] > fx["hosting"]["today"]["total_kw"]


@pytest.mark.slow
def test_full_export_writes_manifest(tmp_path):
    m = W.export(tmp_path, shortfalls=(0.10, 0.50), log=lambda *_: None)
    assert m["label"] == "simulated district"
    assert [s["pct"] for s in m["scenarios"]] == [10, 50]
    for s in m["scenarios"]:
        assert s["gzip_bytes"] <= W.SCENARIO_GZIP_BUDGET
    initial = sum(v["gzip_bytes"] for v in m["files"].values()) + m["scenarios"][0]["gzip_bytes"]
    assert initial < 3_000_000
    assert json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))["scenarios"] == m["scenarios"]
