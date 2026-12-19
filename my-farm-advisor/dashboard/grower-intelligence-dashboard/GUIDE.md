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

# 1. Annual NDVI from full-coverage scenes (cached; needed by steps 3, 4 and 5)
"$V" src/ndvi_annual.py

# 2. Terrain screen: leveled ground / irrigation fit from the DEM
"$V" src/terrain_leveling.py        # writes terrain_leveling.csv

# 3. Integrated metrics -> tables, geojson, insights (merges terrain_leveling.csv)
"$V" src/build_dashboard_data.py
"$V" src/build_dashboard_data.py --grower wrightland-brothers   # one grower

# 4. Zones, then zone wet/dry response
"$V" src/build_zones.py
"$V" src/build_zone_response.py

# 5. HTML dashboards + index (grower pages + zone detail pages per grower)
"$V" src/render_dashboard.py

# 6. Diagnostics + end-to-end check (neither touches the runtime tables)
"$V" src/diagnose_dashboard.py      # writes diagnostics.md / diagnostics.json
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
| `ndvi_annual/<field>_<year>_ndvi.tif` | season-mean NDVI rebuilt from full-coverage Sentinel scenes |
| `zones/zones_elevation.geojson`, `zones/zones_twi.geojson` | terrain-band × soil-class zones |
| `zones/zone_year_ndvi.csv`, `zones/zone_response.csv` | zone × year NDVI and wet/dry response per zone |
| `zones/zone_stats.json` | scheme comparison, crop response and irrigation split |
| `terrain_leveling.csv` | per field: relief ft, plane grade %, planarity RMSE ft, terrain_class (leveled / furrow / pivot / dryland screen) |
| `diagnostics.md`, `diagnostics.json` | last diagnostic run: layer checks, stats limits, window comparison |
| `index.html`, `<grower>_dashboard.html` | the dashboard itself (6 charts) |
| `<grower>_zones.html` | full zone analysis behind section 7 (map, scatter, four tables) |

The HTML is self-contained (about 4.7 MB per grower page and 5.1 MB per zone page because
Plotly.js is inlined).
Open it directly in a browser, or serve the directory:

```bash
"$V" -m http.server 8000 --directory "$DATA_PIPELINE_DATA_ROOT/data-pipeline/workshop/dashboard"
```

## What the dashboard shows

1. **Stress ranking** — horizontal bars, coloured by soil health.
2. **Vigour against soil** — crop-year-adjusted NDVI versus the soil score, sized by acres.
3. **Map** — field polygons coloured by a selectable metric (soil health, stress, vigour,
   years in the grower's bottom third), followed by the terrain screen table (leveled / furrow /
   pivot / dryland fit from the DEM, with grade, planarity RMSE and relief).
4. **Season** — monthly rainfall by year, season totals and GDD.
5. **Soil components** — heatmap of the seven sub-scores behind each soil health total.
6. **Conservation priority** — soil deficit, erosion rating and ponding-prone share.
7. **Zone response summary** — the field-wide null in two sentences, linking to
   `<grower>_zones.html`. The zone map, scatter, scheme/crop/irrigation tables live there so the
   grower page stays readable.
8. **Actions** — fields above the stress threshold, most stressed, highest vigour, and an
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

### Annual NDVI (why not the pipeline composite)

