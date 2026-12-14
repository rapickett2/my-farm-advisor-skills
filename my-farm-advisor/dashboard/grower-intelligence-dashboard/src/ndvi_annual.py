"""Annual NDVI from full-coverage Sentinel scenes, cached per field-year.

Why this exists
---------------
The pipeline's ``ndvi_year_<year>_composite.tif`` is built on the grid of the
first scene it sees. For six Holland fields that is a 5x54 strip covering under
20% of the field in 2021 and 2023, so the "composite" mean for those years is
really a strip mean.

The Sentinel NDVI scenes themselves are fine: every field-year has at least two
scenes covering the field fully (median eight). This module selects those
scenes (>= 90% of the best scene's in-field pixel count), aligns them to the
first full scene's grid, and takes the per-pixel **mean** — the same statistic
the pipeline composite uses, minus the partial strips it smeared onto the grid.
Output is a small GeoTIFF per field-year under ``workshop/dashboard/ndvi_annual/``.

Usage
-----
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" ndvi_annual.py
    [--grower <slug>] [--years 2021-2025] [--force]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import Resampling, reproject

MIN_SCENE_COVERAGE = 0.90
DEFAULT_YEARS = (2021, 2025)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--grower", action="append", default=None)
    parser.add_argument("--years", default=None, help="e.g. 2021-2025")
    parser.add_argument("--months", default=None, help="Comma list or range, e.g. 6,7 or 6-7; default all scenes")
    parser.add_argument("--out-dir", default=None, help="Cache dir (default workshop/dashboard/ndvi_annual)")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--data-root", default=os.environ.get("DATA_PIPELINE_DATA_ROOT"))
    return parser.parse_args()


def parse_years(raw: str | None) -> tuple[int, int]:
    if not raw:
        return DEFAULT_YEARS
    if "-" in raw:
        start, end = raw.split("-", 1)
        return int(start), int(end)
    year = int(raw)
    return year, year


def parse_months(raw: str | None) -> set[int] | None:
    if not raw:
        return None
    months: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if "-" in part:
            start, end = part.split("-", 1)
            months.update(range(int(start), int(end) + 1))
        elif part:
            months.add(int(part))
    return months or None


def scene_paths(field_dir: Path, year: int, months: set[int] | None = None) -> list[Path]:
    paths = sorted(Path(path) for path in glob.glob(str(field_dir / "satellite" / "sentinel" / str(year) / "sentinel_*" / "sentinel_*_ndvi.tif")))
    if months:
        paths = [path for path in paths if int(path.parent.name.split("_")[1][4:6]) in months]
    return paths


def _scene_coverage(path: Path, geometry: dict) -> tuple[int, rasterio.Affine, tuple[int, int], object]:
    with rasterio.open(path) as dataset:
        inside = ~geometry_mask([geometry], out_shape=dataset.shape, transform=dataset.transform)
        array = dataset.read(1).astype("float32")
        if dataset.nodata is not None:
            array = np.where(array == dataset.nodata, np.nan, array)
        array[~np.isfinite(array)] = np.nan
        valid = int((np.isfinite(array) & inside).sum())
        return valid, dataset.transform, dataset.shape, dataset.crs


def build_annual_ndvi(
    field_dir: Path, year: int, geometry: dict, cache_dir: Path, force: bool = False,
    months: set[int] | None = None,
) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{field_dir.name}_{year}_ndvi.tif"
    if target.exists() and not force:
        return target

    paths = scene_paths(field_dir, year, months)
    if not paths:
        raise FileNotFoundError(f"{field_dir.name}: no Sentinel NDVI scenes for {year}")

    scenes = []
    for path in paths:
        valid, transform, shape, crs = _scene_coverage(path, geometry)
        if valid > 0:
            scenes.append({"path": path, "valid": valid, "transform": transform, "shape": shape, "crs": crs})
    if not scenes:
        raise ValueError(f"{field_dir.name}: no scene covers the field in {year}")

    best = max(scene["valid"] for scene in scenes)
    keep = [scene for scene in scenes if scene["valid"] >= MIN_SCENE_COVERAGE * best]
    reference = keep[0]

    stack = []
    for scene in keep:
        with rasterio.open(scene["path"]) as dataset:
            if scene["shape"] == reference["shape"] and scene["transform"] == reference["transform"] and scene["crs"] == reference["crs"]:
                array = dataset.read(1).astype("float32")
                if dataset.nodata is not None:
                    array = np.where(array == dataset.nodata, np.nan, array)
            else:
                array = np.full(reference["shape"], np.nan, dtype="float32")
                reproject(
                    source=rasterio.band(dataset, 1),
                    destination=array,
                    src_transform=dataset.transform,
                    src_crs=dataset.crs,
                    dst_transform=reference["transform"],
                    dst_crs=reference["crs"],
                    resampling=Resampling.bilinear,
                    dst_nodata=np.nan,
                )
        array[~np.isfinite(array)] = np.nan
        array[(array < -1) | (array > 1)] = np.nan
        stack.append(array)

    # Season mean, matching the composite's statistic but over full-coverage
    # scenes only. A median would report the mid-season value instead, which is
    # a different metric (scenes swing 0.2 in spring to 0.8 in August).
    mean = np.nanmean(np.stack(stack), axis=0)
    profile = {
        "driver": "GTiff",
        "height": reference["shape"][0],
        "width": reference["shape"][1],
        "count": 1,
        "dtype": "float32",
        "crs": reference["crs"],
        "transform": reference["transform"],
        "nodata": float("nan"),
        "compress": "deflate",
    }
    tmp = target.with_suffix(".tif.part")
    with rasterio.open(tmp, "w", **profile) as dst:
        dst.write(mean.astype("float32"), 1)
    tmp.replace(target)
    return target


def load_annual_ndvi(base: Path, field_dir: Path, year: int, geometry: dict, force: bool = False) -> Path:
    """Return the cached annual NDVI path, building it from scenes when absent."""
    return build_annual_ndvi(field_dir, year, geometry, base / "workshop" / "dashboard" / "ndvi_annual", force=force)


def main() -> int:
    args = parse_args()
    if not args.data_root:
        raise SystemExit("DATA_PIPELINE_DATA_ROOT is not set and --data-root was not passed")
    base = Path(args.data_root).expanduser().resolve() / "data-pipeline"
    grower_dir = {"AR": "wrightland-brothers", "MO": "steele-cooter-farms", "MS": "coahoma"}
    fields = __import__("pandas").read_csv(base / "eda" / "field-eda" / "tables" / "fields.csv")
    fields["grower_slug"] = fields["grower"].map(grower_dir)
    if args.grower:
        fields = fields[fields["grower_slug"].isin(args.grower)]
    start, end = parse_years(args.years)
    months = parse_months(args.months)
    cache = Path(args.out_dir).expanduser().resolve() if args.out_dir else base / "workshop" / "dashboard" / "ndvi_annual"

    built = skipped = failed = 0
    for _, row in fields.iterrows():
        field_dir = base / "growers" / row["grower_slug"] / "farms" / row["farm_slug"] / "fields" / row["field_slug"]
        geometry = json.loads((field_dir / "boundary" / "field_boundary.geojson").read_text())["features"][0]["geometry"]
        for year in range(start, end + 1):
            target = cache / f"{row['field_slug']}_{year}_ndvi.tif"
            if target.exists() and not args.force:
                skipped += 1
                continue
            try:
                build_annual_ndvi(field_dir, year, geometry, cache, force=args.force, months=months)
                built += 1
            except Exception as exc:
                failed += 1
                print(f"FAIL {row['field_slug']} {year}: {exc}")
    print(f"annual NDVI: {built} built, {skipped} cached, {failed} failed -> {cache}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
