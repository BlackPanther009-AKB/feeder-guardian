"""
The detailed transformer area: one DT (200 kVA by default, see config.NetworkParams) and its low-voltage network,
solved as an unbalanced three-phase, four-wire power flow.

Model (kept simple enough to explain to a judge):
  * The DT is an ideal source behind its per-phase impedance. Its secondary
    neutral is earthed (0 V).
  * Overhead LT lines: radial branches of poles. Each span has a phase
    impedance and a neutral impedance. Mutual coupling between conductors is
    ignored, which is standard for a first-cut LV study.
  * Each home hangs on one phase of one pole through a service cable
    (phase + neutral). Homes are constant-power loads at power factor 0.95.
  * Solved by backward-forward sweep: currents summed from the homes back to
    the DT, then voltages computed from the DT outwards, repeated until the
    voltages stop changing. All time steps are solved at once.

Why the neutral matters: with unbalanced phases, current returns in the
neutral, which both wastes energy and shifts the neutral voltage. That is the
loss the Fix layer removes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from fg import config as C

A120 = np.exp(-2j * np.pi / 3)
PHASORS = np.array([1.0, A120, A120 ** 2])   # R, Y, B


@dataclass
class LVArea:
    pole_parent: np.ndarray      # (P,) parent pole index, -1 = the DT bus
    pole_branch: np.ndarray      # (P,) which LT branch
    home_pole: np.ndarray        # (H,) pole each home hangs on
    phase: np.ndarray            # (H,) true phase 0/1/2
    recorded_phase: np.ndarray   # (H,) phase in the DISCOM's records (often wrong)
    swappable: np.ndarray        # (H,) can a lineman move this home to another phase at its pole?
    cls_names: np.ndarray        # (H,) class of each home
    params: C.NetworkParams

    @property
    def n_homes(self) -> int:
        return int(self.home_pole.shape[0])

    @property
    def n_poles(self) -> int:
        return int(self.pole_parent.shape[0])


def build_area(params: C.NetworkParams = C.NETWORK, seed: Optional[int] = None,
               mix: Optional[dict] = None, record_error: float = 0.30) -> LVArea:
    rng = np.random.default_rng(params.seed if seed is None else seed)
    parents, branch = [], []
    for b in range(params.branches):
        for k in range(params.poles_per_branch):
            parents.append(-1 if k == 0 else len(parents) - 1)
            branch.append(b)
    P = len(parents)
    H = params.homes
    home_pole = rng.integers(0, P, H)
    phase = rng.choice(3, size=H, p=np.array(params.phase_bias) / sum(params.phase_bias))
    mix = mix or {"low": 0.57, "mid": 0.29, "upper": 0.09, "shop": 0.05}
    names = np.array(list(mix.keys()))
    cls_names = rng.choice(names, size=H, p=np.array(list(mix.values())) / sum(mix.values()))
    wrong = rng.random(H) < record_error
    recorded = np.where(wrong, (phase + rng.integers(1, 3, H)) % 3, phase)
    swappable = rng.random(H) >= params.non_swappable_share
    return LVArea(pole_parent=np.array(parents), pole_branch=np.array(branch), home_pole=home_pole,
                  phase=phase, recorded_phase=recorded, swappable=swappable, cls_names=cls_names,
                  params=params)


def upstream_series(steps: int, params: C.NetworkParams, rng: np.random.Generator,
                    rho: float = 0.9) -> np.ndarray:
    """Common-mode movement of the 11 kV supply (per unit), as an AR(1) process with a daily swing."""
    e = rng.standard_normal(steps) * params.upstream_sigma_pu * np.sqrt(1 - rho ** 2)
    x = np.zeros(steps)
    for t in range(1, steps):
        x[t] = rho * x[t - 1] + e[t]
    daily = 0.01 * np.sin(2 * np.pi * (np.arange(steps) % 48) / 48.0)
    return 1.0 + x + daily


@dataclass
class PFResult:
    v_home: np.ndarray        # (T, H) complex phase-to-neutral voltage at each home (V)
    v_bus: np.ndarray         # (T, 3) complex DT secondary phase voltages (V)
    i_dt: np.ndarray          # (T, 3) complex DT phase currents (A)
    i_dt_neutral: np.ndarray  # (T,) complex DT neutral current (A)
    loss_kw: np.ndarray       # (T,) total losses: DT copper + LT lines + neutral + service cables
    loss_neutral_kw: np.ndarray  # (T,) part of the losses in neutral conductors
    p_phase_kw: np.ndarray    # (T, 3) active power per phase at the DT
    iterations: int

    @property
    def v_home_mag(self) -> np.ndarray:
        return np.abs(self.v_home)


def power_flow(area: LVArea, p_kw: np.ndarray, phases: Optional[np.ndarray] = None,
               upstream_pu: Optional[np.ndarray] = None, pf: float = C.POWER_FACTOR,
               extra_kw: Optional[np.ndarray] = None, tol: float = 1e-6, max_iter: int = 50) -> PFResult:
    """
    p_kw:   (T, H) home demand in kW (negative = rooftop solar export)
    phases: (H,) phase of each home (default: the true phase). Pass a new array to test a rebalancing plan.
    extra_kw: (T, P, 3) optional unmetered load at poles (e.g. a hook connection) in kW.
    """
    prm = area.params
    T, H = p_kw.shape
    P = area.n_poles
    ph = area.phase if phases is None else phases
    up = np.ones(T) if upstream_pu is None else upstream_pu

    z_base = (np.sqrt(3) * prm.v_phase_noload) ** 2 / (prm.dt_kva * 1e3)
    r_dt = prm.dt_r_pu * z_base
    x_dt = np.sqrt(max(prm.dt_z_pu ** 2 - prm.dt_r_pu ** 2, 0)) * z_base
    z_dt = r_dt + 1j * x_dt
    z_line = (prm.line_r_ohm_km + 1j * prm.line_x_ohm_km) * prm.span_km
    z_n = (prm.neutral_r_ohm_km + 1j * prm.neutral_x_ohm_km) * prm.span_km
    z_sd = prm.service_r_ohm_km * prm.service_len_km     # resistive service cable, each conductor

    tanphi = np.tan(np.arccos(pf))
    # loads at power factor pf; net export (rooftop solar) at unity power factor
    s_home = (p_kw + 1j * np.maximum(p_kw, 0.0) * tanphi) * 1e3
    v_src = prm.v_phase_noload * up[:, None] * PHASORS[None, :]         # (T,3)

    # home -> (pole, phase) incidence, as flat index pole*3+phase
    flat = area.home_pole * 3 + ph
    order = np.arange(P)[::-1]            # children always have higher index than parents

    v_pole = np.broadcast_to(v_src[:, None, :], (T, P, 3)).copy()
    vn_pole = np.zeros((T, P), dtype=complex)
    v_home = v_src[:, ph]                  # initial guess, (T,H)
    s_extra = None
    if extra_kw is not None:
        s_extra = (extra_kw + 1j * np.abs(extra_kw) * tanphi) * 1e3
    it = 0
    for it in range(1, max_iter + 1):
        i_home = np.conj(s_home / v_home)                                # (T,H)
        inj = np.zeros((T, P * 3), dtype=complex)
        for t_idx in range(T):
            inj[t_idx] = np.bincount(flat, weights=i_home[t_idx].real, minlength=P * 3) + \
                1j * np.bincount(flat, weights=i_home[t_idx].imag, minlength=P * 3)
        inj = inj.reshape(T, P, 3)
        if s_extra is not None:
            inj = inj + np.conj(s_extra / (v_pole - vn_pole[:, :, None]))
        # backward sweep: branch current into each pole = own injection + children
        i_br = inj.copy()
        for p in order:
            par = area.pole_parent[p]
            if par >= 0:
                i_br[:, par, :] += i_br[:, p, :]
        i_dt = np.zeros((T, 3), dtype=complex)
        for p in range(P):
            if area.pole_parent[p] < 0:
                i_dt += i_br[:, p, :]
        in_br = -i_br.sum(axis=2)                                        # neutral, away from DT
        # forward sweep
        v_bus = v_src - z_dt * i_dt
        new_v = np.empty_like(v_pole)
        new_vn = np.empty_like(vn_pole)
        for p in range(P):
            par = area.pole_parent[p]
            vp = v_bus if par < 0 else new_v[:, par, :]
            vnp = np.zeros(T, dtype=complex) if par < 0 else new_vn[:, par]
            new_v[:, p, :] = vp - z_line * i_br[:, p, :]
            new_vn[:, p] = vnp - z_n * in_br[:, p]
        v_home_new = (new_v[:, area.home_pole, ph] - new_vn[:, area.home_pole]) - 2 * z_sd * i_home
        delta = np.max(np.abs(v_home_new - v_home)) / prm.v_phase_nominal
        v_pole, vn_pole, v_home = new_v, new_vn, v_home_new
        if delta < tol:
            break

    loss_line = (np.abs(i_br) ** 2).sum(axis=(1, 2)) * z_line.real
    loss_neutral = (np.abs(in_br) ** 2).sum(axis=1) * z_n.real
    loss_service = 2 * (np.abs(i_home) ** 2).sum(axis=1) * z_sd
    loss_dt = (np.abs(i_dt) ** 2).sum(axis=1) * r_dt
    loss = (loss_line + loss_neutral + loss_service + loss_dt) / 1e3
    p_phase = (v_bus * np.conj(i_dt)).real / 1e3
    return PFResult(v_home=v_home, v_bus=v_bus, i_dt=i_dt, i_dt_neutral=i_dt.sum(axis=1) * -1,
                    loss_kw=loss, loss_neutral_kw=loss_neutral / 1e3, p_phase_kw=p_phase, iterations=it)


def imbalance_ratio(i_dt: np.ndarray) -> np.ndarray:
    """Hottest phase current / average phase current, per time step."""
    mag = np.abs(i_dt)
    return mag.max(axis=1) / np.maximum(mag.mean(axis=1), 1e-9)


def meter_voltage_reading(v_home_mag: np.ndarray, params: C.NetworkParams, rng: np.random.Generator) -> np.ndarray:
    """What a smart meter's load survey would log: noisy and rounded to its resolution."""
    noisy = v_home_mag + rng.standard_normal(v_home_mag.shape) * params.meter_noise_v
    return np.round(noisy / params.meter_resolution_v) * params.meter_resolution_v
