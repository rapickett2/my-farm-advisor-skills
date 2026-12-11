# Grower Intelligence Dashboard

Builds a field-level decision-support dashboard for every field a grower operates: crop
vigour, soil capacity, seasonal water and a sustainability priority, with an explicit
statement of which factor — if any — explains the differences between fields.

Output is one self-contained HTML page per grower (Plotly.js inlined, no server, no CDN)
plus an index page. The pages are written to the runtime workspace, never into this
repository.

## When to use

- A grower asks which fields are underperforming and why.
- You need a portfolio-ready, reproducible farm dashboard from data-pipeline outputs.
- You want to compare fields on vigour after removing crop and year effects.

## Prerequisites

1. A populated runtime root from the `data-pipeline` skill (boundaries, SSURGO, weather,
   NDVI composites, terrain summaries). See `my-farm-advisor/data-pipeline/AGENTS.md`.
2. The runtime virtualenv. All dependencies except `plotly` are already there:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
V="$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python"
"$V" -m pip install plotly        # once per runtime
```

## Run

From this skill directory (`my-farm-advisor/dashboard/grower-intelligence-dashboard`):

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
V="$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python"

# 1. Integrated metrics -> tables, geojson, insights (all growers by default)
"$V" src/build_dashboard_data.py
"$V" src/build_dashboard_data.py --grower wrightland-brothers   # one grower

# 2. HTML dashboards + index
"$V" src/render_dashboard.py

# 3. End-to-end check in a temp directory (does not touch the runtime tables)
"$V" src/smoke_dashboard.py
```

Outputs land in `$DATA_PIPELINE_DATA_ROOT/data-pipeline/workshop/dashboard/`:

| File | Contents |
| --- | --- |
| `field_season_metrics.csv` | one row per field-year: crop, NDVI mean/p95/CV, peer rank, rainfall, GDD, dry-spell days |
| `field_metrics.csv` | one row per field: latest crop, soil components and score, terrain, vigour, stress, conservation priority |
| `weather_monthly.csv` | grower-level monthly rainfall and mean Tmax (growing season) |
| `dashboard_fields.geojson` | field boundaries joined to the metrics used by the map |
| `insights.json` | per-grower ranking, attribution, pooled correlations, persistent underperformers |
| `run_manifest.json` | inputs, row counts, thresholds and any fields that could not be processed |
| `index.html`, `<grower>_dashboard.html` | the dashboard itself |

The HTML is self-contained (about 4.9 MB per grower page because Plotly.js is inlined).
Open it directly in a browser, or serve the directory:

```bash
"$V" -m http.server 8000 --directory "$DATA_PIPELINE_DATA_ROOT/data-pipeline/workshop/dashboard"
```

## What the dashboard shows

1. **Stress ranking** — horizontal bars, coloured by soil health.
2. **Vigour against soil** — crop-year-adjusted NDVI versus the soil score, sized by acres.
3. **Map** — field polygons coloured by a selectable metric (soil health, stress, vigour,
   years in the grower's bottom third).
4. **Season** — monthly rainfall by year, season totals and GDD.
5. **Soil components** — heatmap of the seven sub-scores behind each soil health total.
6. **Conservation priority** — soil deficit, erosion rating and ponding-prone share.
7. **Actions** — fields above the stress threshold, most stressed, highest vigour, and an
   explicit note on what the data cannot support.

## Metric definitions

All scores are comparative inside one grower, not agronomic absolutes.

### Soil health score (0-100, higher is better)

Weighted mean of seven components; weights renormalise if a component is missing.

| Component | Weight | Rule |
| --- | --- | --- |
| Organic matter | 0.22 | linear 0.75 % → 0, 3.0 % → 100 |
| Available water | 0.20 | linear 1.0 in → 0, 4.0 in → 100 |
| pH suitability | 0.16 | `100 − |pH − 6.5| × 40` |
| CEC | 0.12 | linear 6 → 0, 25 meq → 100 |
| Drainage | 0.12 | well 100, moderate 85, somewhat poor 60, poor 40, very poor 25 |
| Texture balance | 0.10 | best at 26 % clay, penalised for sand above 45 % |
| Erosion | 0.08 | none 100, slight 90, moderate 60, severe 20 |

### Crop stress index (0-100, higher is worse)

`0.40 × within-field NDVI CV + 0.40 × (1 − peer rank) + 0.20 × dry-spell days`, each term
min-max scaled inside the grower. The peer term is a percentile against the same grower,
crop and year, so rotation does not masquerade as stress. Peers are ranks rather than raw
residuals because between-field NDVI differences here are only a few thousandths and
min-max scaling the magnitude would turn sensor noise into a ranking.

### Crop-year-adjusted vigour

`mean NDVI across all field-years + mean peer residual`. Removing the crop-year median
before averaging stops rotation from masquerading as vigour — in this runtime double-crop
soybean averages 0.47 season NDVI against 0.35 for cotton, while corn (0.36) is close to
soybean (0.37).

### Conservation priority (0-100, higher is sooner)

`0.50 × soil-health deficit + 0.30 × erosion rating + 0.20 × ponding-prone share` (share
scaled across the grower). Terrain is a tie-breaker here: median slope is under 3 % on
these delta fields, so slope and TWI carry little signal.

### Dry-spell days

Days inside runs of ≥14 consecutive days below 2.5 mm within the Apr 1 – Oct 31 window.

## Limitations (state these when presenting)

- **Rainfall cannot separate fields inside a farm.** NASA POWER is ~0.5° gridded; every
  field in a grower shares one cell, so `precip_mean_in` and `dry_spell_days` are constant
  within a grower. The dashboard says so instead of implying field-level rain differences.
- **Between-field NDVI differences are small**: within a grower the standard deviation of
  season-mean NDVI is 0.016–0.034 (widest field-to-field gap 0.14). Pooled correlations with
  soil, slope and ponding are all non-significant in this runtime (|rho| < 0.14, p > 0.4);
  the dashboard reports the coefficients rather than inventing a driver.
- **Attribution is a correlation, not a cause.** With 10 fields per grower, |rho| ≈ 0.56
  is needed for significance; the pooled n = 30 test is the more powerful check.
- **NDVI composites are season means** at Sentinel/Landsat resolution, not peak biomass.
  Fallow years are excluded from vigour baselines and flagged as fallow elsewhere.
- **Terrain products come from mixed sources** (Arkansas 0.5 m state lidar; 1 m USGS 3DEP
  for Missouri and Mississippi). Missouri fields on a quad seam are mosaics of two
  adjacent tiles.
- **Scores are relative.** A soil health score of 40 means "low for this grower", not
  "unsuitable for crops".

## Files

```text
grower-intelligence-dashboard/
├── GUIDE.md                  this file
├── README.md                 short pointer for the repository README
├── requirements.txt
├── examples/                 committed screenshots (one per grower)
└── src/
    ├── metrics.py            every weight, ramp and threshold, plus attribution
    ├── build_dashboard_data.py  stage 1: runtime outputs -> tidy tables
    ├── render_dashboard.py   stage 2: tables -> self-contained HTML
    └── smoke_dashboard.py    end-to-end check in a temp directory
```
