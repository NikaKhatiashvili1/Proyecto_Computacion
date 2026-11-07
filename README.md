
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

### aruba_lecturas.json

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

## How to Run

Import dataset:
- Add aruba_readings.json to /data/raw
- Note: Json file was not included in zip file due to immense size of the file

Install dependencies:

    python -m pip install -r requirements.txt

Run the ETL pipeline:

    python src/prepare_aruba_dataset.py

## Output Files

- aruba_weather_cleaned.csv
- quality_report.json

## Limitations

The provided datasets contain meteorological
measurements and station metadata.