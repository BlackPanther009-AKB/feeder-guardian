"""Shared fixtures. The district and the learned response are built once per test run."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FG_API_AUTOLOAD", "0")


@pytest.fixture(scope="session")
def district():
    from fg.world.district import build_district
    return build_district()


@pytest.fixture(scope="session")
def response(district):
    from fg.engine import default_response
    return default_response(district, ROOT / "results" / "response_model.json")
