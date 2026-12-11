# Project Plan: Aruba Wind Power Prediction (v2)

*Updated 11 December 2026. Replaces the Tetouan plan and
`Aruba_Model_Handoff_Next_Steps.md` (10 Dec). Ignore both.*

## 0. Summary

- **What we predict:** the output of Aruba's **Vader Piet wind farm**
  (10 × Vestas V90-3.0 MW = 30 MW), **15 minutes ahead**, from our
  5-minute weather data and the farm's recent output.
- **Why this and not Tetouan:** the brief (`Aruba_Project.pdf`, RF-03)
  itself uses *"the Vader Piet wind farm, 30 MW"* as its example. It also
  asks us to *"create the dataset"*, and the weather file has no power
  column. Deriving wind power from wind speed is the intended task.
- **Already done:** weather ETL, data model, data analysis.
  **New (11 Dec):** Tetouan removed (C1). The target dataset is built
  (M1, M2): `src/build_wind_power.py` →
  `data/processed/wind/vader_piet_power.csv`, 3 figures, and a write-up
  in `docs/wind_model.md`. It reproduces the farm's published yearly
  output.
- **Deadlines:** **A6: Sunday 13 Dec 2026** (about 70–80% of the report
  plus data relationships; check the exact wording on the platform).
  **A7, final: 12 Jan 2027.**
- **Decisions needed:** section 7 lists 11 decisions with a
  recommendation for each. If nobody objects by Saturday, we go with the
  recommendations.

## 1. What changed and why

| Before (Tetouan plan) | Now (brief-compliant) |
|---|---|
| Real Moroccan city load, 2017, 10-min steps | Vader Piet wind output derived from Aruba weather, 2025–26, 5-min steps |
| 20-minute horizon | **15 minutes** (3 × 5 min), as the brief requires |
| Lags 10/20/30/60 min | **Lags 5/10/15/20 min** (brief minimum) plus extra windows |
| `energy_forecast_model.pkl` | **`modelo_aruba_energia.pkl` in the repo root** (strict name, RF-05) |
| Alert when load is high | **Alert when wind output is low** (RF-03, RF-06) |
| Aruba weather unused by the model | Aruba weather **is** the model input |

**Wording:** turbines *generate* electricity. The brief says
"consumption/generation" interchangeably. We model **generation**, and
section 7 (D1) says how demand could be added.

## 2. Brief requirements and how we meet them

| Requirement | What the brief asks | How we meet it | Status |
|---|---|---|---|
| RF-01 Ingestion and cleaning | Load JSON, sort by time, treat duplicates and inconsistent readings | `prepare_aruba_dataset.py`: 82,944 duplicates removed, ranges checked, gaps found | **Done** |
| RF-02 Feature engineering | Lags t-5/10/15/20 (*"needs to be more comprehensive"*); targets shifted +5/10/15/20; drop NaN from shifts; detect anomalies | `build_wind_power.py` (target) and `build_features.py` (rewritten): more lags, rolling windows, trend, weather, time features; spike filter (section 6) | To do |
| RF-03 Thresholds | Examples: under 15% of capacity (4,500 kW) critical, under 40% (12,000 kW) moderate; *exact* values from the **15th percentile** of the power column | Tiered alerts computed from the training data (D5) | To do |
| RF-04 Train and evaluate | Chronological 80/20, **no random K-Fold**, metrics **RMSE and R²** | `train_model.py`: baselines plus 3 models, validation inside the training part, one final test | To do |
| RF-05 Export | `modelo_aruba_energia.pkl` in the project root | Bundle: pipeline, feature list, thresholds, metadata (D8) | To do |
| RF-06 `predict.py` | Load the pkl, take one vector (weather + lags), predict t+15, print `[ALERT] Thermal/Solar Dispatch required in 15m` if under 500 kW, otherwise `[OK] stable operation` | Exactly that, plus the tier level | To do |
| 4.1c Streamlit | Load the pkl, enter or upload a record, show the t+15 prediction, visual alert under the threshold | `app.py`: form, CSV upload, test-set sample picker, scenario slider | To do |
| Deliverables | Work plan, deliveries at 25%, 60% and final, presentation, GitHub repo | Timeline in section 8 | Ongoing |
| 40% rubric | Dataset chapter: source criteria, **web scraping**, data linked to images, what we learn | Scrape the turbine and farm specs (D4). The wind approach gives us real scraping to describe | To do |

## 3. The turbines

