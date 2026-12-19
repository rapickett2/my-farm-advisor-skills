# Supplementary Dashboard Information

**Project:** Row Crop Intelligence Data Dashboard — final project
**Author:** Richard Pickett
**Branch:** `final-project` (branched from `assignment-3`)
**Skill:** `my-farm-advisor/dashboard/grower-intelligence-dashboard/`

---

## 1. Project overview

The deliverable is a reusable skill that turns the course data pipeline's outputs into one
self-contained HTML dashboard per grower. It runs at grower level — every field the grower
operates — and answers a single analytical question:

> Which fields are underperforming, and is it the soil, the water, or the season?

The dashboard is deliberately one story, not a chart dump. It ranks fields on a stress index,
adjusts vigour for rotation and season, maps the result, shows what the season did, breaks
soil into components, scores conservation priority, and then states plainly whether the
available data support a driver at all. In this dataset the honest answer is that they
largely do not — that null result is reported rather than dressed up.

Scope covered: **3 growers, 30 fields, 2,139 acres** across Lee County (AR), Pemiscot County
(MO) and Coahoma County (MS), five growing seasons (2021–2025).

## 2. Dataset description

| Layer | Source | Resolution / coverage | Used for |
| --- | --- | --- | --- |
| Field boundaries | Grower-drawn polygons imported in Assignment 1 (canonical pipeline `boundary/field_boundary.geojson`) | 30 fields, 20–227 acres | Map, acreage, zonal statistics |
| Soil | USDA SSURGO via Soil Data Access (`soil/ssurgo_summary.csv`, `ssurgo_full.csv`) | Map units + horizons per field | Soil health score, components, texture |
| Weather | NASA POWER daily (`weather/daily_weather.csv`) | ~0.5° gridded, one cell per farm | Season rainfall, GDD, hot days, dry spells |
| Vegetation | Sentinel-2 NDVI scenes, rebuilt into annual season means (`workshop/dashboard/ndvi_annual/`) | ~10 m, per field-year | Vigour, within-field CV, peer rank, zone response |
| Crop | USDA CDL majority crop (`eda/field-eda/tables/cdl_majority_crop.csv`) | Annual, 2019–2025 | Rotation context, fallow flag |
| Terrain | 3DEP 1 m (MO, MS) and Arkansas 0.5 m state lidar; derived slope/TWI/ponding | Per field | Conservation priority tie-breaker |

Notes that matter for interpretation:

- **Weather cannot separate fields inside a farm.** Every field in a grower shares one NASA
  POWER cell, so rainfall and dry-spell counts are constant within that grower. The dashboard
  says this instead of implying field-level rain differences.
- **NDVI is a season mean rebuilt from full-coverage scenes.** The pipeline's yearly composite
  is built on the grid of its first scene: for six Holland fields that is a 5 × 54 strip covering
  4–17 % of the field in 2021 and 2023, and partial swaths are resampled onto the full grid. This
  project rebuilds annual NDVI as the mean of Sentinel scenes that cover the field fully (at
  least two per field-year exist; median eight). That moved within-grower mean NDVI from about
  0.35–0.38 to 0.31–0.34 and removed three of the four "persistent underperformer" labels the
  broken composites had produced. Fallow years are excluded from vigour baselines.
- **Terrain is close to flat.** Median slope is 1.58 % (range 0.67–2.51 %), so slope and TWI
  carry little discriminating power on these delta fields.
- **Missouri DEM seam.** Six Holland fields originally clipped a single 3DEP quarter-quad and
  carried up to 69 % nodata. Fixed during this project by mosaicking adjacent quads of the
  same lidar project; all 30 fields now have 100 % in-field elevation coverage.

## 3. What the dashboard contains

One page per grower plus `index.html`. Each page has seven sections:

1. **Stress ranking** — horizontal bars of the crop stress index, coloured by soil health.
2. **Vigour versus soil** — crop-year-adjusted NDVI against the soil health score, sized by
   acres, coloured by stress; paired with the attribution verdict and its coefficients.
