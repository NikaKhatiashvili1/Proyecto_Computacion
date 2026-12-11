# Wind Generation Model: How the Prediction Target Is Built

The supplied Aruba data contains weather readings only, with no
electricity measurements. As in the project brief's example (RF-03), the
prediction target is the output of Aruba's **Vader Piet wind farm**,
estimated from the measured wind.

- Script: `src/build_wind_power.py`
- Output: `data/processed/wind/vader_piet_power.csv`
- Metrics: `data/processed/wind/wind_power_report.json`
- Sources: `data/raw/wind/SOURCE.md`. The farm facts and the power curve
  are collected by `src/scrape_wind_sources.py`.

## 1. The wind farm

| Item | Value |
|---|---|
| Turbines | 10 × Vestas V90-3.0 MW |
| Installed capacity | 30,000 kW |
| Hub height | 80 m |
| Location | 12.4743 N, 69.8915 W (east coast, San Nicolaas area) |
| Published yearly output | 109 GWh (measured 2010–11) to 126.1 GWh (expected) |

## 2. Method

For every five-minute timestamp:

1. **Spike replacement (anomaly step, RF-02).** Each station's wind is
   compared with the median of all 12 stations at the same timestamp,
   after removing the station's usual offset (elevated stations are
   always windier). A reading more than 6 robust standard deviations
   away is replaced with the island median plus that offset. The
   replacement uses only readings from the same timestamp, so no future
   information enters the series. 5,333 readings were replaced across
   all stations: 429 at San Nicolaas and 362 at Savaneta.
2. **Wind at the farm.** We take the mean of the two coastal stations
   closest to the farm: **San Nicolaas** (WS-SNC-09, about 4.5 km) and
   **Savaneta** (WS-SAV-08, about 7 km). Averaging two stations also
   smooths point noise, as ten turbines spread over a site do.
3. **Hub height.** The source does not give the anemometer height, so
   the standard 10 m is assumed. Wind is scaled to 80 m with the power
   law `v_hub = v_10m × (80 / 10)^α`.
4. **Air density.** `ρ = p / (287.05 × T)` from the farm stations'
   pressure and temperature (mean 1.17 kg/m³, below the 1.225 kg/m³
   standard because of Aruba's heat).
5. **Power curve.** Each turbine's output is read from the V90-3.0 power
   curve at the density-corrected wind `v_hub × (ρ / 1.225)^(1/3)`. The
   curve comes from the Open Energy Database turbine library, collected
   by `scrape_wind_sources.py`. Output is:
   - zero up to 3 m/s, rising from 77 kW at 4 m/s;
   - 3,000 kW from 16 m/s;
   - zero above cut-out (25 m/s).
6. **Farm output.** Turbine output × 10, minus **10% losses** (wakes,
   availability, electrical), an assumption.

![Farm power curve](../reports/figures/wind_power_curve.png)

## 3. Calibration

The shear exponent α is the most uncertain input. It depends on the
terrain and on the unknown anemometer height. Instead of guessing, it is
**calibrated** so that the yearly energy matches the midpoint of the
published range (117.6 GWh):

| α | Yearly energy | Capacity factor | Lowest output | P15 |
|---|---|---|---|---|
| 0.14 (textbook value, open terrain) | 76.9 GWh | 29.3% | 2,929 kW | 5,723 kW |
| **0.212 (calibrated, used)** | **117.5 GWh** | **44.7%** | **4,757 kW** | **9,147 kW** |
| Published range | 109–126 GWh | 41–48% | | |

The calibrated value lies inside the plausible range (0.10–0.30). The
script stops with an error if it does not.

![Daily output](../reports/figures/wind_daily_output.png)

## 4. What the target looks like

- **Mean output 13.4 MW** (44.7% of capacity); range 4.8–24.3 MW.
- **Output never drops near zero.** The calmest wind in the dataset
  (12.2 km/h at 10 m) is still well above cut-in at hub height. As a
  result:

  | Threshold from the brief | Time below it |
  |---|---|
  | RF-06 rule: 500 kW | **0%** |
  | 15% of capacity: 4,500 kW | **0%** |
  | 40% of capacity: 12,000 kW | 39% |

  The brief asks for thresholds taken from the data (15th percentile). On
  the whole dataset, **P15 = 9,147 kW** and **P5 = 7,499 kW**. The final
  thresholds will be computed on the training period only.
- **Output changes slowly.** The median change over 15 minutes is about
  200 kW. A "no change" forecast is therefore already very accurate, and
  models must be judged by how much they improve on it, not by R² alone.
- **No seasonal pattern.** Daily mean output stays around 13–14 MW all
  year. Real trade winds peak around June–July, which is another sign
  that the supplied weather data is simulated.

![Output distribution and thresholds](../reports/figures/wind_output_distribution.png)

## 5. Assumptions and limitations

| Assumption | Effect | How it is handled |
|---|---|---|
| Anemometers at 10 m | Changes hub-height wind | Absorbed by calibrating α |
| 10% farm losses | Scales output | Stated; calibration compensates |
| Published power curve, linearly interpolated between 1 m/s points | Very small | Values from the OEDB turbine library; snapshot kept in `data/raw/wind/snapshots/` |
| Two stations represent the farm site | No station is at the farm or upwind of it | Nearest coastal stations; spike filtering |
| Dry-air density | Humidity lowers density by about 1% | Ignored (small) |
| No outages, curtailment or turbine hysteresis | Real output has more drops | Stated limitation. Outages are **not** invented in the data |
| Weather data appears simulated | Results describe the method, not the real farm | Stated in the report |

The output is an **estimate of what the farm would produce under the
recorded weather**, not measured production. If measured output is ever
obtained, it replaces `power_kw` and the rest of the pipeline stays the
same.
