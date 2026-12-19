# Final Project — change log

Branch `final-project` on the public fork `rapickett2/my-farm-advisor-skills`, branched from
`assignment-3` (`e441fdd`). Planned in plan mode and built in build mode.

## What was added

One new skill area, `my-farm-advisor/dashboard/`, with one sub-skill:
`grower-intelligence-dashboard/`. Routed from `my-farm-advisor/SKILL.md` and `INDEX.md` via the
new `dashboard/INDEX.md`. Nothing else changed except the final-project section in the root
`README.md`, this change log and `SUPPLEMENTARY_DASHBOARD_INFO.md`.

| File | Purpose |
| --- | --- |
| `src/metrics.py` | Every weight, ramp, threshold, the soil/stress/conservation scores, attribution and pooled correlation |
| `src/build_dashboard_data.py` | Stage 1: runtime outputs → `field_season_metrics.csv`, `field_metrics.csv`, `weather_monthly.csv`, `dashboard_fields.geojson`, `insights.json`, `run_manifest.json` |
| `src/render_dashboard.py` | Stage 2: tables → self-contained Plotly HTML, one page per grower plus `index.html` |
| `src/ndvi_annual.py` | Season-mean NDVI from full-coverage Sentinel scenes (fixes truncated composites) |
| `src/build_zones.py` | Terrain band × soil class zones for two schemes (elevation, TWI) |
| `src/build_zone_response.py` | Zone anomalies, wet/dry classification, scheme comparison, pivot case study |
| `src/smoke_dashboard.py` | End-to-end check in a temp directory (row counts, year coverage, score ranges, geojson join, zone outputs, chart count, inlined plotly.js, no visible nan/None) |
| `GUIDE.md`, `README.md`, `requirements.txt` | Run instructions, metric definitions, limitations |
| `examples/*.png` | Committed screenshots of the three grower dashboards |
| `my-farm-advisor/dashboard/INDEX.md` | Area index |
| `README.md` (root) | Final-project section: scope, screenshots, rerun commands, findings, limitations |
| `SUPPLEMENTARY_DASHBOARD_INFO.md` | Project overview, datasets, dashboard explanation, analytical interpretation, AI usage |

## Decisions

- **One story, not a chart catalogue.** The dashboard answers "which fields underperform, and
  is it soil, water or season" — every section serves that question.
- **Grower-level, all fields.** Each page covers all 10 fields of one grower; the index page
  links the three. No field is dropped to make a layout work.
- **Self-contained HTML, no server.** Plotly.js is inlined so a page opens offline (~4.9 MB).
  A Streamlit/Dash app would have been heavier to host and would not survive as a file
  deliverable; the brief allows Plotly.
- **Crop-year-adjusted vigour** rather than raw NDVI means. Rotation dominates between-field
  NDVI (double-crop soybean 0.47 vs cotton 0.35), so raw means would rank rotation, not
  management.
- **Peer percentile, not peer residual magnitude.** Residuals against same-crop peers have a
  median absolute value of 0.011; min-max scaling those would turn sensor noise into a
  ranking.
- **Report the null result.** Pooled correlations with soil, slope, ponding and within-field
  CV are all non-significant. The page says so, explains why rainfall cannot help (one NASA
  POWER cell per farm), and leads with persistence instead.
- **Outputs live in the runtime**, never in the checkout: tables and HTML under
  `$DATA_PIPELINE_DATA_ROOT/data-pipeline/workshop/dashboard/`, with only screenshots
  committed.

## Problems found while building, and fixes

### Elevation gaps on six Missouri fields (pipeline bug, fixed)

Six Holland fields had only 31–86 % elevation coverage inside their boundary. Cause: the DEM
clip accepted a single 3DEP quarter-quad, and `MAX_REAL_CLIPPED_NODATA_RATIO = 0.75` let
`holland-ho-02` pass at 0.728 nodata. Three fixes in
`data-pipeline/src/scripts/ingest/download_dem_terrain.py`:

1. **Mosaic sibling tiles.** `_mosaic_tile_family()` groups candidates of the same lidar
   project (tile token and trailing product id stripped from `source_name`) and downloads
   every intersecting quad, so `clip_dem_tiles_to_buffer()` mosaics them.
2. **Measure coverage inside the field.** `_inspect_clipped_dem()` now takes the boundary
   geometry and reports `nodata_ratio_in_field`. The old check measured the buffered rectangle,
   so an irregular field could fail on corner nodata; the threshold is now 0.02 against the
   field polygon.
3. **Prefer already-cached evidence.** `_prefer_cached_project_family()` switches to the
   project family whose tiles are already cached, and `_candidate_retry_order()` tries it
   first, so a re-run does not re-download hundreds of MB of an equally valid neighbouring
   project.

A `--field-slug` option was added for targeted re-runs.

**Verification:** all 30 fields now report 100.0 % in-field coverage; `holland-ho-01…06` are
two-tile mosaics; `holland-ho-07…10` checksums are byte-identical to before; a repeat farm run
did 9 skips and 1 rebuild in 11.7 s.

