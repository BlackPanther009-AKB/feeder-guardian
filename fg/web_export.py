"""
Export everything the website (web/) shows into web/public/data/.

The site draws; it never computes or invents a number. Every value it shows comes from
here, and everything here comes from fg/demo.py (the screens' data layer) or results/*.json.

    python -m fg web-export                     # all scenarios, 10% to 50% in 5% steps
    python -m fg web-export --shortfalls 0.2    # one scenario (quick check)

Files (format version FORMAT, decoders in web/src/data/decode.ts):

  manifest.json         label "simulated district", generation time, engine version, git hash, seeds,
                        run sizes, stages, the scenario list with file sizes
  layout.json           the 3D city: every home (position, footprint, floors, class, feeder, DT,
                        critical), DTs, the substation and the three feeder lines
  scenario_<pct>.json   one evening at that shortfall (tuned meter): per-home status frames for
                        Feeder Guardian, even rotation and poorest-first; counters, district load,
                        DT loading and stage per minute; cockpit; example households (EN + HI)
  results.json          Monte Carlo metrics (P10/P50/P90) and targets for both meter settings
  depth_sweep.json      dark connections vs shortfall (from `python -m fg report`)
  fix.json              the Fix layer: phase map, work order, before/after numbers, ageing, solar

Status frames are packed 2 bits per home (home i in byte i >> 2, bits 2 * (i & 3)), one frame per
minute, each frame XOR-ed with the previous packed frame (frame 0 as is), then base64. Homes are in
district order, which is sorted by DT, so most bytes repeat and gzip well.
Byte grids (DT loading, DT stage) are row-major uint8 [frame][dt], base64.
"""
from __future__ import annotations

import base64
import gzip
import json
import subprocess
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np

from fg import __version__
from fg import config as C
from fg import demo

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
OUT = ROOT / "web" / "public" / "data"

FORMAT = 1
SHORTFALLS = tuple(round(0.10 + 0.05 * k, 2) for k in range(9))      # 10% ... 50%
BASELINES = ("rotation", "poorest_first")
SIDES = ("lifeline",) + BASELINES
CLASS_CODES = ("low", "mid", "upper", "shop")
LAYOUT_SEED = 7
DEMO_SEED = 5                       # demo.run_demo_event default
PHASE_MAP_SEED = 11                 # demo.phase_map default
DEMO_METER = "tuned"                # the setting Feeder Guardian recommends (README, findings)
SCENARIO_GZIP_BUDGET = 1_500_000    # bytes per scenario, gzipped

# DT stage codes per minute (from the limit every home's meter is holding)
STAGE_FROM_LIMIT = {C.NORMAL_THRESHOLD_KW: 0, **{s.limit_kw: s.number for s in C.STAGES}}
SOFT_LANDING_CODE = 5               # the soft 3 kW landing after the stage ends


# ---------------------------------------------------------------------------
# Packing (mirrored by web/src/data/decode.ts)
# ---------------------------------------------------------------------------
def pack_status(frames: np.ndarray) -> str:
    """(F, N) values 0..3 -> base64 of XOR-delta 2-bit frames."""
    frames = np.asarray(frames, dtype=np.uint8)
    if frames.ndim != 2 or frames.size and frames.max() > 3:
        raise ValueError("status frames must be (F, N) with values 0..3")
    F, N = frames.shape
    B = (N + 3) // 4
    padded = np.zeros((F, B * 4), dtype=np.uint8)
    padded[:, :N] = frames
    q = padded.reshape(F, B, 4)
    packed = (q[:, :, 0] | (q[:, :, 1] << 2) | (q[:, :, 2] << 4) | (q[:, :, 3] << 6)).astype(np.uint8)
    delta = packed.copy()
    delta[1:] ^= packed[:-1]
    return base64.b64encode(delta.tobytes()).decode("ascii")


