# Field Season Story

One aligned mini-dashboard per field-year, built only from data-pipeline outputs: Sentinel-2 NDVI,
NASA POWER daily weather and USDA CDL crop-year information on a shared date axis.

Start with [`GUIDE.md`](GUIDE.md) for inputs, rules and the command; agents also read
[`AGENTS.md`](AGENTS.md).

## What it produces

For each year requested, in [`dashboards/`](dashboards/):

| File | Content |
|---|---|
| `<field>_<year>_dashboard.png` | Four panels on one date axis: NDVI, precipitation, temperature/extremes, cumulative GDD, plus generated captions |
| `<field>_<year>_events.json` | Crop and CDL purity, season metrics, per-scene NDVI (with valid-pixel fraction), detected events, captions |

An aligned daily CSV (rain, Tmax/Tmin, daily and cumulative GDD) is written to the runtime
`eda/field-season-story/<field>/` folder and is not committed.

## Committed dashboards

Field `wrightland-lc-03` (Lee Co., AR; grower-drawn boundary):

| Year | CDL crop | Image |
|---|---|---|
| 2021 | Corn (CDL 96.4%) | [`wrightland-lc-03_2021_dashboard.png`](dashboards/wrightland-lc-03_2021_dashboard.png) |
| 2022 | Soybeans (CDL 96.5%) | [`wrightland-lc-03_2022_dashboard.png`](dashboards/wrightland-lc-03_2022_dashboard.png) |
| 2023 | Soybeans (CDL 96.8%) | [`wrightland-lc-03_2023_dashboard.png`](dashboards/wrightland-lc-03_2023_dashboard.png) |
| 2024 | Soybeans (CDL 99.0%) | [`wrightland-lc-03_2024_dashboard.png`](dashboards/wrightland-lc-03_2024_dashboard.png) |
| 2025 | Fallow/Idle Cropland (CDL 98.1%) | [`wrightland-lc-03_2025_dashboard.png`](dashboards/wrightland-lc-03_2025_dashboard.png) |

## Scope

Static Python output only (matplotlib, pandas, numpy, rasterio). One field and one season per image, not a
cross-field report; for that see [`../field-eda/`](../field-eda/). No interactive maps or soil.