| Item | Value | Source |
|---|---|---|
| Wind farm | **Vader Piet**, east coast, San Nicolaas area | GEM, Wikipedia |
| Coordinates | 12.4743 N, 69.8915 W | GEM |
| Turbines | **10 × Vestas V90-3.0 MW** | Wikipedia, power-technology.com |
| Capacity | 30 MW (matches the brief's example) | all sources |
| Hub height / rotor | 80 m / 90 m | South Pole PDD, Vestas |
| Commissioned | December 2009 | Wikipedia |
| Expected yearly output | 126.1 GWh/yr (≈ 48% capacity factor) | DHL / South Pole |
| Measured, Jun 2010 – May 2011 | Average capacity factor 41.5% (≈ 109 GWh/yr) | Informal analysis of EIA data |
| V90-3.0 operating range | Cut-in about 3.5–4 m/s, rated 15 m/s, cut-out 25 m/s; Aruba's grid is 60 Hz | Vestas specs |

Not confirmed:
- whether the proposed 15 MW Phase II was built;
- whether the farm has been repowered.

The Urirama second farm is listed as cancelled (GEM, 2021). We assume
**30 MW**, as the brief does.

## 4. Feasibility check (already run)

**Setup:**
- **Wind:** mean of the San Nicolaas and Savaneta stations, the two
  nearest coastal stations (about 4.5 and 7 km away).
- **Station height:** assumed 10 m, scaled to the 80 m hub.
- **Air density:** corrected from our pressure and temperature columns
  (mean 1.172 kg/m³).
- **Power curve:** V90-3.0 (Appendix A; now the scraped OEDB curve).
- **Losses:** 10%.

| Shear exponent α | GWh/yr | Capacity factor | Lowest output | P15 | Time under 4,500 kW | Time under 500 kW |
|---|---|---|---|---|---|---|
| 0.14 (textbook) | 77 | 29% | 2,929 kW | 5,723 kW | 3.6% | **0%** |
| **0.212 (calibrated)** | **117.5** | **45%** | 4,757 kW | 9,147 kW | **0%** | **0%** |
| Published | 109–126 | 41–48% | | | | |

Final values come from `build_wind_power.py`, after spike replacement.
Full details are in `docs/wind_model.md`.

**Three findings that shape the design:**

1. **The target is realistic.** With α ≈ 0.21 we land inside the
   published 109–126 GWh range.
2. **The brief's example thresholds never trigger on this data.** The
   lowest wind in the whole dataset is 12.2 km/h, which is above
   cut-in at hub height. So the farm never drops below about 4.7 MW: the
   500 kW alert (RF-06) and the 4,500 kW tier never fire in the whole
   year. This is why the brief says to take *exact* thresholds from the
   data (P15). See D5.
3. **"Do nothing" already scores R² = 0.98.** Persistence (output in
   15 min = output now) gets RMSE ≈ 476 kW and **R² ≈ 0.984**. Output
   changes by only about 200 kW per 15 minutes on average. A high R² on
   its own proves nothing. Every model must be reported **against
   persistence**: RMSE improvement %, i.e. the skill score
   `1 − RMSE_model / RMSE_persistence`.

## 5. Known data problems

1. **The weather looks simulated.** The temperature and humidity cycles
   are inverted relative to the sun, and rainfall is 2–3× Aruba's real
   average. Wind looks plausible. Results describe "the model on the
   provided data", not real Vader Piet output.
2. **Wind never calms** (minimum 12.2 km/h), hence finding 2 above.
3. **Station measurement height is unknown.** We assume 10 m and
   calibrate α (D3).
4. **Three multi-day gaps** (4–10 Jan, 30–31 Mar, 18–24 May 2026). Lags
   must not span them. Reindex to a full 5-minute grid, so lags across a
   gap become NaN and are dropped. This also satisfies RF-02's "remove
   NaN from offsets".
5. **Jumps at 22:00 UTC:** 18 wind jumps of 10–26 km/h where the
   generator seems to start a new daily block. These will be the largest
   forecast errors. Flag them and report them separately.
6. **Station spikes:** 3,624 wind readings are more than 15 km/h off the
   island median. Use them for the RF-02 anomaly step (section 6).
7. **Timestamps** are labelled UTC but behave like local time. We use
   them as recorded.

## 6. Pipeline design

Scripts follow our style:
- functions at the top, steps at the bottom, no `main()`;
- stop with a clear error when a check fails;
- print one success message.

```
DONE  src/prepare_aruba_dataset.py   weather ETL (RF-01)
DONE  src/build_data_model.py        stations / readings / time / gaps tables
DONE  src/analyze_dataset.py         EDA figures and tables
NEW   src/scrape_wind_sources.py     scrape farm + turbine specs → data/raw/wind/ (D4)
NEW   src/build_wind_power.py        weather → hub wind → density → power curve → farm MW
                                     → data/processed/wind/vader_piet_power.csv + wind_generation table
NEW   src/build_features.py          (rewrite) lags, windows, targets +5..+20, gap-aware, leakage check
NEW   src/train_model.py             split, baselines, models, metrics JSON, figures, exports the pkl
NEW   src/features.py                shared feature code used by train, predict and app (RNF-05)
NEW   modelo_aruba_energia.pkl       (repo root, RF-05)
NEW   predict.py                     (repo root, RF-06)
NEW   app.py                         (repo root, Streamlit)
NEW   tests/                         pytest: no leakage, chronological split, same input gives same output, bad input rejected
```

**Features (RF-02, "more comprehensive"):**
- **Lags of farm output:** t-5, t-10, t-15, t-20 (brief), plus t-30 and t-60.
- **Rolling windows of output:** mean, std, min and max over 15, 30 and
  60 min.
- **Trend:** change over 5 and 15 min (`P_t − P_{t−5}`, `P_t − P_{t−15}`).
- **Wind:** hub-height wind now, plus its lags and the 15-min change.
- **Wind direction:** sin and cos (never raw degrees).
- **Upwind context:** the Arikok and Hooiberg high stations.
- **Air density.**
- **Time:** hour of the target time as sin and cos.
- **Targets:** output at t+5, t+10, t+15 and t+20. The model in the pkl
  predicts **t+15**.

**Anomaly step:** Hampel-style filter. A station wind reading more than
k × MAD from the island median at that timestamp is replaced with the
rolling median. Log how many readings were replaced.

**Data relationships (A6):** the new `wind_generation` table
(timestamp → MW, hub wind, density) joins the existing `time` table on
`timestamp`. Add it to the ER diagram in `docs/data_model.md`.

## 7. Decisions: options and recommendations

| # | Decision | Options | **Recommendation** and why |
|---|---|---|---|
| D1 | What to predict | (a) Wind generation · (b) Island demand (needs a made-up demand model) · (c) Both, giving net load | **(a).** It matches the brief's Vader Piet example and uses our wind data directly. (c) is a stretch goal only if time remains: any demand series would be invented, so it adds risk to the report |
| D2 | Which wind drives the farm | (a) San Nicolaas only (nearest) · (b) Mean of San Nicolaas and Savaneta · (c) Island median | **(b).** Both are coastal and near the farm. Averaging two stations smooths point noise, as a 10-turbine farm does, and survives a spike at one station. (a) is the simpler fallback |
| D3 | Scaling to hub height | (a) Textbook α = 0.14 · (b) Calibrate α to the published output | **(b), α ≈ 0.21.** It lands in 109–126 GWh. Report (a) as a sensitivity case |
| D4 | Power curve and specs source, and the scraping requirement | (a) Type values from the Vestas PDF · (b) Download the curve from the windpowerlib / OpenEnergy turbine library · (c) Scrape farm facts from Wikipedia/GEM with requests + BeautifulSoup | **(c) + (b), with (a) as fallback.** The scraping is real and useful, which covers the rubric's "automation / web scraping" point honestly. First check that the library includes V90/3000. Every source is saved with a `SOURCE.md` |
| D5 | Alert thresholds | (a) Brief's fixed examples (500 / 4,500 / 12,000 kW) · (b) Data-driven from training data · (c) Inject simulated turbine outages so low thresholds can fire | **(b), with the 500 kW rule kept literally in `predict.py`.** **Moderate** = below P15 of training output (≈ 9.1 MW; the brief names P15). **Critical** = below P5 (≈ 7.5 MW). **Emergency** = below 500 kW: kept for RF-06, documented as "never reached in this dataset", and demonstrated with a hand-made input. Not (c): invented outages in the *training* data would be fabrication. Use them only as a Streamlit "what if" scenario |
| D6 | Models | Persistence · Linear regression · Random Forest · HistGradientBoosting | **All four.** Choose on a validation slice (last ~4 weeks of the training 80%), then test **once** on the final 20%. HistGradientBoosting is the likely winner |
| D7 | Horizons | One model for t+15 only · One model per horizon (+5/10/15/20) | **One per horizon** for the report table; t+15 goes in the pkl. Cheap, and shows how error grows with horizon |
| D8 | What the pkl contains | Bare model · Bundle | **Bundle:** `{pipeline, feature_columns, thresholds, horizon, trained_period, notes}`, so `predict.py` and the app can't drift. Avoid a huge Random Forest file (GitHub's 100 MB limit) |
| D9 | `predict.py` input | (a) One row of ready-made features (JSON/CSV) · (b) A window of recent raw readings | **(a)**, as the brief says "a test vector". Ship `sample_input.json` (normal) and `sample_alert.json` (triggers the alert) |
| D10 | Where root-level files go | Repo root · `aruba-energy-prediction/` | **Repo root** for the pkl, `predict.py` and `app.py` (the brief says "root of the project"). Pipeline code stays in `aruba-energy-prediction/src/` |
| D11 | What goes into A6 (Sunday) | (a) Design only · (b) Design plus the target dataset built, with 2–3 figures | **(b).** `build_wind_power.py` is a small script; real figures make the report concrete and show progress. If time runs out, (a) is acceptable |

