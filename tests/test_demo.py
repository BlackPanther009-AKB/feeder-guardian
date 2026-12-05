"""The screen-data layer the interface will be built on."""
import json

import numpy as np
import pytest


@pytest.fixture(scope="module")
def ev():
    from fg import demo
    return demo.run_demo_event(0.20)


def test_split_screen(ev):
    from fg import demo
    sp = demo.split_screen(ev)
    n = sp["layout"]["x"].shape[0]
    assert sp["left"]["status"].shape == (n,) and sp["right"]["status"].shape == (n,)
    assert sp["right"]["counters"]["dark"] == 0
    assert sp["left"]["counters"]["dark"] > 0
    assert sum(sp["left"]["counters"][k] for k in ("lit", "trimmed", "tripped", "dark")) == n


def test_timeline_and_cockpit(ev):
    from fg import demo
    tl = demo.timeline(ev)
    assert len(tl["load_kw"]["right"]) == len(tl["clock"])
    ck = demo.cockpit(ev)
    assert all(r["accepted"] for r in ck["headend_results"])
    assert ck["plan_card"]["gap_kw"] > 0
    json.dumps(ck, default=demo._json)


def test_household_and_examples(ev):
    from fg import demo
    homes = demo.pick_homes(ev)
    assert "bungalow_ignores_stage" in homes and "low_income_home" in homes
    h = demo.household(ev, homes["bungalow_ignores_stage"])
    assert h["trips"] > 0 and h["rebate_inr"] == 0
    low = demo.household(ev, homes["low_income_home"])
    assert low["minutes_without_supply"] == 0
    json.dumps(h, default=demo._json)


def test_phase_map():
    from fg import demo
    pm = demo.phase_map()
    before, after = pm["evening_kw_per_phase"]["before"], pm["evening_kw_per_phase"]["after"]
    assert max(after) / np.mean(after) < max(before) / np.mean(before)
    assert len(pm["homes"]["x"]) == len(pm["homes"]["phase_after"])
