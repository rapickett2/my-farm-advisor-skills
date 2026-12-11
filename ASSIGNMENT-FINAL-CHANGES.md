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
| `src/smoke_dashboard.py` | End-to-end check in a temp directory (row counts, year coverage, score ranges, geojson join, chart count, inlined plotly.js, no visible nan/None) |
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
- "NDVI differs by 0.03–0.05" was replaced by the measured within-grower SD (0.016–0.034,
  widest gap 0.14).

## Results

| Grower | Fields | Acres | Soil health | Stress | Season NDVI |
| --- | --- | --- | --- | --- | --- |
| Wrightland Brothers (AR) | 10 | 911.0 | 39.8 | 30.5 | 0.369 |
| Steele-Cooter Farms (MO) | 10 | 519.7 | 48.9 | 40.3 | 0.378 |
| Coahoma (MS) | 10 | 708.6 | 43.6 | 48.7 | 0.349 |

- Persistent underperformers (bottom third in 3 of 5 seasons): `wrightland-lc-02`,
  `wrightland-lc-09`, `holland-ho-04`, `coahoma-ch-04`.
- Most stressed per grower: `wrightland-lc-09` (67.0), `holland-ho-04` (66.7),
  `coahoma-ch-10` (63.8).
- Pooled drivers (n = 30, grower-centred): soil rho −0.03 (p 0.89), within-field CV −0.14
  (p 0.45), slope 0.08 (p 0.68), ponding −0.11 (p 0.57).

## Validation

- `"$V" src/smoke_dashboard.py` → `PASS: dashboard build, metrics and HTML render` (~6 s).
- All four pages load with 6/6 charts drawn and no console errors; the metric selector switches
  colours and the colourbar title together (44 traces, 11 visible per state).
- `bash -n scripts/validate.sh && ./scripts/validate.sh`.
- Runtime tables and HTML are not committed; `git status` shows only the new skill, index
  routing, README section, change log and supplementary document.

## Not done

- No public hosting of the HTML (deliverable is a file, as agreed). Serving it is one command.
- No within-field zone layer on the map; the Assignment 3 zone products would be the natural
  next step, and the dashboard says so in its "what the numbers cannot say" card.
- Planting-window and dry-spell thresholds are analyst choices, not source facts, and are
  labelled as such in the GUIDE.
