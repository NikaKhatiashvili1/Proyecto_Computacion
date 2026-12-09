
# Aruba Digital Twin — ETL and Dataset

## Project Description

This project prepares historical meteorological data from
12 weather stations in Aruba for future Machine Learning
applications.

The ETL pipeline extracts weather readings and station
metadata from JSON files, validates and cleans the data,
merges the datasets, and exports a processed CSV file.

## Technologies

- Python 3
- pandas
- JSON
- CSV

## Input Datasets

### aruba_readings.json

Contains historical weather measurements, including:

- Temperature
- Humidity
- Wind speed and direction
- Atmospheric pressure
- Precipitation
- Visibility
- UV index

### aruba_stations.json

Contains metadata for 12 weather stations, including
their names, locations, elevations and districts.

## ETL Process

### Extract

Load the two JSON files using pandas.

### Transform

1. Inspect dataset structure and missing values.
2. Detect duplicate IDs and observations.
3. Remove 82,944 duplicate observations.
4. Validate weather measurement boundaries.
5. Detect gaps in the five-minute time series.
6. Verify station identifiers.
7. Merge weather readings with station metadata.
8. Organize columns and sort chronologically.

### Export

Export the cleaned dataset to:

data/processed/aruba_weather_cleaned.csv

## Data Quality Results

- Original observations: 1,351,008
- Cleaned observations: 1,268,064
- Duplicates removed: 82,944
- Missing values: 0
- Remaining duplicate observations: 0
- Weather stations: 12
- Time-series gaps: 36
- Missing five-minute observations: 51,840

The missing periods were preserved rather than
filled with artificially generated observations.

## Project Structure

    Proyecto_Computacion/
    ├── README.md
    ├── requirements.txt
    └── aruba-energy-prediction/
        ├── data/
        │   ├── raw/
        │   │   ├── aruba_readings.json.zip    (readings, zipped)
        │   │   └── aruba_stations.json
        │   └── processed/
        │       ├── aruba_weather_cleaned.csv  (generated, not in git)
        │       └── quality_report.json
        └── src/
            └── prepare_aruba_dataset.py

## How to Run

All commands are run from the repository root
(the folder containing this README).

Tested with Python 3.12 and pandas 3.1.1.

### 1. Unzip the readings

The readings file (about 500 MB) is stored in the
repository as `aruba_readings.json.zip`. Extract
`aruba_readings.json` into `aruba-energy-prediction/data/raw/`.

Windows (PowerShell):

    Expand-Archive aruba-energy-prediction/data/raw/aruba_readings.json.zip -DestinationPath aruba-energy-prediction/data/raw

macOS / Linux:

    unzip aruba-energy-prediction/data/raw/aruba_readings.json.zip -d aruba-energy-prediction/data/raw

The archive also contains a `__MACOSX` folder, which
can be ignored or deleted.

### 2. Install dependencies

Optionally create a virtual environment first:

    python -m venv venv

Then install:

    python -m pip install -r requirements.txt

### 3. Run the ETL pipeline

    python aruba-energy-prediction/src/prepare_aruba_dataset.py

The run takes about 3 minutes and prints a single
success message. If any validation check fails, the
script stops with an error instead.

About 750 MB of free disk space is needed
(unzipped JSON plus the generated CSV).

## Output Files

Both files are written to `aruba-energy-prediction/data/processed/`:

- `aruba_weather_cleaned.csv`: 1,268,064 rows × 18 columns
  (about 250 MB). Not stored in git because it exceeds
  GitHub's file size limit; regenerate it by running the
  pipeline.
- `quality_report.json`: data quality metrics. Stored in git.

## Limitations

- The dataset contains weather observations and station
  metadata only. It does not yet include electricity
  consumption or generation data, which is required for
  the energy prediction model.
- All 12 stations share three periods with no recorded
  observations (UTC): 4–10 January 2026, 30 March 2026
  22:00 to 31 March 2026 21:55, and 18–24 May 2026. These
  gaps are preserved and not filled with generated values.