`ndvi_annual.py` builds the season-mean NDVI used everywhere here from Sentinel NDVI
scenes that cover the field fully (≥ 90 % of the best scene's in-field pixel count). It exists
because the pipeline `ndvi_year_<year>_composite.tif` is built on the first scene's grid: for six
Holland fields that is a 5 × 54 strip covering 4–17 % of the field in 2021 and 2023, and the
the composite also resamples partial swaths onto the full grid. `--months 6-7 --out-dir <dir>`
builds a peak-window variant instead (used for the Jun–Jul sensitivity check; see below).
Rebuilding changes the numbers
(within-grower mean NDVI moves from about 0.35–0.38 to 0.31–0.34) and it removed three of the
four "persistent underperformer" labels that the broken composites had produced — treat the
earlier figures as superseded.

**Scene-query cap (fixed).** `search_features` in `download_satellite_imagery.py` asked for
`limit=72` STAC items, and Planetary Computer returns them newest-first. A field that intersects
four MGRS tiles has more than 120 qualifying items in a season, so 72 reached back only to early
August: `holland-ho-01`–`ho-06` lost March–July in 2022 and 2023, and the three-tile fields
`ho-07`–`ho-10` lost June–July. The limit is now 1000; after re-ingest and a rebuild of both
windows every field-year covers March–November (at least 8 months), and `diagnose_dashboard.py`
checks manifest month coverage so a truncated query cannot hide behind an existing file.

### Zone wet/dry response (section 7)

`build_zones.py` intersects a within-field terrain tercile with a soil class (drainage × clay
band) on the 10 m NDVI grid, keeping zones ≥ 2 acres and ≥ 30 pixels. Two schemes are built:
elevation zones and TWI zones (TWI median-filtered 3×3 before banding). `build_zone_response.py`
samples annual NDVI per zone, converts each zone-year to an anomaly against its own field mean
(removing crop and season), and compares the two wettest with the two driest growing seasons per
grower:

- **wet-sensitive** — Δ ≤ −0.02 NDVI and every wet-year anomaly sits below every dry-year one
- **dry-sensitive** — Δ ≥ +0.02 with the reverse separation
- **stable-high / stable-low** — consistent offset, |Δ| < 0.02
- **unclassified** — fails the separation test

**Result in this runtime:** 25.1 % (elevation) and 29.5 % (TWI) of zones classify. The rank
correlation between terrain position and Δ is −0.04 (p = 0.61) and −0.10 (p = 0.17) — no
field-wide support in the all-season mean for "low zones lose in wet years, high zones lose in
dry years". Pivot fields give raw rho −0.20 (elevation, p = 0.27) and −0.08 (TWI, p = 0.64);
crop-controlled per field only `holland-ho-06` is consistent (+0.63 elevation, −0.60 TWI, both
p = 0.02) while the other three are small and disagree; treat it as a field to inspect.

**Crop control.** Rotations here line up with wetness — in the dry years (2022–2023) corn and peanuts were
common and cotton was not; in the wet years (2024–2025) cotton dominated. A raw wet-minus-dry contrast
therefore mixes crop tolerance with moisture response. `build_zone_response.py` also computes a
crop-controlled Δ: anomalies are centred within each field × crop pair and only years growing the same crop
are compared. Across all fields it stays near zero (elevation rho −0.04, p = 0.62; TWI −0.11, p = 0.15), and
the per-grower signs disagree (Coahoma +0.27 raw / +0.13 crop-controlled; Steele +0.03 / +0.22
elevation and −0.17 / −0.32 TWI, p = 0.01; Wrightland −0.30, p = 0.015 / −0.38, p = 0.006). The strong
negative at Wrightland is the opposite of the hypothesis, so the honest reading for the all-season
metric is "no consistent terrain effect", not a directional finding.

**Irrigation and elevation vintage.** Irrigation is recorded as `pivot` (lc-07, lc-08, ho-06, ch-03),
`precision_leveled` (lc-05, confirmed by the grower) and `non_pivot` (the other 25). Non-pivot zones show no crop-controlled
signal (elevation −0.11, TWI −0.04). Across the four pivot fields the aggregate is weak and mixed
(crop-controlled elevation +0.19, p = 0.30; TWI −0.28, p = 0.08) and rests on `holland-ho-06` (+0.63 /
−0.60), while `wrightland-lc-07` −0.27, `wrightland-lc-08` +0.20 and `coahoma-ch-03` −0.14 agree only
weakly. The one precision-leveled field (lc-05) has the lowest
stress index in the programme (6.2) and 0 % bottom-third seasons, consistent with more uniform water
after grading — a single field, so context rather than evidence. Elevation also has no single vintage: Arkansas uses 2026 state lidar (after the
NDVI years), Missouri 2014 3DEP and Mississippi 2018; 2011→2026 lidar change in Arkansas shows 0.1–14.6 %
of area changed (`wrightland-lc-03` 14.6 %, `lc-09` 10.9 %). Dropping those two graded fields strengthens
rather than weakens the Wrightland negative (rho −0.48, p = 0.002), so grading is not the cause.

**Crop moisture response** (same field, same crop, wet minus dry NDVI; `zone_stats.json → crop_response`):
soybeans +0.080 (12 fields, 83 % positive), corn +0.006 (5 fields, 60 %), cotton −0.002 (11 fields,
45 %). So cotton does not benefit from wet years while soybean does — the crop effect the zone
test has to separate out.

**Peak-window check (Jun–Jul only):** the all-months mean includes March bare soil and November
senescence, and the per-field scene months varied until the ingest query was fixed (see below).
The comparison was repeated on Jun–Jul scenes only (`ndvi_annual.py --months 6-7 --out-dir
…/ndvi_annual_junjul`, then `build_zone_response.py --annual-dir … --out-dir …/zones_junjul`). On
the repaired data (all 150 field-years) the effect roughly doubles (mean |Δ| 0.019 elevation,
0.024 TWI; classified 42 % / 49 %) and the crop-controlled correlation becomes significant in
both schemes: elevation +0.17 (p = 0.036), TWI −0.19 (p = 0.017). Both signs describe one
gradient — higher elevation is drier and higher TWI is wetter, so wetter positions lose ground in
wet years. It is a small peak-canopy effect, absent from the all-season mean; treat it as a
reason to check drainage on wet zones in wet seasons, not a field-wide rule. The all-season
metric stays primary because it is what the dashboard scores and because the crop response has
the same sign in both windows (Jun–Jul: corn +0.053, soybean +0.037, cotton −0.023). The zone page
shows the all-season vs Jun–Jul comparison as a table ("Peak-window check"), read from
`zones_junjul/zone_stats.json` when present.

### Terrain screen (leveling and irrigation fit)

`terrain_leveling.py` resamples each field's clipped DEM to 10 m, fits a plane to the surface and
records the plane's grade (%), the residual RMSE about the plane (how close the field is to a
uniform grade) and p95−p5 relief. Classification (a terrain screen only — soil intake, water
supply, field shape and cost decide the system):

