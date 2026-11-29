---
name: field-season-story
description: One aligned mini-dashboard per field-year — Sentinel-2 NDVI, daily rain, temperature extremes and cumulative GDD on a shared date axis, with CDL crop-year selection, detected events and generated captions.
version: 1.0.0
author: rapickett2
tags: [eda, field-level, ndvi, weather, gdd, cdl, dashboard, events]
---

# Workflow: field-season-story

## Description

Answers one focused question for one field and one season: what did the weather and the vegetation
do, and when? Each run writes, per year, a four-panel PNG that shares one date axis, a small events
JSON, and an aligned daily CSV.

| Panel | Content |
|---|---|
| 01 NDVI | Sentinel-2 field-mean NDVI per scene, p10–p90 band, cumulative NDVI (dashed) |
| 02 Precipitation | Daily rain bars, ≥ 25.4 mm days outlined, cumulative rain |
| 03 Temperature and extremes | Tmax/Tmin band with 35 °C and 0 °C reference lines |
| 04 Cumulative GDD | Season GDD, base 10 °C, Tmax capped at 30 °C, half-season marker |

Highlighted events (heavy rain, dry spell, heat wave) are shaded vertically through all four panels,
so a reader can scan down one date. Captions are generated from the event table; nothing is typed in.

## Inputs (data-pipeline only)

Read under `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/`, never from grower source exports:

| Input | Path | Used for |
|---|---|---|
| NDVI | `growers/<g>/farms/<f>/fields/<field>/satellite/sentinel/manifest.json` and `<year>/<scene>/*_ndvi.tif` | Panel 01 |
| Weather | `…/fields/<field>/weather/daily_weather.csv` (`T2M_MAX`, `T2M_MIN`, `PRECTOTCORR`) | Panels 02–04 |
| Crop | `growers/<g>/farms/<f>/derived/tables/<farm>_cdl_<years>_full_composition.csv` | CDL crop and purity for the field-year |

Sentinel is the only NDVI source. Landsat is deliberately not mixed in.

The skill is location-agnostic: a field is just `<grower>:<farm>:<field>`, every input is a standard
pipeline output, and nothing reads the boundary file or depends on how it was drawn. The same
command works for any field the pipeline has processed.

## Quick start

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
PY="${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python"

"$PY" my-farm-advisor/eda/field-season-story/src/run_field_season.py \
  --field wrightland-brothers:wrightland:wrightland-lc-03 --years 2021-2023

"$PY" my-farm-advisor/eda/field-season-story/src/smoke_field_season.py
```

`--season MM-DD:MM-DD` changes the window (default `04-01:10-31`). `--out` changes the dashboard
folder (default `dashboards/` beside `src/`). Aligned daily CSVs go to
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/eda/field-season-story/<field>/`.

## Metrics and event rules

All thresholds sit at the top of `src/field_season_metrics.py` and `src/field_season_data.py`.

| Metric / event | Rule |
|---|---|
| GDD | `(min(Tmax, 30) + max(Tmin, 10)) / 2 − 10`, floored at 0, summed |
| Heavy rain | daily rain ≥ 25.4 mm |
| Dry spell | ≥ 14 consecutive days under 2.5 mm |
| Heat wave | ≥ 3 consecutive days with Tmax ≥ 35 °C |
| Frost | any day with Tmin ≤ 0 °C |
| NDVI drop / green-up | change between consecutive scenes of ≥ 0.15 |
| Scene gap | more than 35 days between consecutive scenes (drawn dotted, never interpolated) |
| Partial scene | fewer than 90% of the fullest scene's valid pixels (hollow marker, excluded from events) |
| Sparse NDVI | fewer than 5 scenes in season: the NDVI caption says timing is approximate |

The strongest heavy-rain, dry-spell and heat-wave event are shaded through all four panels, the same
events the captions cite.

## Crop-year selection

The crop is the majority class for the field-year in the pipeline's CDL composition table, with its
share of the field (`pct`) and the runner-up recorded in the events JSON. If the table has no rows
for a requested year the run stops with a clear message; the skill never guesses a crop. The
pipeline's CDL table currently covers 2019–2023, so those are the years that can be built.

## Known limits

- Sentinel scenes arrive about monthly here, so NDVI is a coarse curve. Gaps are drawn straight, not
  interpolated, and gaps over 35 days are listed in the JSON.
- NASA POWER is gridded (about 0.5°), not a field station, so rain and extremes are regional.
- Field-mean NDVI hides within-field variation; the p10–p90 band shows its spread.
- Events describe what the data show on those dates. They do not prove cause.
