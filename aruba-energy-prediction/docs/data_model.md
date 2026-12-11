# Aruba Digital Twin — Data Model

This document describes how the cleaned weather dataset is split into
related tables, how those tables connect, and how the derived wind
generation table (the prediction target) joins to them.

The tables are produced by `src/build_data_model.py` from
`data/processed/aruba_weather_cleaned.csv` and written to `data/model/`.

## 1. Why split the cleaned dataset?

The cleaned CSV is a single flat table: every one of its 1,268,064 rows
repeats the full details of its weather station (name, code, location,
elevation, district). Splitting it into related tables:

- **Removes repetition.** Station details are stored once, not 1.27 million times.
- **Makes time explicit.** A dedicated time table holds every expected
  five-minute slot, including slots where no data was recorded, along with
  calendar attributes (hour of day, weekday) that strongly influence
  electricity demand.
- **Records data gaps as data.** The three missing periods become a table
  that can be queried and joined, instead of being invisible.
- **Connects energy data.** The estimated output of the Vader Piet wind
  farm (`wind_generation`, built by `src/build_wind_power.py`) joins to
  the time table on `timestamp`.

## 2. Entity-relationship diagram

```mermaid
erDiagram
    STATIONS ||--o{ READINGS : "records"
    TIME ||--o{ READINGS : "occurs at"
    STATIONS ||--o{ DATA_GAPS : "is missing data in"
    TIME ||--o{ DATA_GAPS : "bounds (start, end)"
    TIME ||--o| WIND_GENERATION : "has estimated output at"

    STATIONS {
        string station_id PK
        string station_name
        string station_code
        float latitude
        float longitude
        int elevation_m
        string district
        bool is_active
    }

    READINGS {
        string id_reading PK
        string station_id FK
        datetime timestamp FK
        float temperature_c
        float humidity_pct
        float wind_speed_kmh
        float wind_direction_deg
        float pressure_hpa
        float precipitation_mm
        float visibility_km
        float uv_index
    }

    TIME {
        datetime timestamp PK
        date date
        int year
        int month
        int day
        int hour
        int minute
        int day_of_week
        string day_name
        bool is_weekend
        int stations_reporting
        bool has_readings
    }

    DATA_GAPS {
        int gap_id PK
        string station_id FK
        datetime gap_start FK
        datetime gap_end FK
        int missing_readings
    }

    WIND_GENERATION {
        datetime timestamp PK, FK
        float station_wind_kmh
        float hub_wind_ms
        float air_density_kgm3
        float power_kw
        bool wind_spike_replaced
        float capacity_factor
    }
```

`WIND_GENERATION` is **derived**, not measured. The supplied data contains
no electricity measurements, so the output of the Vader Piet wind farm is
calculated from the wind at the two stations nearest the farm (San
Nicolaas and Savaneta) with the turbines' power curve. The method,
assumptions and calibration are in `docs/wind_model.md`.

## 3. Relationships

| Relationship | Cardinality | Join keys | Meaning |
|---|---|---|---|
| stations → readings | 1 : N | `stations.station_id` = `readings.station_id` | Each station produces many readings; each reading comes from exactly one station. |
| time → readings | 1 : N (0–12) | `time.timestamp` = `readings.timestamp` | Each five-minute slot has up to 12 readings, one per station. Gap slots have 0. |
| stations → data_gaps | 1 : N | `stations.station_id` = `data_gaps.station_id` | Each station has 3 recorded gaps. |
| time → data_gaps | 1 : N | `time.timestamp` = `data_gaps.gap_start` and `data_gaps.gap_end` | Each gap starts and ends at a slot in the time table. |
| time → wind_generation | 1 : 0..1 | `time.timestamp` = `wind_generation.timestamp` | Each five-minute slot with readings has exactly one estimated farm output. Gap slots have none. |
| readings → wind_generation | N : 1 (2 stations) | `readings.timestamp` = `wind_generation.timestamp`, for stations WS-SNC-09 and WS-SAV-08 | Each output value is calculated from the readings of the two farm stations at the same timestamp. |

A reading is also uniquely identified by the pair (`station_id`,
`timestamp`): no station has two readings in the same slot.

## 4. Data dictionary

### stations.csv — 12 rows

| Column | Type | Unit | Key | Description |
|---|---|---|---|---|
| station_id | string (UUID) | — | PK | Unique station identifier. |
| station_name | string | — | | Station name, e.g. "Queen Beatrix Airport". |
| station_code | string | — | | Short code, e.g. "WS-APT-02". |
| latitude | float | degrees | | Station latitude (WGS84). |
| longitude | float | degrees | | Station longitude (WGS84). |
| elevation_m | integer | metres | | Height above sea level (3–165 m). |
| district | string | — | | One of 6 districts: Noord (4 stations), Santa Cruz (3), Oranjestad (2), Paradera, Savaneta, San Nicolaas (1 each). |
| is_active | boolean | — | | Whether the station is active (all 12 are). |

### readings.csv — 1,268,064 rows

