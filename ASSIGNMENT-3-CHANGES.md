# Assignment 3 — change log

Branch `assignment-3` on the public fork `rapickett2/my-farm-advisor-skills`, branched from
`assignment-2` (`97e94f6`). `assignment-2` and `assignment-1-v2` are unchanged. Planned in OpenCode
**Plan mode**, built in **Build mode**.

## What was added

One new skill, `my-farm-advisor/eda/field-season-story/`, routed from `eda/INDEX.md`. It builds one
aligned mini-dashboard per field-year from data-pipeline outputs. Nothing outside that folder changed
except the one-line `eda/INDEX.md` entry and the short assignment section in the root `README.md`.

| File | Purpose |
|---|---|
| `src/field_season_data.py` | Loads weather, Sentinel scenes and the CDL crop table for one `<grower>:<farm>:<field>` |
| `src/field_season_metrics.py` | Daily and cumulative rain, GDD, season summary; every threshold in one place |
| `src/field_season_events.py` | Heavy rain, dry spell, heat wave, frost, NDVI peak/drop/green-up, scene gaps; caption generator |
| `src/field_season_dashboard.py` | Four-panel figure on a shared date axis with annotations and caption box |
| `src/run_field_season.py` | CLI: one PNG, one events JSON and one aligned daily CSV per year |
| `src/smoke_field_season.py` | Builds one field-year in a temp folder and checks the artifacts |
| `dashboards/` | Committed 2021–2023 dashboards and events JSON for `wrightland-lc-03` |

## Decisions

- **Field: `wrightland-lc-03`** (Lee Co., AR, my own approved boundary). Cleanest coverage of the 30
  fields: 7 Sentinel scenes in season each year; some other fields had 3.
- **Years: 2021–2025.** The brief says to generate an image for all years of the field, and weather and
  Sentinel cover 2021–2025. The pipeline's CDL step builds 2019–2023 by default
  (`DEFAULT_CDL_LATEST_YEAR = 2023` in `ingest/download_cdl.py`, with a comment about a 2026 data
  rule), yet the shared state rasters for 2024–2025 were already on disk and `lib/paths.py` prefers a
  `2021_2025` table. 2021–2023 were built first; 2024–2025 were added by rerunning that same step for
  the Wrightland farm with only the year window changed. `--cdl-years` is ignored in farm mode, so the
  target-year list was overridden in memory; no repository file was edited. Backed up first: all 13
  existing tables are byte-identical afterwards, three files were added, and the rotation table (which
  the rerun rewrote for the new window) was restored to its original.
- **Same pipeline, different location.** The skill reads only standard pipeline outputs and never the
  boundary file, so it does not depend on how a boundary was drawn. Checked by running the unchanged
  command on `holland-ho-05` (MO) and `coahoma-ch-03` (MS) as well; those test images are not committed.
- **Sentinel only for NDVI.** Landsat is not mixed in.
- **Crop from the CDL table**, not from the NDVI crop join. An earlier draft sampled the CDL raster as
  a cross-check; it agreed with the table (Corn 96.35%) and was removed because the pipeline has no
  such step.

## Problems found while building, and fixes

- Every NDVI point was flagged as a partial scene, because valid pixels were divided by the raster
  array size (it includes pixels outside the field). Now compared with the fullest scene of the year.
- The scene-gap threshold of 21 days flagged every normal monthly interval; raised to 35 days.
- A caption claimed a heat wave overlapped a dry spell when it did not; captions now test the overlap.
- The dry-spell shading was blue and read as rain; each event type has its own colour and a legend.
- Legends covered data (low early-season NDVI in 2022, the heaviest-rain label); they now sit in
  reserved headroom.
- Shaded events were ranked across types, so the heaviest rain day named in a caption was not shaded;
  now the strongest event of each type is shaded, matching the captions.
- The partial 2023-05-03 scene (71% valid) supplied the start of the green-up caption; partial scenes
  are now plotted hollow but excluded from event detection.
- Captions say when a season has fewer than 5 usable scenes (Holland 2022 had 3; Wrightland 2024 has 4
  after partial scenes are excluded) and note excluded partial scenes. A caption with a green-up but no
  drop is still generated, and fallow years say "NDVI peaked" instead of "canopy peaked".
- The skill picked the last CDL table alphabetically; now it picks the table whose years end latest.
- Committed events JSON held absolute local paths; they are now relative.

## Review pass (code and instructions)

After the build I reviewed the skill and fixed what the review found:

- **Thresholds were hard-coded in the dashboard** (25.4 mm, 35 °C, 0 °C, GDD base and cap), although the
  docs say they live in one place. The plot lines, legend, callouts and captions now read the constants in
  `field_season_metrics.py`. Verified: with the defaults all five PNGs are byte-identical to before; with
  the heat threshold set to 32 °C and heavy rain to 20 mm, the lines, labels, counts and captions all moved.
- The JSON key `hot_days_35c` became `hot_days`, and each events JSON now records its `thresholds`.
- Removed three unused functions (`event_summary`, `rolling_window`, `nan_safe`) and a duplicate helper.
- Docs: added Prerequisites, "run from the repository root", how to list available fields, and a note
  that the smoke test needs runtime data; fixed the dependency list (geopandas is no longer used), a
  placeholder in the CDL command, and a wrong "365 weather days every year" (2024 has 366).

## Results

| Year | CDL crop | Purity | Sentinel scenes (partial) | Rain | GDD | Days ≥ 35 °C |
|---|---|---|---|---|---|---|
| 2021 | Corn | 96.35% | 7 (0) | 741 mm | 2646 °C-day | 12 |
| 2022 | Soybeans | 96.50% | 7 (0) | 670 mm | 2698 °C-day | 33 |
| 2023 | Soybeans | 96.79% | 7 (1) | 606 mm | 2739 °C-day | 33 |
| 2024 | Soybeans | 98.98% | 7 (3) | 720 mm | 2807 °C-day | 35 |
| 2025 | Fallow/Idle Cropland | 98.10% | 7 (1) | 993 mm | 2827 °C-day | 33 |

2025 is a fallow year, so its NDVI stays at or below 0.17. Purity is the share of the field's pixel
centres in the majority class, as computed by the pipeline's CDL step.

## Validation

- `src/smoke_field_season.py` passes.
- `./scripts/validate.sh` passes from the repository root.
- Each dashboard PNG is under 1 MB; no tables, rasters or runtime data are committed.

## Not done

- No SPI or Palmer drought context (optional stretch; needs more years of weather).
- Corn and soybean strategy guides were not used (optional reference for caption wording).