### Truncated NDVI composites on six Holland fields (data bug, fixed)

While listing available inputs, six Holland fields (`ho-01…ho-06`) had `ndvi_year_2021` and
`ndvi_year_2023` composites built on a 5 × 54 strip covering 4–17 % of the field, because
`generate_ndvi_composites.py` takes its grid from the first scene it reads and resamples partial
swaths onto it. Every field-year has at least two full-coverage Sentinel scenes (median eight),
so `src/ndvi_annual.py` rebuilds annual NDVI as the mean of full-coverage scenes only and caches
it per field-year.

Consequences, all corrected: within-grower mean NDVI moved from 0.35–0.38 to 0.31–0.34; three of
the four earlier "persistent underperformer" labels (`wrightland-lc-02`, `wrightland-lc-09`,
`holland-ho-04`) disappeared, leaving only `coahoma-ch-04`; and 2023 — one of Missouri's two dry
years — is now usable for the zone analysis.

### Renderer defects found in visual QA

- **Blank charts.** Figure scripts ran before the inlined plotly.js; the library now loads in
  `<head>`.
- **Letterboxed map.** `scaleanchor` forced Plotly to expand an axis. Coordinates are now
  projected locally (latitude scaled by `1/cos(lat)`) and the figure height follows the data
  aspect; fields fill ~75 % of the card.
- **Missing colourbar after switching metric.** Each metric group now carries its own
  colourbar, revealed with the group.
- **Contradictory attribution.** Steele-Cooter was labelled "soil-limited" at rho = −0.56. The
  logic now respects the expected sign and reports "inverse to soil" instead.
- **Wrapped field ids** in the action table; first column is now nowrap.

### Data decisions corrected after checking the numbers

- The claim "corn carries higher NDVI" was wrong (corn 0.361 vs soybean 0.367); rotation
  differences are documented with measured values instead.
- "NDVI differs by 0.03–0.05" was replaced by the measured within-grower SD (0.012–0.017,
  widest gap 0.14).

## Zone wet/dry response (added after the first submission pass)

Two zoning schemes are built for all 30 fields — within-field elevation tercile × soil class
(drainage × clay band), and the same with TWI — then sampled against the rebuilt annual NDVI.
Each zone-year is an anomaly against its own field mean; the two wettest and two driest years per
grower are compared, and a zone is classified only when every wet-year anomaly sits on one side of
every dry-year anomaly.

| Scheme | Zones | Classified | Mean \|Δ\| | rho (terrain vs Δ) | p |
| --- | --- | --- | --- | --- | --- |
| Elevation | 171 | 25 % | 0.011 | −0.04 | 0.61 |
| TWI | 190 | 30 % | 0.012 | −0.10 | 0.17 |

**The hypothesis is not supported in the all-season mean** (low areas worse in wet years, high
areas worse in dry years). Pivot fields give raw rho −0.20 (elevation, p = 0.27) and −0.08 (TWI,
p = 0.64); crop-controlled, only `holland-ho-06` is consistent across schemes (+0.63 / −0.60, both
p = 0.02) while the other three are small and disagree, so the dashboard presents that as a field
to inspect, not a finding.

**Crop control and crop moisture response.** Rotations line up with wetness (corn in dry years, cotton in
wet years), so `build_zone_response.py` also computes a crop-controlled Δ — anomalies centred within each
field × crop pair, comparing only same-crop years. Across all fields it stays near zero (elevation rho −0.04,
p = 0.62; TWI −0.11, p = 0.15). Per grower the signs disagree: Coahoma +0.27/+0.13, Steele +0.03/+0.22
elevation and −0.17/−0.32 TWI (p = 0.01), Wrightland −0.30 (p = 0.015)/−0.38 (p = 0.006) — the last is
significant but opposite the hypothesis. Crop moisture response (same field, same crop, wet minus dry
NDVI): soybeans +0.080 (12 fields, 83 % positive), corn +0.006 (5 fields, 60 %), cotton −0.002 (11 fields,
45 %). The dashboard now shows the crop-controlled column and the crop-response table.

**Section 7 trimmed to a summary + linked zone page.** The grower dashboard had grown to eight
full sections; section 7 now carries the two-sentence verdict and the crop line and links to
`<grower>_zones.html`, which holds the zone map, scatter and scheme / crop / pivot / irrigation
tables. Grower page is 6 charts (~4.7 MB), zone page 2 charts (~5.1 MB). Smoke asserts both pages.

**Irrigation and elevation vintage.** Irrigation metadata now distinguishes `pivot` (lc-07, lc-08, ho-06,
ch-03), `precision_leveled` (lc-05, confirmed by the grower) and `non_pivot` (25 fields). Non-pivot zones show no
crop-controlled signal (elevation −0.11, TWI −0.04); across the four pivots the aggregate is weak and mixed
(elevation +0.19, p = 0.30; TWI −0.28, p = 0.08) and rests on `holland-ho-06` (+0.63 / −0.60), while the
other three agree only weakly. Elevation vintage varies by state (AR 2026 lidar after the NDVI years, MO 2014 3DEP, MS 2018)
and Arkansas 2011→2026 change is 0.1–14.6 % of area; dropping the two graded fields (`lc-03`, `lc-09`)
strengthens the Wrightland negative (rho −0.48, p = 0.002), so grading does not explain it. Both are now
on the page and in `zone_stats.json → by_irrigation`.