| Column | Type | Unit | Key | Description |
|---|---|---|---|---|
| id_reading | string (UUID) | — | PK | Unique reading identifier. |
| station_id | string (UUID) | — | FK → stations | Station that recorded the reading. |
| timestamp | datetime | — | FK → time | Five-minute slot of the reading, as recorded. |
| temperature_c | float | °C | | Air temperature. |
| humidity_pct | float | % | | Relative humidity. |
| wind_speed_kmh | float | km/h | | Wind speed. |
| wind_direction_deg | float | degrees | | Wind direction (0–360). |
| pressure_hpa | float | hPa | | Atmospheric pressure. |
| precipitation_mm | float | mm | | Precipitation recorded in the reading. |
| visibility_km | float | km | | Horizontal visibility. |
| uv_index | float | index | | Ultraviolet index. |

### time.csv — 109,992 rows

One row for every five-minute slot from 2025-09-01 00:00 to
2026-09-17 21:55, **including slots with no readings**. All calendar
columns are taken from the timestamps exactly as recorded (see section 6).

| Column | Type | Unit | Key | Description |
|---|---|---|---|---|
| timestamp | datetime | — | PK | The five-minute slot, as recorded. |
| date | date | — | | Calendar date. |
| year, month, day | integer | — | | Date parts. |
| hour | integer | 0–23 | | Hour of day. |
| minute | integer | 0–55 | | Minute of the hour. |
| day_of_week | integer | 0–6 | | Weekday, 0 = Monday. |
| day_name | string | — | | Weekday name. |
| is_weekend | boolean | — | | Saturday or Sunday. |
| stations_reporting | integer | 0–12 | | Number of stations with a reading in this slot. |
| has_readings | boolean | — | | True if at least one station reported. |

### data_gaps.csv — 36 rows

| Column | Type | Unit | Key | Description |
|---|---|---|---|---|
| gap_id | integer | — | PK | Gap identifier, ordered by start time then station. |
| station_id | string (UUID) | — | FK → stations | Station with the missing data. |
| gap_start | datetime | — | FK → time | First missing five-minute slot. |
| gap_end | datetime | — | FK → time | Last missing five-minute slot. |
| missing_readings | integer | slots | | Number of missing five-minute readings in the gap. |

The 36 gaps are the same three periods repeated for all 12 stations:

| Period | Missing readings per station |
|---|---:|
| 2026-01-04 00:00 – 2026-01-10 23:55 | 2,016 |
| 2026-03-30 22:00 – 2026-03-31 21:55 | 288 |
| 2026-05-18 00:00 – 2026-05-24 23:55 | 2,016 |

### wind_generation — 105,672 rows

File: `data/processed/wind/vader_piet_power.csv` (generated, not in git).
Built by `src/build_wind_power.py`.

| Column | Type | Unit | Key | Description |
|---|---|---|---|---|
| timestamp | datetime | UTC label | PK, FK → time | Five-minute slot. |
| station_wind_kmh | float | km/h | | Mean wind of the two farm stations, after spike replacement. |
| hub_wind_ms | float | m/s | | Wind scaled from 10 m (assumed) to the 80 m hub height. |
| air_density_kgm3 | float | kg/m³ | | From the farm stations' pressure and temperature. |
| power_kw | float | kW | | Estimated farm output after 10% losses (0–30,000). **Prediction target.** |
| wind_spike_replaced | bool | | | True if either station's reading was replaced as a spike. |
| capacity_factor | float | 0–1 | | `power_kw` / 30,000. |

The script stops with an error if any timestamp is missing from the time
table, if the row count differs from the slots with readings, or if any
value is missing, negative or above capacity.

## 5. Integrity checks

`build_data_model.py` reloads the exported files and stops with an
error if any of the following checks fail:

1. **Primary keys** are unique and never empty in all four tables.
2. **Foreign keys**: every reading matches a station and a time slot;
   every gap matches a station, and its start and end match time slots.
3. **Unique observations**: no station has two readings in the same slot.
4. **Agreement with the quality report**: 36 gaps and 51,840 missing
   readings, as recorded in `data/processed/quality_report.json`.
5. **Complete coverage**: readings + missing readings = time slots ×
   stations (1,268,064 + 51,840 = 109,992 × 12).
6. **Gaps match the timeline**: the time slots marked `has_readings =
   False` are exactly the slots covered by the recorded gaps.
7. **Lossless split**: joining `readings` back to `stations` reproduces
   the cleaned dataset exactly.

Each check was also tested against deliberately corrupted tables
(unknown station, duplicate key, deleted gap, wrong flag, altered value)
and correctly rejected all of them.

## 6. Notes and limitations

- **Timestamps are used as recorded.** The source labels them UTC
  (`+00:00`), but the UV index cycle (daylight from 06:00 to 18:00,
  peak at 12:00) shows they are most likely Aruba local time. Converting
  them to Aruba time (UTC−4) would put daylight at 02:00–14:00, so no
  conversion is applied. See `docs/data_analysis.md`, section 7.
- No measured electricity data is available. `wind_generation` is an
  estimate derived from the weather readings (see `docs/wind_model.md`).
  If measured farm output is ever obtained, it can replace `power_kw`
  without changing the other tables.
- `readings.csv` (about 180 MB) is not stored in git. Run the script to
  regenerate it. The other three tables are stored in git.
