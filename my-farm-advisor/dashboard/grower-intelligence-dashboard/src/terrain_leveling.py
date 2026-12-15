"""Terrain screen: leveled ground, and irrigation fit from the field DEM.

For each field boundary this reads the clipped DEM, resamples to a 10 m grid,
fits a best-fit plane (the field's uniform grade) and measures how far the
surface departs from it. A precision-leveled field is a plane (low residual);
a furrow-irrigated field needs a mild uniform grade; flat ground with residual
potholes favours a pivot; steep or high-relief ground is dryland / earthworks.

Outputs (under ``<data-root>/data-pipeline/workshop/dashboard/terrain_leveling.csv``):
  field_slug, grower_slug, terrain_relief_ft, plane_slope_pct,
  plane_resid_rmse_ft, plane_resid_p95_ft, terrain_class

Classes are a terrain screen only — soil intake, water supply, field shape and
cost also decide the system. Thresholds are rules of thumb for these delta fields.

Usage
-----
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" terrain_leveling.py
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject, transform_geom
from scipy import ndimage

GRID_M = 10.0
LEVELED_RESID_FT = 0.25       # surface within ~3 in of a plane
FURROW_MAX_RESID_FT = 0.85
PIVOT_MAX_GRADE_PCT = 0.12    # flatter than this drains poorly in furrows
FURROW_GRADE_MIN_PCT = 0.12
FURROW_GRADE_MAX_PCT = 0.5
DRYLAND_GRADE_PCT = 0.8
DRYLAND_RELIEF_FT = 10.0


def classify(relief_ft: float, plane_slope_pct: float, resid_ft: float) -> str:
    if plane_slope_pct >= DRYLAND_GRADE_PCT or relief_ft >= DRYLAND_RELIEF_FT:
        return "dryland/earthworks"
    if resid_ft <= LEVELED_RESID_FT:
        return "leveled (planar)"
    if plane_slope_pct < PIVOT_MAX_GRADE_PCT:
        return "pivot (flat, potholed)"
    if resid_ft <= FURROW_MAX_RESID_FT and plane_slope_pct <= FURROW_GRADE_MAX_PCT:
        return "furrow-suitable"
    return "pivot/engineer review"


def field_metrics(field_dir: Path, acres: float) -> dict | None:
    dem = field_dir / "terrain" / "dem" / "dem_clipped.tif"
    boundary = field_dir / "boundary" / "field_boundary.geojson"
    if not (dem.exists() and boundary.exists()):
        return None
    geom = json.loads(boundary.read_text())["features"][0]["geometry"]
    with rasterio.open(dem) as ds:
        geom = transform_geom("EPSG:4326", ds.crs, geom) if ds.crs else geom
        src = ds.read(1).astype("float64")
        src[src <= -9990] = np.nan
        height = max(1, int(round((ds.bounds.top - ds.bounds.bottom) / GRID_M)))
        width = max(1, int(round((ds.bounds.right - ds.bounds.left) / GRID_M)))
        dst_transform = from_origin(ds.bounds.left, ds.bounds.top, GRID_M, GRID_M)
        dst = np.full((height, width), np.nan)
        reproject(
            src, dst, src_transform=ds.transform, src_crs=ds.crs,
            dst_transform=dst_transform, dst_crs=ds.crs,
            resampling=Resampling.average, dst_nodata=np.nan,
        )
    inside = geometry_mask([geom], out_shape=(height, width), transform=dst_transform, invert=True, all_touched=False)
    values = np.where(inside, dst, np.nan)
    valid = np.isfinite(values)
    if valid.sum() < 50:
        return None
    rows, cols = np.where(valid)
    x = cols * GRID_M
    y = rows * GRID_M
    z = values[valid]
    design = np.c_[x, y, np.ones_like(x)]
    coef, *_ = np.linalg.lstsq(design, z, rcond=None)
    residuals = z - design @ coef
    plane_slope = float(np.hypot(coef[0], coef[1]) * 100)
    relief_ft = float((np.nanpercentile(values, 95) - np.nanpercentile(values, 5)) / 0.3048)
    resid_rmse_ft = float(np.sqrt(np.mean(residuals**2)) / 0.3048)
    resid_p95_ft = float(np.nanpercentile(np.abs(residuals), 95) / 0.3048)
    return {
        "terrain_relief_ft": round(relief_ft, 2),
        "plane_slope_pct": round(plane_slope, 2),
        "plane_resid_rmse_ft": round(resid_rmse_ft, 3),
        "plane_resid_p95_ft": round(resid_p95_ft, 3),
        "terrain_class": classify(relief_ft, plane_slope, resid_rmse_ft),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-root", default=os.environ.get("DATA_PIPELINE_DATA_ROOT"))
    parser.add_argument("--grower", action="append", default=None)
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args()
    if not args.data_root:
        raise SystemExit("DATA_PIPELINE_DATA_ROOT is not set and --data-root was not passed")
    base = Path(args.data_root).expanduser().resolve() / "data-pipeline"
    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else base / "workshop" / "dashboard"
    out_dir.mkdir(parents=True, exist_ok=True)

    fields = pd.read_csv(base / "eda" / "field-eda" / "tables" / "fields.csv")
    if args.grower:
        fields = fields[fields["grower_slug"].isin(args.grower)]
    records = []
    for _, row in fields.iterrows():
        fdir = base / "growers" / row["grower_slug"] / "farms" / row["farm_slug"] / "fields" / row["field_slug"]
        result = field_metrics(fdir, float(row.get("acres", 0) or 0))
        if result is None:
            print(f"skip {row['field_slug']}: DEM or boundary unavailable")
            continue
        records.append({"field_slug": row["field_slug"], "grower_slug": row["grower_slug"], **result})
    frame = pd.DataFrame(records)
    target = out_dir / "terrain_leveling.csv"
    frame.to_csv(target, index=False)
    print(f"terrain screen: {len(frame)} fields -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