## 8. Timeline

| When | Goal | Tasks |
|---|---|---|
| **Fri 11 – Sat 12 Dec** | Agree on the plan | Group agrees D1–D11. C1 (remove Tetouan). M1 (`build_wind_power.py`) and its figures |
| **Sun 13 Dec** | **A6 submission** | Report: data relationships (wind_generation ↔ time), dataset chapter updated for the wind target, problem analysis and design (pipeline, features, thresholds, model plan). Check the A6 wording on the platform |
| 14–20 Dec | Features and first results | S1 (scraping), M2 (calibration), M3 (features), M4 (baselines): first RMSE/R² table |
| 21–27 Dec | Model done | M5 (models + selection), M6 (thresholds + alert evaluation), export pkl, `predict.py` |
| 28 Dec – 3 Jan | App | `app.py` (Streamlit), tests, README run steps |
| 4–10 Jan | Final polish | Report: implementation, results, conclusions. Full run on a fresh clone. Presentation slides |
| **12 Jan 2027** | **A7, final submission** | Final checks against section 2 |

The holidays fall inside this window. Agree who is unavailable when.

## 9. Task list

Owners to be agreed. Suggested split:
- **Person A:** data and model (M-tasks).
- **Person B:** scraping, dataset chapter, threshold justification.
- **Person C:** `predict.py`, Streamlit, tests, presentation.

