"""The data loaders read files in the documented formats and give sensible suggestions."""
import importlib

import pytest


def test_example_files_round_trip(tmp_path):
    from fg.world.calibrate import make_example_files, report
    f = make_example_files(str(tmp_path), homes=30, days=7)
    r = report(f["meters"], f["outages"], f["ownership"])
    tg = r["class_targets"]["paste_into_config"]
    assert 0.2 < tg["low"] < 0.8 and 0.8 < tg["mid"] < 2.0
    assert r["simulation_vs_real"]["ks_distance"] < 0.2
    assert r["events"]["events"] > 0
    assert abs(sum(r["events"]["window_probabilities_for_sample_events"].values()) - 1) < 0.01   # rounded to 3 dp


def test_column_mapping_error_is_helpful(tmp_path):
    from fg.world.calibrate import load_meter_readings
    p = tmp_path / "x.csv"
    p.write_text("id,time,energy\n1,2025-05-01 19:00,0.5\n")
    with pytest.raises(ValueError, match="Pass a mapping"):
        load_meter_readings(str(p))
    df = load_meter_readings(str(p), {"meter_id": "id", "timestamp": "time", "value": "energy"}, interval_min=30)
    assert df["kw"].iloc[0] == 1.0


def test_use_ownership_changes_catalogue():
    import fg.world.loads as L
    from fg.world.calibrate import use_ownership
    before = L.CATALOGUE
    try:
        use_ownership({"cooler": {"low": 0.9}})
        assert next(a for a in L.CATALOGUE if a.name == "cooler").own["low"] == 0.9
    finally:
        L.CATALOGUE = before
