# Grower Intelligence Dashboard (skill summary)

Turns data-pipeline outputs into one self-contained HTML dashboard per grower.

- **Inputs:** field boundaries, SSURGO soil summary, NASA POWER daily weather, yearly NDVI
  composites, terrain summary — all standard runtime outputs.
- **Outputs:** `field_metrics.csv`, `field_season_metrics.csv`, `weather_monthly.csv`,
  `dashboard_fields.geojson`, `insights.json`, plus `index.html` and one page per grower, under
  `$DATA_PIPELINE_DATA_ROOT/data-pipeline/workshop/dashboard/`.
- **Scores:** soil health (seven weighted components), crop stress (within-field variability,
  same-crop peer rank, dry-spell exposure), conservation priority (soil deficit, erosion,
  ponding-prone share). All weights live in `src/metrics.py`.
- **Zones:** terrain band × soil class zones (elevation and TWI schemes) tested for wet-year vs
  dry-year behaviour; the test is null field-wide and the page says so.
- **NDVI source:** annual season-mean NDVI is rebuilt from full-coverage Sentinel scenes
  (`src/ndvi_annual.py`), because the pipeline composite is a strip for six Holland fields in 2021
  and 2023.
- **Honesty rule:** when soil, terrain and rainfall do not explain vigour differences, the page
  says so and reports the coefficients instead of naming a driver.

Full instructions, metric definitions and limitations: [GUIDE.md](GUIDE.md).