| ID | Task | Output | Suggested owner |
|---|---|---|---|
| C1 | ~~Remove Tetouan~~ **Done 11 Dec** | Clean repo | A |
| S1 | ~~`scrape_wind_sources.py`~~ **Done 11 Dec.** Wikipedia infobox (farm facts) + OEDB turbine library (turbine data, power curve); robots.txt checked, snapshots kept. GEM and wind-turbine-models.com refuse bots (403), so they are cited only. **Images:** 13 Commons photos with licence, author, date and camera location, linked to the farm and the nearest station (`farm_images.csv`). This covers the rubric's "data linked to images". Files are downloaded only if a contact is set (Wikimedia policy). Tested: 24 checks, including failure cases | `data/raw/wind/` + `SOURCE.md` | B |
| M1 | ~~`build_wind_power.py`~~ **Done 11 Dec.** Two-station wind, spike filter, hub height, density, power curve, ×10, losses | `vader_piet_power.csv`, `wind_generation` in `data_model.md`, 3 figures | A |
| M2 | ~~Calibrate α~~ **Done 11 Dec** (α = 0.212 → 117.5 GWh). Open: a sensitivity row for losses of 5% and 15% | `docs/wind_model.md` | A |
| M3 | ~~Rewrite `build_features.py`~~ **Done 11 Dec.** 32 inputs, 4 targets, 105,608 rows; gap-aware; leakage test; 13 tests | `wind_features.csv`, `docs/features.md` | A |
| M4 | ~~Baselines~~ **Done 11 Dec.** No change: test RMSE 450 kW; same time yesterday: 2,093 kW | `reports/model/metrics.json` | A |
| M5 | ~~`train_model.py`~~ **Done 11 Dec.** Random Forest chosen on validation (gradient boosting close). Test, 15 min: RMSE 312 kW, R² 0.993, skill +31% (+21% without the 22:00 restart). `evaluate_model.py` adds strengths and weaknesses. Open: tuning | `docs/model.md`, 6 figures | A |
| M6 | **Partly done 11 Dec:** P5 7,551 / P15 9,231 kW from training data, stored in the pkl; hits, misses, false alarms and early warnings in `evaluation.json`. Left: justification text for the report | Threshold table + justification | B |
| E1 | ~~Export pkl~~ **Done 11 Dec.** 43 MB, reload checked | Repo root | A |
| P1 | `predict.py` + `sample_input.json` / `sample_alert.json` | Repo root | C |
| P2 | `app.py`: form, CSV upload, test-sample picker, "what if wind drops" slider, `st.error` / `st.warning` / `st.success` | Repo root | C |
| T1 | **Mostly done 11 Dec:** 102 offline + 5 network tests: scraper, wind model, inputs (leakage), training (chronological split, repeatable predictions, model file). Still to add with `predict.py`: bad input rejected | `tests/` | C |
| R1 | Report chapters + bibliography (turbine and data sources in Appendix B) | Report | B (+ all) |
| R2 | README + `requirements.txt` (add scikit-learn, streamlit, joblib, requests, beautifulsoup4, pytest; pinned) | Repo | C |

