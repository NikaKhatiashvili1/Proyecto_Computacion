# Aruba Digital Twin — Exploratory Data Analysis

This document summarises the cleaned weather dataset
(`data/processed/aruba_weather_cleaned.csv`, 1,268,064 readings from 12
stations, September 2025 – September 2026). Figures and tables are
produced by `src/analyze_dataset.py` and saved in `reports/figures/` and
`reports/tables/`.

## 1. Summary statistics

Source: `reports/tables/summary_statistics.csv`

| Variable | Mean | Min | Max |
|---|---:|---:|---:|
| Temperature (°C) | 28.30 | 20.0 | 35.3 |
| Humidity (%) | 77.03 | 62.3 | 100.0 |
| Wind speed (km/h) | 23.94 | 12.2 | 57.4 |
| Wind direction (°) | 45.05 | 14.3 | 75.8 |
| Pressure (hPa) | 1014.36 | 997.6 | 1017.0 |
| Precipitation (mm per reading) | 0.01 | 0.0 | 20.7 |
| Visibility (km) | 11.99 | 0.5 | 13.4 |
| UV index | 2.54 | 0.0 | 9.4 |

The climate is warm and stable: temperature varies little around 28 °C,
pressure stays within a narrow band, and wind direction is steady around
45° (north-east), consistent with Aruba's trade winds. Rain is
rare: at least 75% of readings record no precipitation at all.

## 2. Daily cycle

![Average daily cycle](../reports/figures/daily_cycle.png)

- **UV index** is above zero from 06:00 to 18:00 and peaks at 8.0 at
  12:00, a clean daylight curve.
- **Temperature** ranges from 24.8 °C to 31.8 °C over the day, a swing of
  about 7 °C, with its maximum at **02:00** and minimum at **14:00**.
- **Humidity** moves opposite to temperature (69% to 85%), peaking at 14:00.
- **Wind speed** peaks at about 27 km/h around 05:00 and drops to about
  21 km/h around 17:00.

The daily cycle is the strongest repeating pattern in the data, which is
relevant for a 15-minute-ahead forecast. However, the temperature and
humidity cycles are **inverted relative to the sun**: real afternoons are
the hottest and driest part of the day. See section 7.

## 3. Correlation between variables

![Correlation heatmap](../reports/figures/correlation_heatmap.png)

Source: `reports/tables/correlation_matrix.csv`

- **Temperature and humidity** are strongly negatively correlated (−0.83):
  they carry largely overlapping information.
- **Temperature and UV index** are negatively correlated (−0.69), and
  **humidity and UV** positively (+0.65). In real weather these signs are
  normally the opposite, a direct consequence of the inverted daily cycle.
- **Precipitation and visibility** are moderately negatively correlated
  (−0.52): visibility drops when it rains, as expected.
- Wind speed and pressure are only weakly related to the other variables.

Wind direction is excluded because it is an angle (359° and 1° are
neighbours), which makes a linear correlation misleading.

## 4. Station comparison

![Station comparison](../reports/figures/station_comparison.png)

Source: `reports/tables/station_summary.csv`

- Mean temperature differs by only 1.2 °C across the island, from 28.61 °C
  at Palm Beach (3 m) to 27.41 °C at Hooiberg Summit (165 m). The two
  highest stations, Hooiberg and Arikok National Park (120 m), are clearly
  the coolest.
- Wind speed shows the largest differences: the same two elevated
  stations average 28–30 km/h, against 22–24 km/h elsewhere.
- Humidity and pressure are nearly identical at all stations, and
  **visibility and UV index are exactly identical** at all 12 stations
  (11.99 km and 2.54), suggesting these are island-wide values rather
  than local measurements.
- Total rainfall over the period ranges from 1,044 mm (Santa Cruz) to
  1,319 mm (Paradera).

Elevation is the main factor separating stations, so station location
should be kept as an input in any future model.

## 5. Data coverage

![Data coverage](../reports/figures/data_coverage.png)

With 12 stations reporting every five minutes, a complete day has 3,456
readings. Coverage is complete except for the three recorded gaps (4–10
January, 30–31 March and 18–24 May 2026), where no station reported.
The March gap starts and ends mid-day, so 30 and 31 March are partially
covered. The final day (17 September 2026) also ends early. The gaps are
preserved rather than filled, as documented in the ETL quality report.

## 6. Monthly rainfall

![Monthly rainfall](../reports/figures/monthly_rainfall.png)

Source: `reports/tables/monthly_summary.csv`

Rainfall is shown as an average per day so that months with missing days
remain comparable. Lighter bars mark months with incomplete data.

- A clear **wet season from October to December**, peaking in November at
  9.7 mm per day per station.
- A **dry season from February to May**, at about 0.8 mm per day.
- A modest rise from June to September (1.5–2.6 mm per day).

The seasonal shape matches Aruba's known rainy season (October to
January). However, the totals of about 1,000–1,300 mm per station over
the period are well above Aruba's typical annual rainfall, which is
commonly cited at under 500 mm.

## 7. Data quality findings

The analysis surfaced issues that should be stated in the report and,
ideally, confirmed with the lecturer:

1. **Timestamps are probably local time labelled as UTC.** The UV cycle
   (daylight from 06:00 to 18:00, peak at 12:00) only makes sense if the
   recorded hours are Aruba local time. Converting them to Aruba time
   (UTC−4) would place daylight between 02:00 and 14:00, which is
   impossible. For this reason, all figures use the hours exactly as
   recorded.
2. **Temperature, humidity and wind cycles are out of phase with the
   sun.** Under any time interpretation, the hottest hour (02:00) is
   at night and the most humid hour (14:00) is in the afternoon. This
   cannot be fixed by a timezone correction. It is a property of the
   provided dataset and suggests the data is simulated.
3. **Visibility and UV index are identical across all stations**, so
   they add no station-level information.
4. **Rainfall totals are high** compared with Aruba's real climate.

None of these affect the correctness of the ETL pipeline, which
faithfully preserves the source data. They do affect how the data should
be interpreted. In particular, a future energy model trained on this
data would learn the inverted temperature cycle, so any link between
temperature and electricity demand must be treated with caution.
