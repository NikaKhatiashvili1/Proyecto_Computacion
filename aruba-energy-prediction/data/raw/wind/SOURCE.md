# Vader Piet wind farm and Vestas V90-3.0 MW: sources

## Wind farm (constants used in `src/build_wind_power.py`)

| Item | Value | Source |
|---|---|---|
| Turbines | 10 × Vestas V90-3.0 MW | Wikipedia; power-technology.com |
| Installed capacity | 30 MW | all sources; also the brief's RF-03 example |
| Hub height | 80 m | South Pole project design document |
| Location | 12.4743 N, 69.8915 W | Global Energy Monitor |
| Expected yearly output | 126.1 GWh | DHL GoGreen fact sheet; South Pole PDD |
| Measured, Jun 2010 – May 2011 | about 41.5% capacity factor (≈ 109 GWh/yr) | informal analysis of EIA data |

- Wikipedia: https://en.wikipedia.org/wiki/Vader_Piet_Wind_Farm
- Global Energy Monitor: https://www.gem.wiki/Vader_Piet_wind_farm
- South Pole PDD: https://www.southpole.com/uploads/media/1938.pdf
- DHL fact sheet: https://dhl.com/discover/content/dam/australia/sustainability/gogreen/DPDHL_FactSheet_GoGreenProjects_DINA4_210x297_Aruba_EN_rgb.pdf
- 2010–2011 measured output: https://ergosphere.blogspot.com/2014/04

## Power curve: `v90_3000_power_curve.csv`

**Status: approximate placeholder.** It gives turbine output (kW) against
hub-height wind speed (m/s) at standard air density (1.225 kg/m³). Linear
interpolation is used between the points. Output is 0 below the first
point (cut-in, 3.5 m/s) and above the last point (cut-out, 25 m/s).

The shape follows published V90-3.0 data:
- cut-in 3.5–4 m/s;
- rated 3,000 kW from 15 m/s;
- cut-out 25 m/s.

The intermediate values are approximate. Replace this file with the
official curve when task S1 (scraping / turbine library) is done. The
script reads this file, so no code change is needed.

Specifications: https://en.wind-turbine-models.com/turbines/603-vestas-v90-3.0,
https://pdf.archiexpo.com/pdf/vestas/vestas-v90-30-mw/88087-134421.html
