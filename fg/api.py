"""
HTTP API for the virtual head-end (FastAPI). Optional: the prototype runs
without it; use it when the cockpit or another team's code needs to talk to
the head-end over HTTP.

Run:   uvicorn fg.api:app --reload
Docs:  http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import os
from typing import List

import numpy as np

try:
    from fastapi import FastAPI, HTTPException
    from pydantic import BaseModel
except ImportError as e:  # pragma: no cover
    raise ImportError("Install FastAPI to use the API: pip install fastapi uvicorn") from e

from fg.platform.headend import StageCommand, VirtualHeadEnd, activation_signature


class StageCommandIn(BaseModel):
    command_id: str
    dt_ids: List[int]
    threshold_kw: float
    start_epoch_s: int
    duration_min: int
    profile_id: int
    issued_epoch_s: int
    signature: str


class ActivateIn(BaseModel):
    signature: str


def create_app(headend: VirtualHeadEnd) -> "FastAPI":
    app = FastAPI(title="Feeder Guardian - virtual head-end", version="0.1.0")

    @app.get("/health")
    def health():
        return {"status": "ok", "meters": int(headend.dt_of_meter.shape[0])}

    @app.get("/meters/{meter_id}/load-survey")
    def load_survey(meter_id: int):
        if not 0 <= meter_id < headend.dt_of_meter.shape[0]:
            raise HTTPException(404, "unknown meter")
        x = headend.load_survey(np.array([meter_id]))
        return {"meter": meter_id, "dt": int(headend.dt_of_meter[meter_id]),
                "kw": np.asarray(x).ravel().round(3).tolist()}

    @app.get("/dts/{dt_id}/meters")
    def dt_meters(dt_id: int):
        return {"dt": dt_id, "meters": headend.meters_on_dt(dt_id).tolist()}

    @app.post("/stage-schedules")
    def push(cmd: StageCommandIn):
        data = cmd.model_dump() if hasattr(cmd, "model_dump") else cmd.dict()      # pydantic v2 or v1
        res = headend.push_stage_schedule(StageCommand(**data))
        if not res["accepted"]:
            raise HTTPException(400, res["reason"])
        return res

    @app.post("/stage-schedules/{profile_id}/activate")
    def activate(profile_id: int, body: ActivateIn):
        res = headend.activate_now(profile_id, body.signature)
        if not res["accepted"]:
            raise HTTPException(400, res["reason"])
        return res

    @app.get("/relay-events")
    def relay_events():
        return {"events": headend.relay_events[-500:]}

    return app


def _default_app():
    from fg.world.district import build_district
    d = build_district()
    key = os.environ.get("FG_HEADEND_KEY", "change-me-in-a-pilot").encode()
    return create_app(VirtualHeadEnd(key, d.dt, d.d_hat))


app = _default_app() if os.environ.get("FG_API_AUTOLOAD", "1") == "1" else None
