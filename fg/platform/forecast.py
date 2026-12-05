"""
Gap radar and Sun Hours: forecasting when renewable supply will fall short.

Three kinds of renewable gap, with different warning times:
  sunset ramp   solar fades while demand peaks (known a day ahead)
  wind lull     low wind in the evening (known a day ahead, less surely)
  cloud bank    a midday drop in solar (known minutes to hours ahead)

What the radar does:
 1. Day-ahead district demand forecast with ranges (P10/P50/P90), using
    gradient-boosted trees on weather, calendar and last week's demand.
 2. Supply forecast: the DISCOM's firm allocation plus its share of solar
    and wind, from weather forecasts.
 3. Gap = demand - supply, per hour, with a P90 (cautious) value.
 4. Intra-day correction: a recursive-least-squares filter learns today's
    forecast error from the morning's actual demand and corrects the evening.
 5. Each gap hour is labelled with its main cause; Sun Hours are the midday
    hours with the most spare supply, when shiftable loads should run.

The history is synthetic (the prototype has no DISCOM data); its shape and
sensitivities are [assumption]. Replace make_history() with real SCADA or
meter-data exports and the rest of the module stays the same.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

PEAK_KW = 10_350.0     # model district evening peak at 38 C


# ---------------------------------------------------------------------------
# Synthetic history
# ---------------------------------------------------------------------------
def make_history(days: int = 730, seed: int = 61, start: str = "2024-04-01") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days * 24, freq="h")
    h = idx.hour.values
    doy = idx.dayofyear.values
    dow = idx.dayofweek.values
    n = len(idx)
    # temperature: seasonal (peak late May), diurnal (peak 15:00), weather noise
    season = 31 + 7 * np.cos(2 * np.pi * (doy - 145) / 365)
    diurnal = 5 * np.cos(2 * np.pi * (h - 15) / 24)
    wx = np.zeros(n)
    e = rng.standard_normal(n)
    for t in range(1, n):
        wx[t] = 0.97 * wx[t - 1] + 0.35 * e[t]
    temp = season + diurnal + wx
    monsoon = ((doy >= 170) & (doy <= 270)).astype(float)
    humidity = np.clip(45 + 35 * monsoon + 5 * rng.standard_normal(n), 15, 98)
    holiday = np.isin(idx.normalize(), pd.to_datetime(rng.choice(pd.date_range(start, periods=days), 15 * days // 365)))
    # demand
    shape = (0.55 + 0.10 * np.exp(-((h - 8) / 2.0) ** 2) + 0.12 * np.exp(-((h - 14) / 3.0) ** 2)
             + 0.45 * np.exp(-((h - 21) / 2.2) ** 2) + 0.15 * np.exp(-((h - 1) / 2.5) ** 2))
    cooling = 1 + 0.035 * np.maximum(0, temp - 24)
    weekday = np.where(dow == 6, 0.96, 1.0) * np.where(holiday, 0.93, 1.0)
    growth = 1 + 0.06 * (np.arange(n) / (365 * 24))
    noise = np.exp(0.03 * rng.standard_normal(n))
    demand = shape * cooling * weekday * growth * noise
    demand = demand / np.percentile(demand[(h >= 19) & (h <= 22)], 99) * PEAK_KW
    # solar: clear-sky bell x cloud factor (Markov: clear / partly / overcast)
    daylen = 12 + 1.2 * np.sin(2 * np.pi * (doy - 80) / 365)
    sunrise = 12 - daylen / 2
    sunset = 12 + daylen / 2
    hh = h + 0.5
    clear = np.where((hh > sunrise) & (hh < sunset), np.sin(np.pi * (hh - sunrise) / daylen), 0.0)
    state = np.zeros(n, dtype=int)
    for t in range(1, n):
        p_over = 0.04 + 0.10 * monsoon[t]
        if state[t - 1] == 0:
            state[t] = rng.choice(3, p=[1 - p_over - 0.05, 0.05, p_over])
        elif state[t - 1] == 1:
            state[t] = rng.choice(3, p=[0.30, 0.55, 0.15])
        else:
            state[t] = rng.choice(3, p=[0.15, 0.20, 0.65])
    cloud = np.array([1.0, 0.6, 0.25])[state]
    solar = clear * cloud
    # wind: AR process, windier in monsoon and in the evening
    w = np.zeros(n)
    e = rng.standard_normal(n)
    for t in range(1, n):
        w[t] = 0.95 * w[t - 1] + 0.3 * e[t]
    wind = np.clip(0.35 + 0.25 * monsoon + 0.10 * np.cos(2 * np.pi * (h - 20) / 24) + 0.25 * w, 0, 1)
    # the DISCOM's supply for this district: firm power + its share of solar and wind
    firm = 0.66 * PEAK_KW * growth
    supply = firm + 0.40 * PEAK_KW * solar + 0.22 * PEAK_KW * wind
    df = pd.DataFrame({"temp": temp, "humidity": humidity, "holiday": holiday.astype(int),
                       "solar": solar, "cloud": cloud, "wind": wind, "demand_kw": demand,
                       "supply_kw": supply, "firm_kw": firm}, index=idx)
    df["gap_kw"] = np.maximum(0.0, df.demand_kw - df.supply_kw)
    return df


# ---------------------------------------------------------------------------
# Forecasting
# ---------------------------------------------------------------------------
def _features(df: pd.DataFrame, rng: np.random.Generator, temp_err_day: float = 1.5,
              temp_err_hour: float = 0.5) -> pd.DataFrame:
    """
    Features known the day before: weather *forecasts*, calendar, demand lags.
    A day-ahead temperature forecast is typically off by a similar amount all day
    (temp_err_day), plus a little hour-to-hour noise - which is why the morning's
    actual demand tells us something about the evening.
    """
    X = pd.DataFrame(index=df.index)
    X["hour"] = df.index.hour
    X["dow"] = df.index.dayofweek
    X["doy_s"] = np.sin(2 * np.pi * df.index.dayofyear / 365)
    X["doy_c"] = np.cos(2 * np.pi * df.index.dayofyear / 365)
    days = (df.index.normalize() - df.index.normalize()[0]).days.values
    day_err = rng.standard_normal(days.max() + 1) * temp_err_day
    X["temp_fc"] = df.temp + day_err[days] + temp_err_hour * rng.standard_normal(len(df))
    X["hum_fc"] = df.humidity + 5 * rng.standard_normal(len(df))
    X["holiday"] = df.holiday
    X["lag_48"] = df.demand_kw.shift(48)
    X["lag_168"] = df.demand_kw.shift(168)
    return X


@dataclass
class GapRadar:
    q10: HistGradientBoostingRegressor
    q50: HistGradientBoostingRegressor
    q90: HistGradientBoostingRegressor
    widen: float = 1.0           # conformal widening of the P10-P90 band
    solar_err: float = 0.15
    wind_err: float = 0.12

    @staticmethod
    def train(df: pd.DataFrame, seed: int = 62, calib_days: int = 60) -> "GapRadar":
        """Fit P10/P50/P90 models, then widen the band so it covers 80% on held-out recent days."""
        rng = np.random.default_rng(seed)
        X = _features(df, rng).dropna()
        y = df.demand_kw.loc[X.index]
        cut = X.index[-calib_days * 24]
        fit_X, fit_y = X[X.index < cut], y[y.index < cut]
        models = {}
        for q in (0.1, 0.5, 0.9):
            m = HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=300, learning_rate=0.06,
                                              max_leaf_nodes=31, random_state=seed)
            models[q] = m.fit(fit_X, fit_y)
        cal_X, cal_y = X[X.index >= cut], y[y.index >= cut]
        p50 = models[0.5].predict(cal_X)
        lo = p50 - models[0.1].predict(cal_X)
        hi = models[0.9].predict(cal_X) - p50
        widen = 1.0
        for k in np.arange(1.0, 4.01, 0.05):
            cover = ((cal_y >= p50 - k * lo) & (cal_y <= p50 + k * hi)).mean()
            widen = k
            if cover >= 0.80:
                break
        return GapRadar(models[0.1], models[0.5], models[0.9], widen=float(widen))

    def forecast(self, df: pd.DataFrame, seed: int = 63) -> pd.DataFrame:
        rng = np.random.default_rng(seed)
        X = _features(df, rng).dropna()
        out = pd.DataFrame(index=X.index)
        p50 = self.q50.predict(X)
        out["demand_p50"] = p50
        out["demand_p10"] = p50 - self.widen * (p50 - self.q10.predict(X))
        out["demand_p90"] = p50 + self.widen * (self.q90.predict(X) - p50)
        d = df.loc[X.index]
        solar_fc = np.clip(d.solar + self.solar_err * rng.standard_normal(len(d)) * (d.solar > 0), 0, 1)
        wind_fc = np.clip(d.wind + self.wind_err * rng.standard_normal(len(d)), 0, 1)
        out["supply_p50"] = d.firm_kw + 0.40 * PEAK_KW * solar_fc + 0.22 * PEAK_KW * wind_fc
        spread = PEAK_KW * np.sqrt((0.40 * self.solar_err * (d.solar > 0)) ** 2 + (0.22 * self.wind_err) ** 2)
        out["supply_p10"] = out.supply_p50 - 1.2816 * spread
        out["gap_p50"] = np.maximum(0.0, out.demand_p50 - out.supply_p50)
        out["gap_p90"] = np.maximum(0.0, out.demand_p90 - out.supply_p10)
        out["solar_fc"] = solar_fc
        out["wind_fc"] = wind_fc
        out["cause"] = classify_cause(out.index.hour.values, solar_fc.values, wind_fc.values,
                                      (out.gap_p50 > 0).values)
        return out


def classify_cause(hour: np.ndarray, solar: np.ndarray, wind: np.ndarray, has_gap: np.ndarray) -> np.ndarray:
    cause = np.full(hour.shape, "", dtype=object)
    sunset = (hour >= 17) & (hour <= 22)
    midday = (hour >= 10) & (hour <= 16)
    cause[has_gap & sunset] = "sunset ramp"
    cause[has_gap & sunset & (wind < 0.2)] = "sunset ramp + wind lull"
    cause[has_gap & midday & (solar < 0.4)] = "cloud bank"
    cause[has_gap & ~sunset & ~midday] = "wind lull"
    cause[has_gap & (cause == "")] = "demand peak"
    return cause


# ---------------------------------------------------------------------------
# Intra-day correction: recursive least squares with forgetting
# ---------------------------------------------------------------------------
class RLS:
    """y = w . x, updated one observation at a time, older data forgotten at rate lam."""

    def __init__(self, n: int, lam: float = 0.97, delta: float = 100.0):
        self.w = np.zeros(n)
        self.P = np.eye(n) * delta
        self.lam = lam

    def predict(self, x: np.ndarray) -> float:
        return float(self.w @ x)

    def update(self, x: np.ndarray, y: float) -> None:
        Px = self.P @ x
        k = Px / (self.lam + x @ Px)
        self.w = self.w + k * (y - self.w @ x)
        self.P = (self.P - np.outer(k, Px)) / self.lam


def intraday_correction(actual: pd.Series, fc: pd.Series, known_until_hour: int = 15,
                        lam: float = 0.80, from_hour: int = 9) -> pd.Series:
    """
    Each day, learn today's relative forecast error from the hours already seen
    (from_hour .. known_until_hour-1), forgetting older hours at rate lam, then
    scale the rest of the day's forecast by it. Today's error is mostly one
    weather error that lasts all day, so the afternoon predicts the evening.
    Returns the corrected forecast.
    """
    out = fc.copy()
    for _, idx in fc.groupby(fc.index.normalize()).groups.items():
        rls = RLS(1, lam, delta=10.0)
        hours = fc.loc[idx].index.hour
        for t, hr in zip(idx, hours):
            if from_hour <= hr < known_until_hour:
                rls.update(np.array([1.0]), actual.loc[t] / fc.loc[t] - 1.0)
        for t, hr in zip(idx, hours):
            if hr >= known_until_hour:
                out.loc[t] = fc.loc[t] * (1.0 + rls.predict(np.array([1.0])))
    return out


# ---------------------------------------------------------------------------
# Sun Hours
# ---------------------------------------------------------------------------
def sun_hours(day_fc: pd.DataFrame, n_hours: int = 3) -> Dict:
    """The best consecutive midday block (09:00-16:00) by forecast spare supply."""
    mid = day_fc[(day_fc.index.hour >= 9) & (day_fc.index.hour <= 15)]
    spare = (mid.supply_p50 - mid.demand_p50).values
    if len(spare) < n_hours:
        return {}
    sums = np.convolve(spare, np.ones(n_hours), mode="valid")
    k = int(np.argmax(sums))
    start = mid.index[k]
    return {"start": start.strftime("%H:%M"), "end": (start + pd.Timedelta(hours=n_hours)).strftime("%H:%M"),
            "spare_kw_mean": round(float(sums[k] / n_hours), 0)}


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
def evaluate_radar(days: int = 730, test_days: int = 120, seed: int = 61) -> Dict:
    df = make_history(days, seed)
    split = df.index[-test_days * 24]
    radar = GapRadar.train(df[df.index < split])
    fc = radar.forecast(df)
    fc = fc[fc.index >= split]
    test = df.loc[fc.index]
    mape = float((np.abs(fc.demand_p50 - test.demand_kw) / test.demand_kw).mean())
    cover = float(((test.demand_kw >= fc.demand_p10) & (test.demand_kw <= fc.demand_p90)).mean())
    ev = (test.index.hour >= 18) & (test.index.hour <= 22)
    corrected = intraday_correction(test.demand_kw, fc.demand_p50)
    mae_ev = float(np.abs(fc.demand_p50 - test.demand_kw)[ev].mean())
    mae_ev_corr = float(np.abs(corrected - test.demand_kw)[ev].mean())
    real_gap = (test.gap_kw > 0.05 * test.demand_kw) & ev
    warned = (fc.gap_p90 > 0.05 * fc.demand_p50) & ev
    declared = (fc.gap_p50 > 0.05 * fc.demand_p50) & ev
    declared_3pm = ((corrected - fc.supply_p50) > 0.05 * corrected) & ev
    tp = int((real_gap & warned).sum())
    tp50 = int((real_gap & declared).sum())
    tp3 = int((real_gap & declared_3pm).sum())
    out = {
        "test_days": test_days,
        "demand_mape_p50": round(mape, 4),
        "demand_p10_p90_coverage": round(cover, 3),
        "evening_mae_kw_day_ahead": round(mae_ev, 1),
        "evening_mae_kw_after_intraday_rls": round(mae_ev_corr, 1),
        "evening_gap_hours_real": int(real_gap.sum()),
        "evening_gap_hours_warned": int(warned.sum()),
        "alert_p90_recall": round(tp / max(int(real_gap.sum()), 1), 3),
        "alert_p90_precision": round(tp / max(int(warned.sum()), 1), 3),
        "declare_p50_recall": round(tp50 / max(int(real_gap.sum()), 1), 3),
        "declare_p50_precision": round(tp50 / max(int(declared.sum()), 1), 3),
        "declare_3pm_recall": round(tp3 / max(int(real_gap.sum()), 1), 3),
        "declare_3pm_precision": round(tp3 / max(int(declared_3pm.sum()), 1), 3),
        "band_widen_factor": round(radar.widen, 2),
        "causes": fc.cause[fc.cause != ""].value_counts().to_dict(),
    }
    last_day = fc[fc.index.normalize() == fc.index.normalize()[-1]]
    out["example_sun_hours_last_day"] = sun_hours(last_day)
    return out