## 10. Risks

| Risk | Mitigation |
|---|---|
| Lecturer expected a different target | The brief's own example is Vader Piet 30 MW. We follow it, and the A6 report states the choice clearly |
| R² looks great but means little (persistence already scores 0.98) | Always report the skill score against persistence |
| Example thresholds never fire | Data-driven tiers (D5); demonstrate the 500 kW rule with a hand-made input |
| Weather is simulated | Present results as method-level; list it under limitations |
| α / station height assumption | Calibration + sensitivity table |
| Power curve accuracy | Done: the published OEDB curve is scraped (S1) |
| Gaps and 22:00 jumps | Gap-aware features; report errors at the jumps separately |
| Holiday availability | Owners and dates agreed this week |

## 11. Ready-to-use text for the A6 report (adapt as needed)

> The supplied meteorological dataset contains no electricity
> measurements. Following the example given in the project brief, the
> prediction target is therefore the power output of Aruba's Vader Piet
> wind farm (10 Vestas V90-3.0 MW turbines, 30 MW installed capacity).
> It is derived from the measured wind speed using the manufacturer's
> power curve.
>
> Wind speed from the two coastal stations closest to the farm is
> scaled from measurement height to the 80 m hub height with a power-law
> wind profile and corrected for air density using the recorded
> pressure and temperature. The farm total is reduced by an assumed 10%
> for wake and availability losses. The wind-shear exponent is
> calibrated so that the yearly energy matches the farm's published
> output of 109–126 GWh.
>
> A machine learning model then predicts this output 15 minutes ahead
> from recent output (lag features at 5, 10, 15 and 20 minutes and
> longer windows) and current weather. Alert thresholds are derived
> from the 15th percentile of historical output, as the brief
> specifies.

## Appendix A: V90-3.0 power curve

The scraped OEDB curve (`data/raw/wind/v90_3000_power_curve.csv`)
replaced this hand-typed placeholder on 11 Dec. The placeholder below is
kept for reference only. In the operating range (7–12 m/s) both curves
have identical values.

Standard air density 1.225 kg/m³, linearly interpolated. Density
correction: `v_eq = v × (ρ / 1.225)^(1/3)`.

| Wind (m/s) | 3.5 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15–25 | >25 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Power (kW) | 0 | 77 | 190 | 353 | 581 | 886 | 1273 | 1710 | 2145 | 2544 | 2837 | 2965 | 3000 | 0 |

## Appendix B: Sources

- Assignment brief: `Aruba_Project.pdf` (Computer Project I, Sept 2026)
- Vader Piet Wind Farm, Wikipedia: <https://en.wikipedia.org/wiki/Vader_Piet_Wind_Farm>
- Vader Piet wind farm, Global Energy Monitor: <https://www.gem.wiki/Vader_Piet_wind_farm>
- Urirama wind farm (cancelled), Global Energy Monitor: <https://www.gem.wiki/Urirama_wind_farm>
- Power plant profile: Vader Piet, power-technology.com: <https://www.power-technology.com/marketdata/power-plant-profile-vader-piet-aruba/>
- Project design document (hub height, 126,100 MWh/yr), South Pole: <https://www.southpole.com/uploads/media/1938.pdf>
- DHL GoGreen fact sheet, Aruba (126.1 GWh/yr): <https://dhl.com/discover/content/dam/australia/sustainability/gogreen/DPDHL_FactSheet_GoGreenProjects_DINA4_210x297_Aruba_EN_rgb.pdf>
- Phase II proposal (15 MW), Industrial Info: <https://www.industrialinfo.com/news/article/aruba-nucapital-curaao-to-construct-15-megawatt-phase-ii-vader-piet-windfarm--212110>
- Second windfarm initiatives, Windpark Vader Piet: <https://www.windparkvaderpiet.com/?p=4205>
- Measured 2010–2011 capacity factor (informal, EIA-based): <https://ergosphere.blogspot.com/2014/04>
- Vestas V90-3.0 specifications: <https://en.wind-turbine-models.com/turbines/603-vestas-v90-3.0>, <https://pdf.archiexpo.com/pdf/vestas/vestas-v90-30-mw/88087-134421.html>
