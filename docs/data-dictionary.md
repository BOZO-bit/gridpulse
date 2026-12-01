# Data dictionary

## clean/weather (one row per site per hour)

| Column | Type | Unit | Source field (Open-Meteo) | Plausibility check |
|---|---|---|---|---|
| station_id | string | | from reference/stations | must be in the promoted station list |
| ts_utc | timestamp (s), UTC | | `hourly.time` (requested with `timezone=GMT`) | must fall inside the day loaded; no duplicates per station |
| temp_c | float | °C | `temperature_2m` | −60 to 60 |
| wind_ms | float | m/s | `wind_speed_10m` (km/h ÷ 3.6) | 0 to 75 |
| wind_dir_deg | float | degrees | `wind_direction_10m` | 0 to 360 |
| ghi_wm2 | float | W/m² | `shortwave_radiation` | 0 to 1400 |
| source_key | string | | raw object it came from (row-level lineage) | |

The ranges are working assumptions chosen to catch impossible values, not climate limits for Massachusetts. Out-of-range values are errors; nulls are warnings.

## serving/daily_summary (one row per site per day)

`station_id, day, hours, temp_min_c, temp_max_c, wind_mean_ms, wind_min_ms, ghi_max_wm2`. Built only from data that passed the quality gate.

## Audit event types

| event_type | Emitted when | Key details |
|---|---|---|
| pipeline_run | every daily run ends | run_id, status (succeeded / quarantined / failed), failed_checks |
| reference_data_change | a new station-list version is promoted | before/after SHA-256, added, removed, changed station ids |
| data_mutation | a write replaces an object with different bytes | before/after SHA-256, run_id, job |