**Peak-window check (Jun–Jul only), after fixing the STAC query cap.** `search_features` asked for
`limit=72` items and Planetary Computer returns them newest-first; four-tile fields have >120
qualifying items a season, so the query reached back only to August for `holland-ho-01`–`ho-06`
(losing March–July 2022–2023) and to June for the three-tile `ho-07`–`ho-10`. The limit is now
1000; after re-ingest and rebuilding both windows all 150 field-years cover March–November (≥8
months) and `diagnose_dashboard.py` checks manifest month coverage. On the repaired data Jun–Jul
gives mean |Δ| 0.019 (elevation) / 0.024 (TWI), classified 42 % / 49 %, with crop-controlled
correlation elevation +0.17 (p = 0.036) and TWI −0.19 (p = 0.017) — both signs describing the same
gradient (higher elevation = drier, higher TWI = wetter): wetter positions lose ground in wet years.
It is a small peak-canopy effect, absent from the all-season mean, so the all-season metric stays
primary and this is reported as window-dependent. Jun–Jul crop response: corn +0.053 (5 fields,
100 % positive), soybean +0.037 (12, 67 %), cotton −0.023 (11, 36 %).

**Zone map readability.** The first zone map had no field names, no background, no hover and only explained two of
the five colours. `fig_zone_map` now draws the zones as a plain Plotly scatter plot (so it works from a double-clicked
file) with the field boundaries and names on top, hover text (field, soil class, terrain band, acres, wet − dry NDVI),
an Esri satellite image behind it (fetched when the page opens) and a second dropdown for an offline outlines-only
view. The initial extent contains every field. A "How to read the map" box defines all five colours. An earlier attempt
using a tiled map engine was discarded: Chromium does not run it from `file://`, and it cut fields off the default view.

Zone geometry is cleaned before writing: fragments under 0.25 acres are dropped and ring
coordinates simplified, so each zone is one polygon — without that the TWI scheme produced over
2,000 polygon traces and the interactive map lagged.

## Results

| Grower | Fields | Acres | Soil health | Stress | Season NDVI |
| --- | --- | --- | --- | --- | --- |
| Wrightland Brothers (AR) | 10 | 911.0 | 39.8 | 35.4 | 0.34 |
| Steele-Cooter Farms (MO) | 10 | 519.7 | 48.9 | 41.4 | 0.34 |
| Coahoma (MS) | 10 | 708.6 | 43.6 | 36.0 | 0.31 |

- Persistent underperformer (bottom third in 3 of 5 seasons): `coahoma-ch-04`.
- Most stressed per grower: `wrightland-lc-09` (62.3), `holland-ho-04` (67.1),
  `coahoma-ch-02` (51.1).
- Pooled drivers (n = 30, grower-centred): soil rho −0.06 (p 0.75), within-field CV 0.03
  (p 0.87), slope −0.08 (p 0.68), ponding 0.01 (p 0.95).
- Zone response (all-season): elevation rho −0.04 (p 0.61), TWI rho −0.10 (p 0.17) — null.
  Jun–Jul peak window, crop-controlled: elevation +0.17 (p 0.036), TWI −0.19 (p 0.017).
- Terrain screen (`terrain_leveling.py`, DEM plane fit): LC 05 ranks 1st of 30 on planarity
  (0.088 ft residual) and 4/4 recorded pivots land in a pivot class; classes 8 leveled-like,
  7 furrow-suitable, 9 pivot (flat, potholed), 4 pivot/review, 2 dryland/earthworks. Planarity
  and relief track within-field NDVI CV (rho +0.49 / +0.45, p 0.01), not mean vigour or stress.
- Terrain screen columns (`terrain_class`, `plane_slope_pct`, `plane_resid_rmse_ft`,
  `terrain_relief_ft`) merged into `field_metrics.csv`; shown as a table in dashboard section 3
  and as a column on the zone page pivot table.

## Validation

- `"$V" src/smoke_dashboard.py` → `PASS: dashboard build, metrics and HTML render` (~22 s, now
  also builds zones and zone response in the temp directory).
- All four pages load with 8/8 charts drawn and no console errors; the field-map metric selector
  and the zone-map scheme selector both switch colours and colourbar together.
- `bash -n scripts/validate.sh && ./scripts/validate.sh`.
- Runtime tables and HTML are not committed; `git status` shows only the new skill, index
  routing, README section, change log and supplementary document.

## Not done

- No public hosting of the HTML (deliverable is a file, as agreed). Serving it is one command.
- No within-field zone layer on the map; the Assignment 3 zone products would be the natural
  next step, and the dashboard says so in its "what the numbers cannot say" card.
- Planting-window and dry-spell thresholds are analyst choices, not source facts, and are
  labelled as such in the GUIDE.
