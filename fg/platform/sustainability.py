"""
The sustainability ledger: carbon and money, computed from simulation results
(never typed in by hand).

  * Losses avoided by rebalancing x grid emission factor = tCO2 avoided.
  * Evening flexibility delivered, valued at what a 2-hour grid battery would cost.
  * Energy moved into Sun Hours, valued at the evening-minus-solar price gap.
    It counts as carbon saved only where midday solar would otherwise be curtailed.
"""
from __future__ import annotations

from typing import Dict

from fg import config as C


def ledger(loss_kw_saved_mean: float, flexibility_kw: float, shifted_kwh_per_event: float = 0.0,
           events_per_year: int = C.ECON.events_per_year, econ: C.Economics = C.ECON,
           curtailed_solar_share: float = 0.0) -> Dict:
    """
    loss_kw_saved_mean: average kW of losses removed by rebalancing (from rebalance.evaluate)
    flexibility_kw:     average kW of evening reduction the Share layer delivers per feeder
    shifted_kwh_per_event: energy moved from the evening to Sun Hours, per event
    """
    loss_mwh_year = loss_kw_saved_mean * 8760 / 1000.0
    co2_losses = loss_mwh_year * econ.emission_factor_t_per_mwh
    bess_equiv = flexibility_kw / 1000.0 * econ.bess_inr_per_mw_month * 12
    shifted_mwh = shifted_kwh_per_event * events_per_year / 1000.0
    shift_value = shifted_mwh * 1000 * (econ.evening_price_inr_per_kwh - econ.solar_price_inr_per_kwh)
    co2_shift = shifted_mwh * curtailed_solar_share * econ.emission_factor_t_per_mwh
    return {
        "losses_avoided_mwh_per_year": round(loss_mwh_year, 2),
        "co2_avoided_t_per_year_from_losses": round(co2_losses, 2),
        "loss_value_inr_per_year": round(loss_mwh_year * 1000 * econ.energy_cost_inr_per_kwh, 0),
        "flexibility_kw": round(flexibility_kw, 1),
        "battery_equivalent_inr_per_year": round(bess_equiv, 0),
        "sun_hours_shift_value_inr_per_year": round(shift_value, 0),
        "co2_avoided_t_per_year_from_shift": round(co2_shift, 2),
        "emission_factor_t_per_mwh": econ.emission_factor_t_per_mwh,
        "note": "Shift counts as carbon saved only for the share of midday solar that would otherwise be curtailed.",
    }


def unit_economics(connections: int = 3150, econ: C.Economics = C.ECON,
                   curtailed_kwh_per_event: float = 1176.0, failures_avoided: float = 0.67,
                   loss_value_inr: float = 108_000) -> Dict:
    """Per feeder per year: the round 1 model, with every input exposed."""
    platform = econ.platform_inr_per_conn_year * connections
    mitra = econ.mitra_inr_per_conn_month * connections * 12
    rebates = econ.events_per_year * curtailed_kwh_per_event * econ.rebate_inr_per_kwh
    cost = platform + mitra + rebates
    savings = failures_avoided * econ.dt_failure_cost_inr + loss_value_inr
    return {"platform_inr": round(platform), "mitra_inr": round(mitra), "rebates_inr": round(rebates),
            "total_cost_inr": round(cost), "cost_per_connection_inr": round(cost / connections, 1),
            "hard_savings_inr": round(savings), "net_inr": round(savings - cost)}
