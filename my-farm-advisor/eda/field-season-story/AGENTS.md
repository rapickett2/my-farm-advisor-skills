# Local Instructions

## Purpose

This folder owns the field-season storyline workflow: `src/` (data loading, metrics, event rules,
dashboard renderer, CLI, smoke test), `GUIDE.md`, `README.md`, and the committed `dashboards/`.

## Safe edit scope

Edits should stay in this folder and its children unless the user explicitly asks for a broader skill
change. Do not change parent `SKILL.md`, sibling EDA workflows, data-pipeline scripts, or root policy
from a field-season-story task unless explicitly requested.

## Read nearby docs first

Read `GUIDE.md` first, then `README.md`. For runtime paths and pipeline commands, read
`../../data-pipeline/AGENTS.md`.

## Rules

- Read only data-pipeline runtime outputs under `${DATA_PIPELINE_DATA_ROOT}/data-pipeline`; never read
  grower source exports directly.
- Sentinel-2 is the only NDVI source. Do not merge Landsat into the NDVI panel.
- Crop comes from CDL (the pipeline's crop join, checked against the CDL raster). Never assume a crop.
- Every caption and annotation must be generated from the computed tables or the events list. Do not
  hard-code findings, dates, or numbers, and do not claim a cause the data cannot show.
- Keep all thresholds in `field_season_metrics.py` / `field_season_data.py` and document any change
  in `GUIDE.md`.
- Static output only: PNG, JSON, CSV. No interactive maps or web apps.
- Keep committed dashboards small: each PNG under 1 MB (the smoke test enforces it). Never commit
  tables, rasters, or other runtime data.

## Local validation

Run `src/smoke_field_season.py` with the runtime venv Python, then `./scripts/validate.sh` from the
repository root.

## Local-delta-only reminder

This nested AGENTS.md only records instructions that differ from the parent or root files. Do not
duplicate root-wide asset, vendor, or validation policy here except this pointer to
`../../../AGENTS.md`.
