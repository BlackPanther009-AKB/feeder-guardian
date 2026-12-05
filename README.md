# Feeder Guardian

**Live demo: https://feeder-guardian.vercel.app**

**Share the shortfall, not the dark.** When an Indian city is short of power in the evening, the
utility switches whole transformers off in rotation, often the poorest areas first. Feeder Guardian
instead sets one fair power limit for the district and sends it as a Lifeline stage
(Stage 1 to 4: 2 / 1.5 / 1 / 0.5 kW) to each home's own smart meter. Every home stays connected:
lights, fans, the fridge and phone charging always stay on.

This repository is a Python simulation that tests the idea on a model district (3 feeders,
60 transformers, 9,450 connections) against two of today's methods, even rotation and
poorest-first, over 1,000 simulated summers, plus a static website that shows the results.

Schneider Electric Yuva Yodha Energy Tech Hackathon 2026, Challenge 03 (grid reliability).
Team Feeder Guardian, IIT Gandhinagar.

---

## Key results

1,000 simulated summers, 30 shortfall evenings each. Values are the median summer (P50) with the
range from P10 to P90 in brackets. Every number is read from `results/results.json` and
`results/results_tuned_meter.json`.

| Per summer (meter as specified) | Feeder Guardian | Even rotation | Poorest-first |
|---|---|---|---|
| Most connections switched off at once | 0 (0–0) | 4,252 (3,620–4,883) | 5,829 (5,200–6,616) |
| Essential-supply hours lost per connection | 0.71 (0.61–0.81) | 11.22 (9.72–12.87) | 19.58 (17.13–22.01) |
| Low-income share of dark hours | 0% (0%–0%) | 51% (51%–51%) | 81% (79%–82%) |
| Evenings where every 15-min block met the limit | 100% (100%–100%) | 23% (13%–33%) | 57% (47%–70%) |
| Restart peak above a normal evening, worst evening (15-min) | 1.8% (1.1%–3.0%) | 9.1% (6.9%–12.1%) | 6.5% (4.9%–9.0%) |
| Transformer overload (DT-minutes) | 32 (12–61) | 34,240 (31,088–37,179) | 14,972 (12,556–17,764) |

| Feeder Guardian only | Meter as specified | Tuned meter |
|---|---|---|
| Relay operations per meter per year, average | 9.4 (8.1–10.7) | 4.8 (4.2–5.6) |
| Relay operations per meter per year, worst meter | 190 (166–226) | 100 (86–116) |
| Homes following the stage tripped by a spike, per evening | 2.3% (2.1%–2.4%) | 1.8% (1.7%–2.0%) |
| Hours without supply per year, homes that follow the stage | 0.06 (0.05–0.06) | 0.03 (0.03–0.04) |
| Low-income homes that change anything, per evening | 3.0% (2.4%–4.1%) | 3.0% (2.3%–4.3%) |
| Curtailed energy from the top fifth of users | 78% (77%–79%) | 78% (78%–79%) |
| Rebates paid per summer (INR) | 237,394 (207,431–270,562) | 246,147 (216,030–280,232) |
| Energy held back after the window vs during it | 23% (21%–25%) | 22% (20%–24%) |

| Design target | Meter as specified | Tuned meter |
|---|---|---|
| No connection switched off by the utility, shortfalls up to 50% (= 0) | 0 (p90) met | 0 (p90) met |
| Events where the 15-min limit was met in every block (>= 95%) | 100.0% (p50) met | 100.0% (p50) met |
| Compliant homes tripped by spikes (nuisance), mean per event (< 5%) | 2.3% (p50) met | 1.8% (p50) met |
| Relay operations per meter per year, average (< 30) | 9.38 (p50) met | 4.85 (p50) met |
| Relay operations per meter per year, worst meter (< 240) | 226 (p90) met | 116 (p90) met |
| Restart peak above a normal evening's (15-min blocks), worst event of the summer (<= +2%) | 1.8% (p50) met | 1.5% (p50) met |
| Restart peak above a normal evening's (1-min), worst event of the summer (<= +3%) | 2.2% (p50) met | 1.8% (p50) met |
| Low-income homes that change anything, mean per event (< 5%) | 3.0% (p50) met | 3.0% (p50) met |

**What the simulation found**

1. **Nobody is switched off by the utility.** In every simulated evening up to a 50% shortfall, no
   connection goes dark. On the worst evening of a typical summer, even rotation leaves 4,252
   connections dark and poorest-first 5,829.
2. **A 20% shortfall needs only Stage 1, on 14 of the 60 transformers.** The other 46 are not
   touched; Stage 2 first appears at about a 40% shortfall. A home with a 1.5-ton AC, the fridge,
   fans and lights is over 2 kW, so most AC homes switch the AC off at Stage 1. Low-income homes
   change nothing at 20%.
3. **A day-ahead plan alone is not enough.** With a 3% forecast error, only 90% of 20 test evenings
   met the limit in every 15-minute block. Checking the substation load every 5 minutes and
   tightening or loosening transformers brings that to 100%.
4. **The restart is staggered.** On one 25% evening, lifting every limit at once gave a peak 12%
   above a normal evening; a two-step staggered release with a soft 3 kW landing gave 1.8%.
5. **We recommend the tuned meter setting** (3 minutes over the limit before it trips, then lockout
   to the end of the stage). The busiest meter switches 100 times in a typical summer instead of
   190. Homes that follow the stage lose about 0.03 hours a year to brief spikes: almost zero, not
   zero.