def unpack_status(b64: str, n_frames: int, n_homes: int) -> np.ndarray:
    """Inverse of pack_status (used by the tests; the site has its own TypeScript copy)."""
    B = (n_homes + 3) // 4
    delta = np.frombuffer(base64.b64decode(b64), dtype=np.uint8).reshape(n_frames, B)
    packed = np.bitwise_xor.accumulate(delta, axis=0)
    out = np.stack([(packed >> (2 * k)) & 3 for k in range(4)], axis=2).reshape(n_frames, B * 4)
    return out[:, :n_homes].astype(np.uint8)


def pack_bytes(grid: np.ndarray) -> str:
    """(F, D) values 0..255 -> base64, row-major."""
    g = np.asarray(grid)
    if g.size and (g.min() < 0 or g.max() > 255):
        raise ValueError("byte grid values must be 0..255")
    return base64.b64encode(np.ascontiguousarray(g, dtype=np.uint8).tobytes()).decode("ascii")


def unpack_bytes(b64: str, n_rows: int, n_cols: int) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype=np.uint8).reshape(n_rows, n_cols)


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------
def _plain(o):
    """numpy -> plain Python, recursively (floats kept as they are)."""
    if isinstance(o, dict):
        return {str(k): _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    if isinstance(o, np.ndarray):
        return _plain(o.tolist())
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, float) and not np.isfinite(o):
        return None
    return o


def _r(a, digits: int = 2) -> List:
    return [None if v is None else round(float(v), digits) for v in a]


def _write(path: Path, obj: Dict) -> Dict:
    text = json.dumps(_plain(obj), ensure_ascii=False, separators=(",", ":"))
    raw = text.encode("utf-8")
    path.write_bytes(raw)
    return {"file": path.name, "bytes": len(raw), "gzip_bytes": len(gzip.compress(raw, 9))}


def _git_hash() -> Optional[str]:
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                           timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "fg", "tests"], cwd=ROOT, capture_output=True,
                               text=True, timeout=10).stdout.strip()
        return (h + ("-dirty" if dirty else "")) or None
    except (OSError, subprocess.SubprocessError):
        return None


# ---------------------------------------------------------------------------
# Layout: the 3D city (presentation only; it changes no simulation input)
# ---------------------------------------------------------------------------
# Plot pitch and street width per neighbourhood (world units; 1 unit ~ 10 m, schematic).
# Affluent: bigger, spaced homes. Mixed: medium. Low-income: dense, small homes.
NEIGHBOURHOODS = {
    0: {"pitch": 1.75, "street": 3.0, "jitter": 0.22, "turn": 0.10},
    1: {"pitch": 1.30, "street": 2.4, "jitter": 0.12, "turn": 0.05},
    2: {"pitch": 0.98, "street": 1.7, "jitter": 0.04, "turn": 0.0},
}
# footprint (share of the pitch, capped) and floors per class
BUILDINGS = {"upper": (1.30, (2, 2, 3)), "mid": (1.00, (2, 3, 3, 4)), "low": (0.74, (1, 1, 1, 2)),
             "shop": (1.05, (1, 1, 2))}
CELLS = 13                         # each DT block is 13 x 13 plots, the DT in the centre plot
DT_COLS, DT_ROWS = 4, 5
NEIGHBOURHOOD_GAP = 10.0
SUBSTATION_Z = 18.0
FLOOR_H = 0.42


