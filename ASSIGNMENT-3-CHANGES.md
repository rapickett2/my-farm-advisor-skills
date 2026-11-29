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
- **Years: 2021–2023.** The pipeline's CDL table covers 2019–2023, and the brief makes CDL tables the
  required crop source. 2024–2025 would need a crop the pipeline did not produce, so they are not
  built, and the skill stops with a clear message if asked.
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
- Captions say when a season has fewer than 5 scenes (seen on Holland 2022: 3 scenes).
- Committed events JSON held absolute local paths; they are now relative.

## Results

| Year | CDL crop | Purity | Sentinel scenes | Rain | GDD | Days ≥ 35 °C |
|---|---|---|---|---|---|---|
| 2021 | Corn | 96.35% | 7 | 741 mm | 2646 °C-day | 12 |
| 2022 | Soybeans | 96.50% | 7 | 670 mm | 2698 °C-day | 33 |
| 2023 | Soybeans | 96.79% | 7 | 606 mm | 2739 °C-day | 33 |

## Validation

- `src/smoke_field_season.py` passes.
- `./scripts/validate.sh` passes from the repository root.
- Each dashboard PNG is under 1 MB; no tables, rasters or runtime data are committed.

## Not done

- No SPI or Palmer drought context (optional stretch; needs more years of weather).
- Corn and soybean strategy guides were not used (optional reference for caption wording).
