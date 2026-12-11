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
- **Honesty rule:** when soil, terrain and rainfall do not explain vigour differences, the page
  says so and reports the coefficients instead of naming a driver.

Full instructions, metric definitions and limitations: [GUIDE.md](GUIDE.md).