def city_layout(seed: int = LAYOUT_SEED) -> Dict:
    d = demo._district()
    rng = np.random.default_rng(seed)
    n = d.n
    hx, hz = np.zeros(n), np.zeros(n)
    hw, hd, hr = np.zeros(n), np.zeros(n), np.zeros(n)
    floors = np.ones(n, dtype=int)
    dt_x, dt_z = np.zeros(d.n_dt), np.zeros(d.n_dt)
    cls = d.cls_names

    # neighbourhood sizes, then left-to-right placement, fronts aligned at z = 0
    sizes = {}
    for f, nb in NEIGHBOURHOODS.items():
        block = CELLS * nb["pitch"]
        sizes[f] = (DT_COLS * block + (DT_COLS - 1) * nb["street"], DT_ROWS * block + (DT_ROWS - 1) * nb["street"])
    total_w = sum(w for w, _ in sizes.values()) + NEIGHBOURHOOD_GAP * (len(sizes) - 1)
    left = -total_w / 2
    feeders = []
    centre = (CELLS - 1) / 2
    cells = [(r, c) for r in range(CELLS) for c in range(CELLS) if (r, c) != (CELLS // 2, CELLS // 2)]
    ring = np.array([min(r, c, CELLS - 1 - r, CELLS - 1 - c) for r, c in cells])
    for f, nb in NEIGHBOURHOODS.items():
        p, s = nb["pitch"], nb["street"]
        block = CELLS * p
        W, D = sizes[f]
        x0 = left
        dts = np.flatnonzero(d.dt_feeder == f)
        taps = []
        for k, j in enumerate(dts):
            col, row = k % DT_COLS, k // DT_COLS
            bx = x0 + col * (block + s)                    # block's west edge
            bz = -(row * (block + s)) - block              # block's north edge (front row is row 0)
            cx, cz = bx + block / 2, bz + block / 2
            dt_x[j], dt_z[j] = cx, cz
            homes = np.flatnonzero(d.dt == j)
            if homes.size > len(cells):
                raise ValueError("more connections on a DT than plots in its block")
            # shops on the street-facing outer ring, everyone else shuffled over the remaining plots
            order = np.argsort(ring + rng.uniform(0, 0.5, ring.size), kind="stable")
            shops = homes[cls[homes] == "shop"]
            others = rng.permutation(homes[cls[homes] != "shop"])
            chosen = order[: homes.size]
            outer_first = chosen[: shops.size]
            rest = rng.permutation(chosen[shops.size:])
            for i, cell in zip(np.concatenate([shops, others]), np.concatenate([outer_first, rest])):
                r, c = cells[int(cell)]
                jx, jz = rng.uniform(-nb["jitter"], nb["jitter"], 2) * p
                hx[i] = bx + (c + 0.5) * p + jx
                hz[i] = bz + (r + 0.5) * p + jz
                share, fl = BUILDINGS[str(cls[i])]
                size = min(share * p * 0.62, p * 0.84)
                hw[i] = size * rng.uniform(0.85, 1.1)
                hd[i] = size * rng.uniform(0.8, 1.05)
                floors[i] = int(rng.choice(fl))
                hr[i] = rng.uniform(-nb["turn"], nb["turn"])
            taps.append([round(x0 + W / 2, 2), round(cz, 2), round(cx, 2), round(cz, 2)])
        spec = d.feeder_specs[f]
        trunk_x = x0 + W / 2
        feeders.append({
            "index": f, "id": spec.feeder_id, "name": spec.name, "dt_kva": float(spec.dt_kva),
            "bounds": {"min_x": round(x0, 2), "max_x": round(x0 + W, 2), "min_z": round(-D, 2), "max_z": 0.0},
            "label": [round(trunk_x, 2), 3.0],
            "trunk": [[0.0, SUBSTATION_Z], [round(trunk_x, 2), 6.0], [round(trunk_x, 2), 0.0],
                      [round(trunk_x, 2), round(-D + CELLS * p / 2, 2)]],
            "taps": taps,
        })
        left += W + NEIGHBOURHOOD_GAP

    return {
        "format": FORMAT,
        "note": "Schematic 3D layout of the simulated district (not real geography). 1 unit is about 10 m.",
        "n_homes": int(n), "n_dts": int(d.n_dt),
        "class_names": list(CLASS_CODES),
        "floor_height": FLOOR_H,
        "homes": {
            "x": _r(hx), "z": _r(hz), "w": _r(hw), "d": _r(hd), "rot": _r(hr),
            "floors": floors.tolist(),
            "cls": [CLASS_CODES.index(str(c)) for c in cls],
            "feeder": d.feeder.tolist(), "dt": d.dt.tolist(),
            "critical": d.critical.astype(int).tolist(),
        },
        "dts": {"x": _r(dt_x), "z": _r(dt_z), "feeder": d.dt_feeder.tolist(), "kva": d.dt_kva.tolist()},
        "substation": {"x": 0.0, "z": SUBSTATION_Z},
        "feeders": feeders,
    }


# ---------------------------------------------------------------------------
# One scenario (one shortfall level)
# ---------------------------------------------------------------------------
def _frames(trace: Dict) -> np.ndarray:
    T = trace["state"].shape[0]
    return np.stack([demo._status(trace, t) for t in range(T)]).astype(np.uint8)


def _counter_series(frames: np.ndarray, cls: np.ndarray) -> Dict[str, List[int]]:
    rows = [demo._counters(fr, cls) for fr in frames]
    return {k: [r[k] for r in rows] for k in rows[0]}


def _dt_loading(trace: Dict, district) -> np.ndarray:
    """(T, D) percent of each DT's rating (kW drawn / (kVA x power factor)), capped at 255."""
    starts = np.flatnonzero(np.r_[True, np.diff(district.dt) != 0])
    kw = np.add.reduceat(trace["drawn"], starts, axis=1)
    pct = np.rint(100.0 * kw / (district.dt_kva * C.POWER_FACTOR)[None, :])
    return np.clip(pct, 0, 255).astype(np.uint8)


def _dt_stage(trace: Dict, district) -> np.ndarray:
    """(T, D) stage code per DT per minute from the limits the meters hold: 0 none, 1-4 stage, 5 soft landing."""
    lim = np.asarray(trace["limit"], dtype=np.float64)
    code = np.full(lim.shape, SOFT_LANDING_CODE, dtype=np.int64)
    for value, c in STAGE_FROM_LIMIT.items():
        code[np.isclose(lim, value)] = c
    keep = ~district.critical
    T, D = lim.shape[0], district.n_dt
    counts = np.zeros((T, D, SOFT_LANDING_CODE + 1), dtype=np.int64)
    dt = district.dt[keep]
    for c in range(SOFT_LANDING_CODE + 1):
        counts[:, :, c] = np.stack([np.bincount(dt, weights=(code[t, keep] == c), minlength=D) for t in range(T)])
    return counts.argmax(axis=2).astype(np.uint8)


GROUP_WORDS = {"core": "lights, fans, TV, phone", "fridge": "fridge", "extra": "more lights and fans",
               "cooler": "air cooler", "ac1": "air conditioner", "ac2": "second air conditioner",
               "short": "iron, mixer, pump or washer"}


def _appliances(ev, home: int, limit_kw: Optional[float]) -> List[Dict]:
    """The home's appliance groups in priority order, and which fit under its limit at rated power
    (the engine's own rule, engine.allowed_groups, without the household's misjudgement)."""
    from fg.engine import allowed_groups
    from fg.world.loads import GROUPS
    rated = ev.district.rated[:, home:home + 1].astype(float)
    on = allowed_groups(rated, np.array([limit_kw if limit_kw else C.NORMAL_THRESHOLD_KW]))[:, 0]
    return [{"group": g, "words": GROUP_WORDS[g], "rated_kw": round(float(rated[k, 0]), 2),
             "owned": bool(rated[k, 0] > 0), "fits_under_limit": bool(on[k])} for k, g in enumerate(GROUPS)]


def _household(ev, home: int) -> Dict:
    en = demo.household(ev, home, "en")
    hi = demo.household(ev, home, "hi")
    s = en["series"]
    out = {k: v for k, v in en.items() if k not in ("series", "messages")}
    out["appliances"] = _appliances(ev, home, en["limit_kw"])
    out["series"] = {"would_draw_kw": _r(s["would_draw_kw"]), "tries_to_draw_kw": _r(s["tries_to_draw_kw"]),
                     "draws_kw": _r(s["draws_kw"]), "limit_kw": s["limit_kw"], "state": s["state"],
                     "meter_display": s["meter_display"]}
    out["messages"] = {"en": en["messages"], "hi": hi["messages"]}
    out["meter_display_same_in_hi"] = s["meter_display"] == hi["series"]["meter_display"]
    return out


def scenario(shortfall: float, meter: str = DEMO_METER) -> Dict:
    shortfall = round(float(shortfall), 2)
    evs = {b: demo.run_demo_event(shortfall, b, meter=meter) for b in BASELINES}
    ev = evs["rotation"]
    d = ev.district
    life = ev.life
    if not np.array_equal(life["state"], evs["poorest_first"].life["state"]):
        raise RuntimeError("Feeder Guardian's evening differs between the two baseline runs")
    traces = {"lifeline": life, "rotation": ev.base, "poorest_first": evs["poorest_first"].base}
    frames = {k: _frames(tr) for k, tr in traces.items()}
    T = life["state"].shape[0]
    tls = {b: demo.timeline(e) for b, e in evs.items()}
    sps = {b: demo.split_screen(e) for b, e in evs.items()}
    ck = demo.cockpit(ev)
    ck["live"] = {k: v for k, v in ck["live"].items() if k not in ("load_kw", "no_event_kw", "clock")}
    homes = demo.pick_homes(ev)
    pre, W = life["pre"], life["window"]
    tl = tls["rotation"]
    return {
        "format": FORMAT,
        "label": "simulated district",
        "shortfall": shortfall, "pct": int(round(shortfall * 100)), "meter": meter,
        "minutes": T, "window": [int(pre), int(pre + W)], "clock": tl["clock"],
        "start_clock": ev.start_clock, "window_min": int(W),
        "limit_kw": round(float(life["limit_kw"]), 1),
        "load_kw": {"lifeline": tl["load_kw"]["right"], "rotation": tl["load_kw"]["left"],
                    "poorest_first": tls["poorest_first"]["load_kw"]["left"], "no_event": tl["load_kw"]["no_event"]},
        "status": {k: pack_status(v) for k, v in frames.items()},
        "counters": {k: _counter_series(v, d.cls_names) for k, v in frames.items()},
        "dt_loading_pct": {k: pack_bytes(_dt_loading(tr, d)) for k, tr in traces.items()},
        "dt_stage": pack_bytes(_dt_stage(life, d)),
        "dt_stage_codes": {"0": "no limit", **{str(s.number): f"Stage {s.number}" for s in C.STAGES},
                           str(SOFT_LANDING_CODE): "soft landing"},
        "stage_by_dt_planned": life["dt_stage_planned"], "stage_by_dt_final": life["dt_stage_final"],
        "headline_stage": sps["rotation"]["right"]["headline_stage"],
        "dark_max_in_event": {"lifeline": ev.result["lifeline"]["connections_dark_max"],
                              **{b: evs[b].result[b]["connections_dark_max"] for b in BASELINES}},
        "summary": {"lifeline": tl["summary"]["right"], "rotation": tl["summary"]["left"],
                    "poorest_first": tls["poorest_first"]["summary"]["left"]},
        "titles": {"lifeline": "Feeder Guardian", **{b: demo.BASELINE_NAMES[b] for b in BASELINES}},
        "cockpit": ck,
        "households": {k: _household(ev, i) for k, i in homes.items()},
    }


# ---------------------------------------------------------------------------
# Results, depth sweep, Fix layer
# ---------------------------------------------------------------------------
def _read(name: str) -> Optional[Dict]:
    p = RESULTS / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def results_export() -> Dict:
    out = {"format": FORMAT, "label": "simulated district", "meters": {}}
    for key, name in (("spec", "results.json"), ("tuned", "results_tuned_meter.json")):
        r = _read(name)
        if r is None:
            continue
        out["meters"][key] = {k: r.get(k) for k in ("generated", "runtime_s", "summers", "events_per_summer",
                                                     "district", "settings", "metrics", "by_shortfall_depth",
                                                     "targets")}
    return out


def fix_export() -> Dict:
    pm = demo.phase_map(PHASE_MAP_SEED)
    ex = demo.fix_extras()
    return {"format": FORMAT, "label": "simulated district (one test DT area)", **pm, **ex}


def _settings() -> Dict:
    """The engine settings the site's sentences mention (meter timings, loop interval, rotation slot)."""
    from dataclasses import asdict
    from fg.engine import Settings
    s = Settings()
    return {"meter": {"spec": asdict(C.SPEC_METER), "tuned": asdict(C.TUNED_METER)},
            "feedback_every_min": s.feedback_every_min, "rotation_slot_min": s.slot_min,
            "stagger_min": s.stagger_min, "soft_landing_min": s.soft_landing_min, "soft_limit_kw": s.soft_limit_kw,
            "planning_margin": s.margin}


# ---------------------------------------------------------------------------
# Everything
# ---------------------------------------------------------------------------
def export(out_dir: Path = OUT, shortfalls: Iterable[float] = SHORTFALLS, log=print) -> Dict:
    t0 = time.time()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    log("layout ...")
    files["layout"] = _write(out_dir / "layout.json", city_layout())
    scen = []
    for s in shortfalls:
        t = time.time()
        sc = scenario(s)
        info = _write(out_dir / f"scenario_{sc['pct']}.json", sc)
        info.update(shortfall=sc["shortfall"], pct=sc["pct"], headline_stage=sc["headline_stage"])
        scen.append(info)
        demo.run_demo_event.cache_clear()             # each evening holds ~100 MB of traces
        log(f"scenario {sc['pct']}%: {info['gzip_bytes'] / 1e6:.2f} MB gzipped ({time.time() - t:.1f} s)")
    files["results"] = _write(out_dir / "results.json", results_export())
    sweep = _read("depth_sweep.json") or {"rows": []}
    files["depth_sweep"] = _write(out_dir / "depth_sweep.json", {"format": FORMAT, "label": "simulated district",
                                                                  **sweep})
    log("Fix layer ...")
    files["fix"] = _write(out_dir / "fix.json", fix_export())
    d = demo._district()
    res = results_export()["meters"]
    from fg.platform.messages import STAGE_WORDS
    manifest = {
        "format": FORMAT,
        "label": "simulated district",
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "engine_version": __version__,
        "git_hash": _git_hash(),
        "seeds": {"demo_event": DEMO_SEED, "layout": LAYOUT_SEED, "phase_map": PHASE_MAP_SEED},
        "demo_event": {"meter": DEMO_METER, "window_min": 120, "temp_c": 38.0, "start_clock": "19:00",
                       "baselines": list(BASELINES)},
        "run_size": {k: {"summers": v.get("summers"), "events_per_summer": v.get("events_per_summer"),
                         "generated": v.get("generated")} for k, v in res.items()},
        "district": {"connections": int(d.n), "dts": int(d.n_dt),
                     "low_income_connections": int((d.cls_names == "low").sum()),
                     "critical_connections": int(d.critical.sum()),
                     "feeders": [{"id": s.feeder_id, "name": s.name, "homes": s.homes, "shops": s.shops,
                                  "dts": s.n_dts, "dt_kva": s.dt_kva} for s in d.feeder_specs]},
        "stages": [{"number": s.number, "limit_kw": s.limit_kw, "words": {"en": s.plain_words,
                                                                           "hi": STAGE_WORDS["hi"][s.number]}}
                   for s in C.STAGES],
        "essential_floor_kw": C.ESSENTIAL_FLOOR_KW,
        "settings": _settings(),
        "status_names": demo.STATUS, "status_meaning": demo.STATUS_MEANING,
        "scenarios": scen,
        "files": files,
        "export_seconds": round(time.time() - t0, 1),
    }
    _write(out_dir / "manifest.json", manifest)
    log(f"done in {time.time() - t0:.0f} s -> {out_dir}")
    return manifest
