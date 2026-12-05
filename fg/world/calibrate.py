"""
Calibrating the simulated world against real data.

The prototype runs on [assumption] values in fg/config.py and fg/world/loads.py.
This module reads real datasets, checks them, and prints the values to put
back into the config, so the simulation's results become defensible.

Three kinds of data, each read through a COLUMN MAPPING so the team does not
have to reformat a downloaded file by hand:

  1. Smart-meter readings (e.g. a CEEW / utility load survey, 15- or 30-minute)
       -> average evening demand per class   -> config.TARGET_EVENING_KW
       -> spread of homes within a class      -> loads.daily_profiles scale
       -> check: simulated vs real distribution of evening readings
  2. Supply-interruption logs (e.g. Prayas ESMI voltage/outage records)
       -> how many evening interruptions a summer, how long they last
       -> montecarlo.sample_events (events per summer, window lengths)
  3. Appliance ownership survey (e.g. CEEW India Residential Energy Survey)
       -> share of homes owning a cooler / AC / fridge per income band
       -> loads.CATALOGUE ownership (use_ownership() below)

Formats are described in docs/DATA_CONTRACTS.md. make_example_files() writes
small example files in exactly those formats; the tests read them.

Before using any dataset: read its licence and cite it in the README.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd

from fg import config as C

# Default column names. Pass a mapping {our_name: your_column} when your file differs.
METER_COLS = {"meter_id": "meter_id", "timestamp": "timestamp", "value": "kwh", "income_band": "income_band"}
OUTAGE_COLS = {"location": "location", "start": "start", "end": "end"}
SURVEY_COLS = {"income_band": "income_band", "appliance": "appliance", "share_owning": "share_owning"}


def _rename(df: pd.DataFrame, defaults: Dict[str, str], mapping: Optional[Dict[str, str]]) -> pd.DataFrame:
    cols = dict(defaults)
    if mapping:
        cols.update(mapping)
    missing = [v for k, v in cols.items() if v not in df.columns and k != "income_band"]
    if missing:
        raise ValueError(f"columns not found: {missing}. Columns in the file: {list(df.columns)}. "
                         f"Pass a mapping, e.g. {{'value': 'your_column'}}.")
    return df.rename(columns={v: k for k, v in cols.items() if v in df.columns})


# ---------------------------------------------------------------------------
# 1. Smart-meter readings
# ---------------------------------------------------------------------------
def load_meter_readings(path: str, mapping: Optional[Dict[str, str]] = None, value_is: str = "kwh",
                        interval_min: Optional[int] = None) -> pd.DataFrame:
    """
    Returns columns: meter_id, timestamp, kw (average kW over the interval), [income_band].
    value_is: "kwh" (energy per interval, the usual load survey) or "kw" (average power).
    """
    df = _rename(pd.read_csv(path), METER_COLS, mapping)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values(["meter_id", "timestamp"])
    if interval_min is None:
        step = df.groupby("meter_id")["timestamp"].diff().dt.total_seconds().div(60).dropna()
        interval_min = int(step.mode().iloc[0]) if len(step) else 30
    df["kw"] = df["value"] * (60.0 / interval_min) if value_is == "kwh" else df["value"]
    df.attrs["interval_min"] = interval_min
    bad = df["kw"].isna() | (df["kw"] < 0) | (df["kw"] > 50)
    if bad.any():
        print(f"[calibrate] dropping {int(bad.sum())} readings that are missing, negative or above 50 kW")
        df = df[~bad]
    return df.drop(columns=["value"])


def evening_demand(df: pd.DataFrame, start: str = "19:00", end: str = "21:00", min_days: int = 5) -> pd.DataFrame:
    """Average kW per meter between start and end (the blueprint's evening peak). One row per meter."""
    t = df["timestamp"].dt.time
    ev = df[(t >= pd.to_datetime(start).time()) & (t < pd.to_datetime(end).time())]
    g = ev.groupby("meter_id")
    out = pd.DataFrame({"evening_kw": g["kw"].mean(), "days": g["timestamp"].apply(lambda s: s.dt.date.nunique())})
    if "income_band" in df.columns:
        out["income_band"] = df.groupby("meter_id")["income_band"].first()
    short = out["days"] < min_days
    if short.any():
        print(f"[calibrate] {int(short.sum())} meters have fewer than {min_days} evenings; left out")
    return out[~short]


def class_targets(ev: pd.DataFrame, split=(0.50, 0.85)) -> Dict:
    """
    Suggested TARGET_EVENING_KW per class.
    With an income_band column (low/mid/upper): mean per band.
    Without it: homes ranked by evening demand, bottom 50% = low, next 35% = mid, top 15% = upper
    ([assumption]: consumption is a rough proxy for income; say so when presenting).
    """
    if "income_band" in ev.columns and ev["income_band"].notna().all():
        band = ev["income_band"].astype(str).str.lower()
        method = "income_band column"
    else:
        q = ev["evening_kw"].rank(pct=True)
        band = np.where(q <= split[0], "low", np.where(q <= split[1], "mid", "upper"))
        band = pd.Series(band, index=ev.index)
        method = f"consumption rank split {split}"
    out = {"method": method, "meters": int(len(ev)), "classes": {}}
    for c in ("low", "mid", "upper"):
        x = ev.loc[band == c, "evening_kw"]
        if len(x):
            out["classes"][c] = {"meters": int(len(x)), "mean_kw": round(float(x.mean()), 3),
                                 "median_kw": round(float(x.median()), 3),
                                 "log_sd_within_class": round(float(np.log(x.clip(lower=0.02)).std()), 3),
                                 "config_now_kw": C.TARGET_EVENING_KW[c]}
    out["paste_into_config"] = {c: v["mean_kw"] for c, v in out["classes"].items()}
    return out


def compare_with_simulation(df: pd.DataFrame, seed: int = 0) -> Dict:
    """
    Do simulated 30-minute evening readings look like the real ones?
    Two-sample Kolmogorov-Smirnov distance on evening kW (0 = identical, < 0.1 is a good match),
    plus the 95th percentile, which drives meter trips. Real data are resampled to 30 minutes.
    """
    from scipy.stats import ks_2samp
    from fg.world.loads import daily_profiles
    real = df.set_index("timestamp").groupby("meter_id")["kw"].resample("30min").mean().dropna().reset_index()
    t = real["timestamp"].dt.time
    real_ev = real[(t >= pd.to_datetime("19:00").time()) & (t < pd.to_datetime("21:00").time())]["kw"].to_numpy()
    tg = class_targets(evening_demand(df))
    counts = {c: v["meters"] for c, v in tg["classes"].items()}
    cls = np.array([c for c, n in counts.items() for _ in range(n)])
    prof = daily_profiles(cls, 14, np.random.default_rng(seed))
    slot = np.arange(prof.shape[1]) % 48
    sim_ev = prof[:, (slot >= 38) & (slot < 42)].ravel()
    ks = ks_2samp(real_ev, sim_ev)
    return {"ks_distance": round(float(ks.statistic), 3),
            "real_p95_kw": round(float(np.percentile(real_ev, 95)), 2),
            "sim_p95_kw": round(float(np.percentile(sim_ev, 95)), 2),
            "note": "the simulation uses config.TARGET_EVENING_KW; update it first, then compare"}


# ---------------------------------------------------------------------------
# 2. Supply interruptions
# ---------------------------------------------------------------------------
def load_outages(path: str, mapping: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    df = _rename(pd.read_csv(path), OUTAGE_COLS, mapping)
    df["start"] = pd.to_datetime(df["start"])
    df["end"] = pd.to_datetime(df["end"])
    df = df[df["end"] > df["start"]].copy()
    df["minutes"] = (df["end"] - df["start"]).dt.total_seconds() / 60.0
    return df


def event_distribution(out: pd.DataFrame, summer_months=(4, 5, 6), evening=(18, 23),
                       min_minutes: float = 15.0) -> Dict:
    """
    Evening interruptions per location per summer and their lengths: the inputs of
    fg/montecarlo.sample_events. Short blips (< min_minutes) are faults, not shortfalls.
    """
    o = out[(out["start"].dt.month.isin(summer_months)) & (out["start"].dt.hour >= evening[0]) &
            (out["start"].dt.hour < evening[1]) & (out["minutes"] >= min_minutes)]
    if o.empty:
        return {"events": 0}
    years = o["start"].dt.year.nunique()
    per_loc = o.groupby("location").size() / max(years, 1)
    bins = [0, 75, 105, 135, 165, 10_000]
    labels = [60, 90, 120, 150, 180]
    share = pd.cut(o["minutes"], bins=bins, labels=labels).value_counts(normalize=True).reindex(labels).fillna(0)
    return {"locations": int(o["location"].nunique()), "years": int(years), "events": int(len(o)),
            "evening_events_per_summer": {"p10": round(float(per_loc.quantile(.1)), 1),
                                          "p50": round(float(per_loc.median()), 1),
                                          "p90": round(float(per_loc.quantile(.9)), 1)},
            "minutes": {"p50": round(float(o["minutes"].median()), 0), "p90": round(float(o["minutes"].quantile(.9)), 0)},
            "window_probabilities_for_sample_events": {int(k): round(float(v), 3) for k, v in share.items()},
            "config_now_events_per_year": C.ECON.events_per_year,
            "note": "interruption logs show outages, not shortfall depth; depth still needs SLDC shortage data"}


# ---------------------------------------------------------------------------
# 3. Appliance ownership
# ---------------------------------------------------------------------------
def load_ownership(path: str, mapping: Optional[Dict[str, str]] = None) -> Dict[str, Dict[str, float]]:
    """Returns {appliance: {income_band: share owning}} for appliances in loads.CATALOGUE."""
    from fg.world.loads import CATALOGUE
    df = _rename(pd.read_csv(path), SURVEY_COLS, mapping)
    names = {a.name for a in CATALOGUE}
    out: Dict[str, Dict[str, float]] = {}
    for r in df.itertuples():
        app, band, share = str(r.appliance).lower(), str(r.income_band).lower(), float(r.share_owning)
        if app not in names:
            print(f"[calibrate] unknown appliance '{app}' (known: {sorted(names)}); skipped")
            continue
        if not 0.0 <= share <= 1.0:
            raise ValueError(f"share_owning must be 0-1, got {share} for {app}/{band}")
        out.setdefault(app, {})[band] = share
    return out


def use_ownership(own: Dict[str, Dict[str, float]]) -> None:
    """
    Replace ownership shares in the appliance catalogue for this Python session.
    Call before build_district(). The base residual load is recomputed automatically,
    so class averages still match TARGET_EVENING_KW.
    """
    import fg.world.loads as L
    new = []
    for a in L.CATALOGUE:
        if a.name in own:
            o = dict(a.own)
            o.update({k: v for k, v in own[a.name].items() if k in o})
            a = replace(a, own=o)
        new.append(a)
    L.CATALOGUE = tuple(new)


# ---------------------------------------------------------------------------
# Example files (formats in docs/DATA_CONTRACTS.md)
# ---------------------------------------------------------------------------
def make_example_files(folder: str, homes: int = 60, days: int = 14, seed: int = 7) -> Dict[str, str]:
    """Small files in the expected formats, generated from the model itself (NOT real data)."""
    from fg.world.loads import daily_profiles
    p = Path(folder)
    p.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    cls = rng.choice(["low", "mid", "upper"], homes, p=[0.5, 0.35, 0.15])
    prof = daily_profiles(cls, days, rng)
    ts = pd.date_range("2025-05-01", periods=days * 48, freq="30min")
    rows = pd.DataFrame({"meter_id": np.repeat(np.arange(homes), days * 48), "timestamp": np.tile(ts, homes),
                         "kwh": (prof.ravel() * 0.5).round(4), "income_band": np.repeat(cls, days * 48)})
    rows.to_csv(p / "example_meter_readings.csv", index=False)
    out = []
    for loc in range(5):
        for y in (2024, 2025):
            for _ in range(rng.poisson(25)):
                day = pd.Timestamp(f"{y}-04-01") + pd.Timedelta(days=int(rng.integers(0, 91)))
                start = day + pd.Timedelta(hours=float(rng.uniform(18, 22.5)))
                out.append({"location": f"site_{loc}", "start": start,
                            "end": start + pd.Timedelta(minutes=float(rng.choice([20, 60, 90, 120, 150, 180])))})
    pd.DataFrame(out).to_csv(p / "example_outages.csv", index=False)
    survey = [{"income_band": b, "appliance": a, "share_owning": s}
              for b, a, s in (("low", "cooler", 0.40), ("mid", "cooler", 0.55), ("upper", "cooler", 0.30),
                              ("mid", "ac1", 0.30), ("upper", "ac1", 0.95), ("upper", "ac2", 0.60),
                              ("low", "fridge", 0.45), ("mid", "fridge", 0.92))]
    pd.DataFrame(survey).to_csv(p / "example_ownership.csv", index=False)
    return {"meters": str(p / "example_meter_readings.csv"), "outages": str(p / "example_outages.csv"),
            "ownership": str(p / "example_ownership.csv")}


def report(meters: Optional[str] = None, outages: Optional[str] = None, ownership: Optional[str] = None,
           meter_mapping: Optional[Dict[str, str]] = None, value_is: str = "kwh") -> Dict:
    out = {}
    if meters:
        df = load_meter_readings(meters, meter_mapping, value_is=value_is)
        out["meter_interval_min"] = df.attrs.get("interval_min")
        out["class_targets"] = class_targets(evening_demand(df))
        out["simulation_vs_real"] = compare_with_simulation(df)
    if outages:
        out["events"] = event_distribution(load_outages(outages))
    if ownership:
        out["ownership"] = load_ownership(ownership)
    return out
