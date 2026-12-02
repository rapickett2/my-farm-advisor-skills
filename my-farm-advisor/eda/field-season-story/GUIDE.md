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

## Prerequisites

- A completed data-pipeline run for the field, with, under `fields/<field>/`: `weather/daily_weather.csv`
  and `satellite/sentinel/manifest.json` plus its `*_ndvi.tif` scenes; and, under the farm,
  `derived/tables/<farm>_cdl_<years>_full_composition.csv`. See `../../data-pipeline/README.md`.
- The runtime venv Python (`pandas`, `numpy`, `rasterio`, `matplotlib`).
- `DATA_PIPELINE_DATA_ROOT` exported as an absolute path.

## Quick start

Run from the repository root.

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
PY="${DATA_PIPELINE_DATA_ROOT}/data-pipeline/.venv/bin/python"

# list the fields you can use: <grower>/farms/<farm>/fields/<field>
ls -d "${DATA_PIPELINE_DATA_ROOT}"/data-pipeline/growers/*/farms/*/fields/*

"$PY" my-farm-advisor/eda/field-season-story/src/run_field_season.py \
  --field wrightland-brothers:wrightland:wrightland-lc-03 --years 2021-2025

"$PY" my-farm-advisor/eda/field-season-story/src/smoke_field_season.py
```

The smoke test builds one field-year into a temp folder, so it needs the same runtime data (default
field `wrightland-lc-03`, year 2021; override with `--field` and `--year`).

`--season MM-DD:MM-DD` changes the window (default `04-01:10-31`). `--out` changes the dashboard
folder (default `dashboards/` beside `src/`). Aligned daily CSVs go to
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/eda/field-season-story/<field>/`.

## Metrics and event rules

All thresholds sit at the top of `src/field_season_metrics.py` and `src/field_season_data.py`. Change one
there and the events, plot lines, labels and captions all follow. Each events JSON records the values
used under `thresholds`. The 7-day rain mean is written to the aligned daily CSV but not plotted.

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
for a requested year the run stops with a clear message; the skill never guesses a crop. When a farm
has several composition tables it uses the one whose years end latest.

### CDL years beyond 2023

The pipeline's CDL step (`ingest/download_cdl.py`) builds 2019–2023 by default
(`DEFAULT_CDL_LATEST_YEAR = 2023`), and in farm mode it ignores `--cdl-years` and `--cdl-latest-year`.
The shared state rasters for 2024–2025 can already be present (the shared-data initialization
defaults to 2025), so the same step can be rerun with only its year window changed. This writes the
`<farm>_cdl_2021_2025_full_composition.csv` table that `lib/paths.py` already prefers, and it
re-derives the 2021–2023 year tables byte-for-byte:

```bash
cd "${DATA_PIPELINE_DATA_ROOT}/data-pipeline/src/scripts/ingest"
AG_GROWER_SLUG=<grower> AG_FARM_SLUG=<farm> "$PY" - <<'PYEOF'
import sys
sys.argv = ["download_cdl.py"]
sys.path.insert(0, ".")
import download_cdl
download_cdl._target_cdl_years = lambda *a, **k: [2025, 2024, 2023, 2022, 2021]
download_cdl.main()
PYEOF
```

It also rewrites `<farm>_crop_rotation.csv` for the new window, so back up the farm's `derived/tables/`
first if other outputs depend on the old rotation history.

## Known limits

- Sentinel scenes arrive about monthly here, so NDVI is a coarse curve. Gaps are drawn straight, not
  interpolated, and gaps over 35 days are listed in the JSON.
- NASA POWER is gridded (about 0.5°), not a field station, so rain and extremes are regional.
- Field-mean NDVI hides within-field variation; the p10–p90 band shows its spread.
- Partial scenes (under 90% of the fullest scene's valid pixels, usually cloud) are plotted hollow and
  excluded from events, which can leave few usable scenes; the NDVI caption then says so.
- A fallow or non-crop year (a CDL class such as Fallow/Idle Cropland) is built like any other; its
  flat NDVI is the finding, not a failure.
- Events describe what the data show on those dates. They do not prove cause.