6. **No rebate in an evening a home's own meter tripped.** Its receipt explains why and how to earn
   the rebate next time.
7. **Fix the phases first (on our test transformer).** With 14 days of 30-minute meter data, phase
   identification was right for every home; 7 service-wire moves cut the neutral current by 90%,
   evening losses by 23%, and freed 28 points of transformer capacity. Lowering the transformer's
   tap before rebalancing would put 28% of evening voltage readings under the limit.

## The website

Six pages, each with its own address: the same evening twice in a 3D city (`/`), one home's
evening (`/household`), the control room (`/control-room`), the phase map (`/phase-map`), the
results (`/results`) and how it works (`/how-it-works`). The chosen shortfall travels in the
address (`?gap=20`). The site only reads the data files in `web/public/data`, written by the
simulation; it never computes a number of its own.

## How to run (Windows, PowerShell)

You need Python 3.10 or newer (tested on 3.10 and 3.13) and Node.js 22 or newer.

**The simulation**
```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
pytest -m "not slow"                # the fast tests, under a minute
python -m fg all --quick            # every part once at small sizes, a few minutes
```
`fg all --quick` writes its outputs to `results/` and never replaces `results.json` or
`results_tuned_meter.json` (only `python -m fg montecarlo` writes those).

**The website**
```powershell
cd web
npm ci                              # install the exact package versions
npm run dev                         # http://localhost:5173
npm test                            # the data decoders and the display checks
npm run build                       # the static site in web/dist
npm run preview                     # serve that build at http://localhost:4173
```

**Deploy on Vercel:** import the repository and set Root Directory to `web`. The framework (Vite),
build command (`npm run build`) and output folder (`dist`) are in `web/vercel.json`, which also sends
every page address to the app. No server and no environment variables are needed.

**The full results again (optional, about 11 core-hours)**
```powershell
python -m fg montecarlo --summers 1000 --workers 8                 # results/results.json
python -m fg montecarlo --summers 1000 --workers 8 --meter tuned   # results/results_tuned_meter.json
python -m fg report                                                # charts and a summary in results/
python -m fg web-export                                            # the website's data in web/public/data
```

**Other commands**

| Command | What it shows |
|---|---|
| `python -m fg event` | one evening, the three methods side by side |
| `python -m fg demo-data` | the data behind each demo screen, with preview images |
| `python -m fg phase-id` / `rebalance` / `twin` / `health` | the Fix layer: phases, rebalancing, network twin, transformer health |
| `python -m fg forecast` / `battery` / `economics` / `messages` | gap forecast, shared battery, money and carbon, household messages |
| `python -m fg headend-demo` / `api` | signed stage commands and the meter mapping; an HTTP API (needs FastAPI) |

`python -m fg -h` lists every command.

## What is in this folder

```
fg/             the simulation (Python package)
  world/        the simulated district: homes and appliances, network, smart meters
  platform/     Feeder Guardian itself: optimiser, head-end, phase identification, rebalancing,
                transformer health, forecast, battery, ledger, messages (English and Hindi)
  engine.py     one evening, three methods; montecarlo.py: many summers; baselines.py: today's methods
  report.py     charts and summary; demo.py and web_export.py: the data for the website
  config.py     every assumption, tagged [blueprint], [source] or [assumption]
tests/          pytest suite (fast: pytest -m "not slow"; everything: pytest)
results/        results.json and results_tuned_meter.json: the final 1,000-summer results
web/            the website (Vite, React, TypeScript, three.js)
  src/          pages, sections, charts and the 3D city
  public/       data/ (written by python -m fg web-export), figures/, favicon.svg, share.png
  vercel.json   the Vercel settings
requirements.txt, pytest.ini, LICENSE, README.md, .gitignore
```

## Limitations

* **Everything is simulated.** Homes, appliances, behaviour and networks are models with stated
  assumptions (`fg/config.py`); the numbers become evidence once calibrated with real smart-meter,
  outage and survey data.
* **Our own power-flow solver** (an unbalanced backward-forward sweep without mutual coupling) is not
  yet cross-checked against pandapower or OpenDSS.
* **The platform reads the simulated world directly** for readings; the head-end boundary is
  enforced for commands only.
* **The gap forecast** is trained on synthetic history.
* **Fix-layer results are for one simulated transformer** and change with how unbalanced a real one is.
* **The website shows one simulated evening per shortfall level** (tuned meter); the ranges across
  summers are on its results page. It has been checked in desktop and phone browser sizes, not yet
  on real phones.

## Licence and credits

MIT licence (see `LICENSE`).

Python libraries: NumPy, pandas, SciPy (with the HiGHS solver), scikit-learn, Matplotlib, pytest;
optional FastAPI, Uvicorn, httpx. Website: React, three.js, react-three-fiber, drei, Motion, Vite,
Vitest (MIT); fonts Instrument Serif, Geist Sans, Geist Mono and Noto Sans Devanagari (SIL Open Font
License, via Fontsource); the isometric figures were drawn with the anatomy figure kit (MIT).
Methods: backward-forward sweep power flow; non-negative least squares phase identification;
mixed-integer programming; IEEE C57.91 transformer thermal model; CUSUM change detection; quantile
gradient boosting with conformal calibration; recursive least squares.
