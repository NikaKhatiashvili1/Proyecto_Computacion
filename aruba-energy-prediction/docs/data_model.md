# Aruba Digital Twin — Data Model

This document describes how the cleaned weather dataset is split into
related tables, how those tables connect, and how future electricity
data will join to them.

The tables are produced by `src/build_data_model.py` from
`data/processed/aruba_weather_cleaned.csv` and written to `data/model/`.

## 1. Why split the cleaned dataset?

The cleaned CSV is a single flat table: every one of its 1,268,064 rows
repeats the full details of its weather station (name, code, location,
elevation, district). Splitting it into related tables:

- **Removes repetition.** Station details are stored once, not 1.27 million times.
- **Makes time explicit.** A dedicated time table holds every expected
  five-minute slot, including slots where no data was recorded, along with
  calendar attributes (local hour, weekday) that strongly influence
  electricity demand.
- **Records data gaps as data.** The three missing periods become a table
  that can be queried and joined, instead of being invisible.
- **Prepares for energy data.** Electricity consumption or generation data,
  once obtained, joins to the time table on `timestamp_utc`.

## 2. Entity-relationship diagram

```mermaid
erDiagram
    STATIONS ||--o{ READINGS : "records"
    TIME ||--o{ READINGS : "occurs at"
    STATIONS ||--o{ DATA_GAPS : "is missing data in"
    TIME ||--o{ DATA_GAPS : "bounds (start, end)"
    TIME ||..o{ ENERGY_LOAD : "planned: joins on timestamp_utc"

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
        datetime timestamp FK "UTC"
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
        datetime timestamp_utc PK
        datetime timestamp_local "UTC-4"
        date date_local
        int year
        int month
        int day
        int hour_local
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
        datetime gap_start FK "UTC"
        datetime gap_end FK "UTC"
        int missing_readings
    }

    ENERGY_LOAD {
        datetime timestamp_utc FK "planned, not yet available"
        float load_mw "planned, not yet available"
    }
```

`ENERGY_LOAD` is drawn with a dashed line because it **does not exist
yet**. The current datasets contain no electricity consumption or
generation data. It is shown only to document where such data will join.

## 3. Relationships

| Relationship | Cardinality | Join keys | Meaning |
|---|---|---|---|
| stations → readings | 1 : N | `stations.station_id` = `readings.station_id` | Each station produces many readings; each reading comes from exactly one station. |
| time → readings | 1 : N (0–12) | `time.timestamp_utc` = `readings.timestamp` | Each five-minute slot has up to 12 readings, one per station. Gap slots have 0. |
| stations → data_gaps | 1 : N | `stations.station_id` = `data_gaps.station_id` | Each station has 3 recorded gaps. |
| time → data_gaps | 1 : N | `time.timestamp_utc` = `data_gaps.gap_start` and `data_gaps.gap_end` | Each gap starts and ends at a slot in the time table. |
| time → energy_load (planned) | 1 : N | `time.timestamp_utc` = `energy_load.timestamp_utc` | Future electricity data aligned to the same five-minute timeline. |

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
| timestamp | datetime (UTC) | — | FK → time | Five-minute slot of the reading. |
| temperature_c | float | °C | | Air temperature. |
| humidity_pct | float | % | | Relative humidity. |
| wind_speed_kmh | float | km/h | | Wind speed. |
| wind_direction_deg | float | degrees | | Wind direction (0–360). |
| pressure_hpa | float | hPa | | Atmospheric pressure. |
| precipitation_mm | float | mm | | Precipitation recorded in the reading. |
| visibility_km | float | km | | Horizontal visibility. |
| uv_index | float | index | | Ultraviolet index. |

### time.csv — 109,992 rows

One row for every five-minute slot from 2025-09-01 00:00 UTC to
2026-09-17 21:55 UTC, **including slots with no readings**.

| Column | Type | Unit | Key | Description |
|---|---|---|---|---|
| timestamp_utc | datetime (UTC) | — | PK | The five-minute slot. |
| timestamp_local | datetime (UTC−4) | — | | Same instant in Aruba local time. Aruba uses UTC−4 all year (no daylight saving). |
| date_local | date | — | | Local calendar date. |
| year, month, day | integer | — | | Local date parts. |
| hour_local | integer | 0–23 | | Local hour of day. |
| minute | integer | 0–55 | | Minute of the hour. |
| day_of_week | integer | 0–6 | | Local weekday, 0 = Monday. |
| day_name | string | — | | Local weekday name. |
| is_weekend | boolean | — | | Saturday or Sunday (local). |
| stations_reporting | integer | 0–12 | | Number of stations with a reading in this slot. |
| has_readings | boolean | — | | True if at least one station reported. |

### data_gaps.csv — 36 rows

| Column | Type | Unit | Key | Description |
|---|---|---|---|---|
| gap_id | integer | — | PK | Gap identifier, ordered by start time then station. |
| station_id | string (UUID) | — | FK → stations | Station with the missing data. |
| gap_start | datetime (UTC) | — | FK → time | First missing five-minute slot. |
| gap_end | datetime (UTC) | — | FK → time | Last missing five-minute slot. |
| missing_readings | integer | slots | | Number of missing five-minute readings in the gap. |

The 36 gaps are the same three periods repeated for all 12 stations:

| Period (UTC) | Missing readings per station |
|---|---:|
| 2026-01-04 00:00 – 2026-01-10 23:55 | 2,016 |
| 2026-03-30 22:00 – 2026-03-31 21:55 | 288 |
| 2026-05-18 00:00 – 2026-05-24 23:55 | 2,016 |

Because the time table uses Aruba local time for calendar columns, these
periods start four hours earlier in local time (e.g. the January gap
begins on 3 January at 20:00 local).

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

- The first slot, 2025-09-01 00:00 UTC, is 31 August 2025 at 20:00 in
  Aruba. Calendar columns follow local time because electricity demand
  follows local daily routines.
- No electricity consumption or generation data is available yet, so no
  energy table exists. The time table is designed so that such data can
  be added without changing the other tables.
- `readings.csv` (about 180 MB) is not stored in git. Run the script to
  regenerate it. The other three tables are stored in git.