| Class | Rule |
| --- | --- |
| leveled (planar) | residual RMSE ≤ 0.25 ft (~3 in from a plane) |
| furrow-suitable | grade 0.12–0.5 % and residual ≤ 0.85 ft |
| pivot (flat, potholed) | grade < 0.12 % with larger residuals (poor furrow drainage) |
| pivot/engineer review | grade 0.12–0.5 % but rough, or relief 5–10 ft |
| dryland/earthworks | grade ≥ 0.8 % or relief ≥ 10 ft |

Validation in this runtime: the grower-confirmed precision-leveled field (`wrightland-lc-05`,
residual 0.088 ft) ranks **1st of 30** on planarity, and all four recorded pivots fall in a pivot
class. Across fields, planarity and relief track within-field NDVI CV (rho +0.49 / +0.45,
p = 0.01) but not mean vigour or stress (rho +0.06 / +0.14). Planarity is affected by DEM source
(AR 0.5 m 2026 lidar; MO 2014 and MS 2018 1 m 3DEP), so read the ranking within a state.

## Limitations (state these when presenting)

- **Rainfall cannot separate fields inside a farm.** NASA POWER is ~0.5° gridded; every
  field in a grower shares one cell, so `precip_mean_in` and `dry_spell_days` are constant
  within a grower. The dashboard says so instead of implying field-level rain differences.
- **Between-field NDVI differences are small**: within a grower the standard deviation of
  season-mean NDVI is 0.012–0.017. Pooled correlations with soil, slope, ponding and
  within-field CV are all non-significant in this runtime (|rho| < 0.10, p > 0.6); the dashboard
  reports the coefficients rather than inventing a driver.
- **Only one field persists as a bottom-third performer** (`coahoma-ch-04`, 3 of 5 seasons) on the
  rebuilt NDVI. Any single-season ranking is weak; check the persistence columns before acting.
- **Zone classification needs complete separation between two wet and two dry years**, so it is
  deliberately conservative: with five seasons most zones stay unclassified and the null result
  should be read as "not detectable at this resolution", not "no effect exists".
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
    ├── metrics.py              every weight, ramp and threshold, plus attribution
    ├── ndvi_annual.py          season-mean NDVI from full-coverage Sentinel scenes
    ├── build_dashboard_data.py stage 1: runtime outputs -> tidy tables
    ├── build_zones.py          terrain band x soil class zones
    ├── build_zone_response.py  zone anomalies, wet/dry classes, scheme comparison
    ├── render_dashboard.py     stage 2: tables -> self-contained HTML
    └── smoke_dashboard.py      end-to-end check in a temp directory
```
