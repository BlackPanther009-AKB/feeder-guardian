"""The proof engine runs end to end and writes the results file."""
import json

import pytest


@pytest.mark.slow
def test_small_montecarlo(tmp_path):
    from fg.montecarlo import run
    r = run(n_summers=2, events_per_summer=3, workers=1, out_dir=tmp_path, tag="test")
    assert (tmp_path / "results_test.json").exists()
    assert (tmp_path / "results_test_events.csv").exists()
    m = r["metrics"]
    assert m["lifeline.max_connections_dark"]["p90"] == 0
    assert m["rotation.max_connections_dark"]["p50"] > 0
    json.dumps(r)                                      # serialisable