3. **Map** — true field boundaries filled by a selectable metric (soil health, stress,
   adjusted vigour, years in the grower's bottom third). No basemap, so it works offline.
4. **Season** — monthly growing-season rainfall by year, season totals and GDD.
5. **Soil components** — heatmap of the seven sub-scores behind each soil health total.
6. **Conservation priority** — soil-health deficit, erosion rating and ponding-prone share.
7. **Zone response** (summary on the grower page; the map, scatter and four tables are on
   `<grower>_zones.html`, linked from the section) — soil × terrain zones classified on wet-year vs dry-year behaviour, with a
   scheme toggle (elevation vs TWI), a zone map over Esri satellite imagery with labelled field outlines and a
   basemap selector (satellite + roads, street map, or offline outlines only), a terrain-position scatter, a scheme comparison and the
   pivot-field case study.
8. **Actions** — fields above the stress threshold, the most stressed and highest-vigour
   fields, and an explicit statement of what the numbers cannot support.

### Metric definitions

| Metric | Definition |
| --- | --- |
| Soil health score (0–100) | Weighted components: organic matter 0.22, available water 0.20, pH 0.16, CEC 0.12, drainage 0.12, texture 0.10, erosion 0.08. Weights renormalise when a component is missing. |
| Crop stress index (0–100) | `0.40 × within-field NDVI CV + 0.40 × (1 − peer percentile) + 0.20 × dry-spell days`, each scaled inside the grower. Peer percentile compares against the same grower, crop and year. |
| Crop-year-adjusted vigour | Mean NDVI across field-years plus the mean residual against same-crop, same-year peers. |
| Conservation priority (0–100) | `0.50 × soil-health deficit + 0.30 × erosion rating + 0.20 × ponding-prone share`. |
| Dry-spell days | Days inside runs of ≥14 consecutive days below 2.5 mm, Apr 1 – Oct 31. |

Every weight and threshold lives in `src/metrics.py`, and is repeated in `GUIDE.md`.

## 4. Analytical interpretation

### 4.1 What the dashboard shows

| Grower | Fields | Acres | Mean soil health | Mean stress | Mean season NDVI |
| --- | --- | --- | --- | --- | --- |
| Wrightland Brothers (AR) | 10 | 911.0 | 39.8 | 35.4 | 0.34 |
| Steele-Cooter Farms (MO) | 10 | 519.7 | 48.9 | 41.4 | 0.34 |
| Coahoma (MS) | 10 | 708.6 | 43.6 | 36.0 | 0.31 |

**Soils are the binding constraint on paper, not water.** Organic matter averages 1.21 %
(0.88–1.75 %), plant-available water 1.31 in (0.45–3.07 in) and pH 6.19 (5.39–7.00). Those
low organic-matter and water-capacity values are what pull every soil score into the 30s–50s;
pH and texture are comparatively healthy. Drainage is the most variable component: 10 fields
are very poorly drained, 3 excessively drained.

**One field underperforms persistently** on the rebuilt NDVI: `coahoma-ch-04` sits in its
grower's bottom third in three of five seasons. The earlier "four persistent underperformers"
came from the truncated 2021/2023 composites and does not survive the fix. Persistence remains
the right way to pick fields — a single bad year is noise, three of five is a pattern — but at
this resolution only that one field clears the bar.

**The most stressed field in each grower** is the practical starting point: `wrightland-lc-09`
(stress 62.3, cotton), `holland-ho-04` (67.1, cotton), `coahoma-ch-02` (51.1, cotton).

### 4.2 What the data will not support

After adjusting for crop and year, **no measured driver explains between-field vigour**:

| Comparison (pooled, grower-centred, n = 30) | Spearman rho | p |
| --- | --- | --- |
| Vigour vs soil health | −0.06 | 0.75 |
| Vigour vs within-field CV | 0.03 | 0.87 |
| Vigour vs slope | −0.08 | 0.68 |
| Vigour vs ponding-prone share | 0.01 | 0.95 |

Per grower the story is weaker still: Coahoma (+0.27) and Wrightland (+0.26) return "no clear
driver", and Steele-Cooter returns an *inverse* relationship (rho −0.50) — its highest-vigour
field, `holland-ho-01`, has a middling soil score. That inversion is the most useful warning in
the project: the soil score is not a yield predictor, and treating it as one would misallocate
attention.

The dashboard states this rather than forcing a narrative. It also explains the mechanical
reason rainfall cannot help: within a grower, the NASA POWER cell is constant, so
`precip_mean_in` has zero variance across fields.

### 4.3 What decisions the dashboard supports

- **Walk the persistent underperformer first.** `coahoma-ch-04` is in the bottom third in three
  of five seasons and sits on very poorly drained soil — check drainage, compaction and stand
  uniformity before changing inputs.
- **Do not write field-level variable-rate prescriptions from this data.** Between-field NDVI
  differences are small (within-grower SD 0.012–0.017) and unexplained; the defensible
  precision-ag play is within-field zones, which the earlier assignment's NDVI zone work
  already supports.
- **Treat drainage as the soil lever.** It is the most variable soil component, and the one
  persistent underperformer sits on very poorly drained ground.
- **Use conservation priority as a triage list, not a score.** It ranks `wrightland-lc-03`,
  `coahoma-ch-05` and `holland-ho-01` highest, driven mostly by soil deficit and a moderate
  erosion rating; on flat ground the terrain term is a tie-breaker only.

### 4.4 Variables that mattered most

Rotation and season dominate field-to-field NDVI more than any soil property: double-crop
soybean averages 0.39 season NDVI against 0.32 for cotton, while corn (0.32) sits with soybean
(0.33). Any comparison that ignores crop is measuring rotation, which is exactly why the
peer-rank adjustment exists.

### 4.5 Zone response: do low areas hurt in wet years?

Hypothesis tested: within a field, low/wet positions should lose plant health in wet years
(waterlogging) and high/light positions in dry years. Zones are the intersection of a
within-field terrain tercile and a soil class (drainage × clay band), built twice — once on
relative elevation, once on TWI — and sampled against the rebuilt annual NDVI. Each zone-year
becomes an anomaly against its own field mean, which removes crop and season, then the wettest
two years are compared with the driest two per grower.

| Scheme | Zones | Classified | Mean \|Δ\| | rho (terrain vs Δ) | p |
| --- | --- | --- | --- | --- | --- |
| Elevation zones | 171 | 25 % | 0.011 | −0.04 | 0.61 |
| TWI zones | 190 | 30 % | 0.012 | −0.10 | 0.17 |

**The hypothesis is not supported in the all-season mean.** Both schemes give rank correlations
near zero, and the class counts do not cluster by terrain band. On the four pivot fields the
elevation scheme gives raw rho = −0.20 (p = 0.27) and TWI −0.08 (p = 0.64); crop-controlled per
field, only `holland-ho-06` is consistent across schemes (+0.63 elevation, −0.60 TWI, both
p = 0.02) while `wrightland-lc-07` −0.27, `wrightland-lc-08` +0.20 and `coahoma-ch-03` −0.14
agree only weakly. That is a reason to inspect ho-06, not a finding.

Why the answer is null rather than wrong: five seasons give only two wet and two dry contrasts;
relief is 3–24 ft; the NDVI composite is a 10 m season mean; and the classification requires
complete separation between wet and dry years, so most zones stay unclassified. The data can
rule out a strong terrain effect (|rho| above roughly 0.15) but not a subtle one.

**Crop is a confounder, and controlling for it does not change the verdict.** Wetness and rotation line
up: in the dry years (2022–2023) corn and peanuts were common and cotton was scarce, while cotton
dominated the wet years (2024–2025). Comparing only years that grew the same crop (anomalies centred
within each field × crop pair) gives elevation rho −0.04 (p = 0.62) and TWI −0.11 (p = 0.15) — still near
zero. Per grower the signs disagree: Coahoma +0.27 raw / +0.13 controlled, Steele +0.03 / +0.22 elevation
(+0.22 raw / −0.32 controlled TWI, p = 0.01), Wrightland −0.30 (p = 0.015) / −0.38 (p = 0.006) —
the last is significant in the direction *opposite* the hypothesis. There is also a real crop effect on
moisture: same-field same-crop wet-minus-dry NDVI is +0.080 for soybeans (12 fields, 83 % positive),
+0.006 for corn (5 fields, 60 %) and −0.002 for cotton (11 fields, 45 %) — cotton does not gain from wet
years, soybean does.

**Irrigation and elevation vintage matter and are now reported.** Irrigation is `pivot` (lc-07,
lc-08, ho-06, ch-03), `precision_leveled` (lc-05, confirmed by the grower) and `non_pivot` (25
fields); the split lives in `zone_stats.json → by_irrigation`. Non-pivot zones show no
crop-controlled signal (elevation −0.11, TWI −0.04). Across the four pivot fields the aggregate is weak
and mixed (crop-controlled elevation +0.19, p = 0.30; TWI −0.28, p = 0.08) and rests on `holland-ho-06`
(+0.63 / −0.60), with the other three agreeing only weakly. The precision-leveled field, lc-05, is the
lowest-stress field in the programme (6.2, 0 % bottom-third seasons) — plausibly better water uniformity
after grading, but n = 1. Under a pivot the moisture pattern is radial and managed, so this was expected
to behave differently from graded furrow ground — it does, but only in one field. Elevation vintage also differs by state: AR 2026
lidar (after the NDVI years), MO 2014 3DEP, MS 2018; AR 2011→2026 lidar change is 0.1–14.6 % of
area (`wrightland-lc-03` 14.6 %, `lc-09` 10.9 %). Excluding those graded fields keeps the
Wrightland negative (rho −0.48, p = 0.002).

**Peak-window check (Jun–Jul scenes only) — a constraint, and a signal.** The all-months mean mixes
March bare soil, peak canopy and November senescence, and until now it also varied in which months each
field had: a capped STAC query (`limit=72`, newest-first) had dropped March–July for the fields that
intersect four MGRS tiles (`holland-ho-01`–`ho-06`, 2022–2023) and June–July for the three-tile ones
(`ho-07`–`ho-10`). The ingest now asks for 1000 items; all 150 field-years cover March–November after the
re-ingest. On the repaired data the Jun–Jul window roughly doubles the effect size — mean |Δ| 0.019
(elevation) and 0.024 (TWI), classified 42 % / 49 % — and the crop-controlled correlation becomes
significant in both schemes: elevation +0.17 (p = 0.036), TWI −0.19 (p = 0.017). The two signs describe
the same thing (higher elevation = drier, higher TWI = wetter): wetter positions lose ground in wet
years. It is a small effect in a peak-canopy measure, significant after crop control, absent from the
all-season mean — treat it as a reason to check drainage on wet zones during wet seasons, not as a
field-wide rule. Jun–Jul crop response differs too: corn +0.053 (5 fields, 100 % positive), soybean
+0.037 (12, 67 %), cotton −0.023 (11, 36 %). The all-season baseline stays primary because it is the
metric the dashboard scores and because crop response is consistent in sign between the two windows.

**Terrain screen: leveled ground and irrigation fit from the DEM.** Beyond the recorded irrigation
metadata, `terrain_leveling.py` fits a plane to each field's 10 m DEM and measures grade (%) and
planarity residual (RMSE about that plane). The grower-confirmed precision-leveled field,
`wrightland-lc-05`, is the most planar field of all 30 (residual 0.088 ft, grade 0.12 %, relief
2.3 ft) — the DEM reproduces the levelling label — and all four recorded pivots fall in a pivot
class. The screen assigns 8 fields to leveled (planar, RMSE ≤ 0.25 ft; LC 05 plus HO 02, HO 04,
HO 07, HO 08, CH 04, CH 06, CH 10), 7 to furrow-suitable (grade 0.12–0.5 %, residual ≤ 0.85 ft),
9 to pivot (flat but potholed, grade < 0.12 %), 4 to pivot/engineer review, and 2 to
dryland/earthworks (LC 04 17.8 ft relief; LC 09 1.1 % grade). Across fields, planarity and relief
track within-field NDVI CV (rho +0.49 and +0.45, p = 0.01) but not mean vigour or stress
(rho +0.06 / +0.14) — smoother ground gives more uniform canopies, not higher average vigour. It
is a terrain screen only: soil intake, water supply, field shape and cost decide the system, and
DEM source differs by state (AR 0.5 m 2026 lidar; MO/MS 1 m 2013/2018 3DEP), so read rankings
within a state.

## 5. Reproduce

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
V="$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python"
"$V" -m pip install plotly                     # once per runtime

cd my-farm-advisor/dashboard/grower-intelligence-dashboard
"$V" src/build_dashboard_data.py               # all growers; --grower for one
"$V" src/render_dashboard.py                   # HTML + index
"$V" src/smoke_dashboard.py                    # end-to-end check (~6 s)
```

Outputs land in `$DATA_PIPELINE_DATA_ROOT/data-pipeline/workshop/dashboard/` and are not
committed. Open `index.html` directly, or serve the directory with
`python -m http.server --directory <that dir>`.

## 6. AI usage documentation

AI tooling (Hermes Agent with a coding model, and OpenCode for earlier assignments) was used
throughout, with every output verified against the runtime data before it was kept.

**Where it helped**

- **Planning.** Drafted the phase plan, the section structure and the metric definitions, and
  argued for a single narrative instead of a chart catalogue.
- **Geospatial debugging.** Diagnosed why six Missouri fields had partial elevation coverage:
  the clip accepted a single 3DEP quarter-quad (`nodata_ratio 0.728` against a permissive
  `0.75` threshold) instead of mosaicking adjacent quads. The fix and its verification are
  described below.
- **Code generation.** Wrote the stage-1 metric builder, the Plotly renderer, the smoke test
  and this documentation to a specification set by the author.
- **Visual QA.** Screenshotted each rendered page and reviewed it for blank panels, clipped
  labels, colourbar/colour mismatches and wasted space; three layout defects were found this
  way and fixed (blank charts from script ordering, a letterboxed map, a missing colourbar
  after switching metric).
- **Statistical honesty.** Pushed back on an early "soil-limited" label that contradicted its
  own negative correlation, and replaced raw peer residuals with percentile ranks once the
  residual magnitudes proved to be sensor noise.
- **Data-quality forensics.** While building zones, an implausible 4–17 % coverage on six
  Holland fields led to the truncated 2021/2023 NDVI composites; the fix rebuilt annual NDVI
  from full-coverage Sentinel scenes and corrected the field-level results downstream.
- **Zoning and hypothesis testing.** Drafted the two zone schemes (elevation × soil class and
  TWI × soil class), the strict complete-separation classifier, and the scheme comparison; the
  author checked each zone count, coverage figure and correlation against the samples.

**Where the author overruled or corrected it**

- An early version labelled Steele-Cooter "soil-limited" while reporting rho = −0.56; the
  attribution logic now respects the expected sign and reports an inverse relationship.
- An early stress index min-max scaled raw peer residuals (median |residual| 0.011), which
  would have ranked noise; replaced with a percentile rank.
- Vigour initially mixed rotations (corn vs double-crop soybean); now crop-year adjusted.
- Claimed spreads ("NDVI differs by 0.03–0.05") were replaced with measured values after
  checking the actual distribution.

**Verification performed by the author**

- Every figure was traced back to a source column and spot-checked (e.g. `wrightland-lc-03`
  NDVI 2021 = 0.463, 2025 fallow = 0.168; soil OM 0.975 %, pH 5.49).
- The DEM fix was verified independently: 30/30 fields at 100 % in-field coverage,
  `holland-ho-07…10` checksums unchanged, and a repeat run made nine skips and one rebuild.
- `src/smoke_dashboard.py` asserts row counts, year coverage, score ranges, geojson joins,
  chart count, inlined plotly.js and absence of visible `nan`/`None`.

**Not AI-verified, and flagged as such:** the planting-window assumptions and dry-spell
thresholds are analyst choices, not source facts; the terrain model's ponding proxy is
advisory and is described that way on the page.

## 7. Limitations

- Scores are comparative within a grower, not agronomic absolutes.
- Attribution is correlation at n = 10 per grower (pooled n = 30), not causation.
- NDVI is a coarse seasonal composite; it cannot resolve within-field management effects.
- Rainfall and temperature are gridded estimates, not on-farm measurements.
- Terrain derivatives are advisory proxies, not engineered drainage design.
- The dashboard reports its own uncertainty on the page rather than in a footnote only.
