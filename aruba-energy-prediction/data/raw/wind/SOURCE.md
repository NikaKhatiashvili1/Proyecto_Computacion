# Vader Piet wind farm and Vestas V90-3.0 MW: sources

The files in this folder are collected automatically by
`src/scrape_wind_sources.py`. The script:
- checks each site's `robots.txt` before downloading;
- identifies itself with a descriptive client name;
- saves an exact copy of everything it parses in `snapshots/`;
- stops with an error if the scraped values disagree with the
  assumptions used by `src/build_wind_power.py`.

## Files

| File | What it is | Source |
|---|---|---|
| `v90_3000_power_curve.csv` | Turbine output (kW) against hub-height wind speed (m/s) at standard air density (1.225 kg/m³). 23 points from 3 to 25 m/s | Open Energy Database (OEDB) wind turbine library, as distributed with windpowerlib |
| `farm_images.csv` | One row per photo of the farm on Wikimedia Commons: title, description, date taken, author, licence, camera location, distance to the farm, nearest weather station, links | Wikimedia Commons |
| `wind_sources.json` | Farm facts, turbine data, power curve and image summary, with source URLs and retrieval time | All sources below |
| `snapshots/vader_piet_wikipedia.html` | The Wikipedia page whose infobox was parsed | Wikipedia |
| `snapshots/oedb_turbine_data.csv` | OEDB turbine data table (all turbines) | OEDB via windpowerlib |
| `snapshots/oedb_power_curves.csv` | OEDB power curve table (all turbines) | OEDB via windpowerlib |
| `snapshots/commons_category.html` | The Commons category page that lists the farm photos | Wikimedia Commons |

## Scraped sources

- **Farm facts:** location, coordinates, commission date, number of
  turbines, turbine model, hub height, rotor diameter, rated wind speed
  and capacity. Parsed from the infobox of
  https://en.wikipedia.org/wiki/Vader_Piet_Wind_Farm
- **Turbine data and power curve:** the `V90/3000` rows of the OEDB
  turbine library:
  - https://raw.githubusercontent.com/wind-python/windpowerlib/master/windpowerlib/oedb/turbine_data.csv
  - https://raw.githubusercontent.com/wind-python/windpowerlib/master/windpowerlib/oedb/power_curves.csv

  The library lists its own sources for this turbine as
  wind-turbine-models.com and a published V90-3.0 MW output table.
- **Photos of the farm:** the Wikimedia Commons category linked from the
  Wikipedia page (https://commons.wikimedia.org/wiki/Category:Vader_Piet_Wind_Farm).
  For each photo, the script reads the file page's information table and
  the machine-readable licence fields. It then links the photo to the
  dataset: when the photographer recorded a camera location, it records
  the distance to the farm and the nearest of the 12 weather stations.

## Image files

Wikimedia only serves image files to automated clients whose User-Agent
includes contact details (an email or project URL). Without them it
answers HTTP 429. The script therefore records each photo's details and
links but **does not download the files** unless `CONTACT` at the top of
`scrape_wind_sources.py` is filled in. When it is, the script downloads
500-px thumbnails into `images/` and records the file name in
`farm_images.csv`.

All photos are under free licences (CC0, CC BY 2.0, CC BY-SA 4.0). Any
photo used in the report must credit its author and licence, as listed
in `farm_images.csv`.

The Commons API (`/w/api.php`) would be simpler, but Wikimedia's
`robots.txt` disallows it. The script reads the normal HTML pages,
which are allowed.

Two other sites were considered but **refuse automated access** (HTTP
403), so they are cited only as references and not scraped:
- Global Energy Monitor: https://www.gem.wiki/Vader_Piet_wind_farm
- wind-turbine-models.com: https://en.wind-turbine-models.com/turbines/603-vestas-v90-3.0

## Other references (not scraped)

| Item | Value | Source |
|---|---|---|
| Expected yearly output | 126.1 GWh | DHL GoGreen fact sheet; South Pole project design document |
| Measured, Jun 2010 – May 2011 | about 41.5% capacity factor (≈ 109 GWh/yr) | informal analysis of EIA data |

- South Pole PDD: https://www.southpole.com/uploads/media/1938.pdf
- DHL fact sheet: https://dhl.com/discover/content/dam/australia/sustainability/gogreen/DPDHL_FactSheet_GoGreenProjects_DINA4_210x297_Aruba_EN_rgb.pdf
- 2010–2011 measured output: https://ergosphere.blogspot.com/2014/04

## Notes

- The power curve stores the speeds where output is still zero up to
  3 m/s. Output then rises from 77 kW at 4 m/s to 3,000 kW from
  16 m/s. Above 25 m/s (cut-out) the turbines stop.
- An earlier version of this file held an approximate curve typed by
  hand. Within the wind range found in the dataset (7–12 m/s at hub
  height after density correction) the two curves are identical, so
  the derived output did not change.
