"""Build soil x wetness zones for every field.

Two schemes are produced for comparison:

* ``elevation`` - within-field relative-elevation terciles x SSURGO map unit
* ``twi``      - within-field topographic-wetness-index terciles x SSURGO map unit

Zones are rasterised on the 10 m NDVI composite grid so that every zone can be
sampled directly against plant-health imagery later. Output is one GeoJSON per
scheme under ``<data-root>/data-pipeline/workshop/dashboard/zones/``.

Usage
-----
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" build_zones.py
    [--grower <slug>] [--scheme elevation|twi] [--min-acres 2]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask, rasterize, shapes
from rasterio.warp import Resampling, reproject
from scipy.ndimage import median_filter

import ndvi_annual
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

SCHEMES = {
    "elevation": "relative_elevation",
    "twi": "topographic_wetness_index",
}
BANDS = 3
MIN_ACRES = 2.0
# A zone smaller than this has too few 10 m pixels for a stable annual mean.
MIN_PIXELS = 30

GROWER_DIR = {
    "AR": "wrightland-brothers",
    "MO": "steele-cooter-farms",
    "MS": "coahoma",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--grower", action="append", default=None, help="Grower slug (repeatable)")
    parser.add_argument("--scheme", action="append", choices=sorted(SCHEMES), help="Scheme(s) to build")
    parser.add_argument("--min-acres", type=float, default=MIN_ACRES)
    parser.add_argument("--out-dir", default=None, help="Default: <data-root>/data-pipeline/workshop/dashboard/zones")
    parser.add_argument("--data-root", default=os.environ.get("DATA_PIPELINE_DATA_ROOT"))
    return parser.parse_args()


def soil_properties(path: Path) -> dict[str, dict]:
    """Component- and thickness-weighted soil attributes keyed by mukey."""
    csv_path = path / "soil" / "ssurgo_full.csv"
    if not csv_path.exists():
        return {}
    frame = pd.read_csv(csv_path, dtype={"mukey": str})
    result: dict[str, dict] = {}
    for mukey, group in frame.groupby("mukey"):
        # One component = one row per horizon; weight horizons by thickness first.
        comp_rows = []
        for _comp, horizons in group.groupby(group["compname"].fillna("unknown")):
            thickness = (horizons["hzdepb_r"] - horizons["hzdept_r"]).clip(lower=0)
            if thickness.sum() <= 0:
                continue
            weights = thickness / thickness.sum()

            def wmean(column: str) -> float | None:
                values = pd.to_numeric(horizons[column], errors="coerce")
                valid = values.notna() & weights.notna()
                if not valid.any() or weights[valid].sum() <= 0:
                    return None
                return float((values[valid] * weights[valid]).sum() / weights[valid].sum())

            comp_rows.append(
                {
                    "comppct": float(pd.to_numeric(horizons["comppct_r"], errors="coerce").iloc[0] or 0),
                    "drainage": str(horizons["drainagecl"].iloc[0]),
                    "properties": {
                        column: wmean(column)
                        for column in ("claytotal_r", "sandtotal_r", "om_r", "awc_r", "ph1to1h2o_r")
                    },
                }
            )
        if not comp_rows:
            continue
        total_pct = sum(row["comppct"] for row in comp_rows) or 1.0
        summary: dict = {}
        for column in ("claytotal_r", "sandtotal_r", "om_r", "awc_r", "ph1to1h2o_r"):
            parts = [(row["properties"][column], row["comppct"]) for row in comp_rows if row["properties"][column] is not None]
            if parts:
                summary[column] = sum(value * pct for value, pct in parts) / total_pct
        dominant = max(comp_rows, key=lambda row: row["comppct"])
        result[str(mukey)] = {
            "drainage_class": dominant["drainage"],
            "clay_pct": summary.get("claytotal_r"),
            "sand_pct": summary.get("sandtotal_r"),
            "om_pct": summary.get("om_r"),
            "awc_cm_cm": summary.get("awc_r"),
            "ph": summary.get("ph1to1h2o_r"),
        }
    return result


def cell_area_m2(transform, lat_deg: float) -> float:
    """Approximate ground area of one pixel on a geographic grid."""
    height = abs(transform.e) * 110_574.0
    width = abs(transform.a) * 111_320.0 * math.cos(math.radians(lat_deg))
    return height * width


def clay_band(value: float | None) -> str:
    """Coarse texture grouping so zones do not fragment on map-unit slivers."""
    if value is None:
        return "unknown"
    if value < 20:
        return "low-clay"
    if value <= 35:
        return "mid-clay"
    return "high-clay"


def soil_class_label(attrs: dict) -> str:
    drainage = str(attrs.get("drainage_class") or "unknown").replace(" drained", "").strip()
    return f"{drainage} {clay_band(attrs.get('clay_pct'))}"


def build_field_zones(base: Path, row: pd.Series, scheme: str, min_acres: float) -> list[dict]:
    field = base / "growers" / row["grower_slug"] / "farms" / row["farm_slug"] / "fields" / row["field_slug"]
    terrain = field / "derived" / "terrain" / f"{SCHEMES[scheme]}.tif"
    soil_geojson = field / "soil" / "ssurgo_soil_types.geojson"
    boundary_path = field / "boundary" / "field_boundary.geojson"
    for path in (terrain, soil_geojson, boundary_path):
        if not path.exists():
            raise FileNotFoundError(f"missing {path}")

    boundary = json.loads(boundary_path.read_text())
    geometry = boundary["features"][0]["geometry"]

    # Same 10 m grid as the annual NDVI the zones will be sampled against.
    composite = ndvi_annual.load_annual_ndvi(base, field, 2024, geometry)
    with rasterio.open(composite) as ndvi:
        grid_crs, grid_transform, grid_shape = ndvi.crs, ndvi.transform, ndvi.shape

    # Terrain onto the NDVI grid; nan where the source has no data.
    source = np.full(grid_shape, np.nan, dtype="float32")
    with rasterio.open(terrain) as src:
        reproject(
            source=rasterio.band(src, 1),
            destination=source,
            src_transform=src.transform,
            src_crs=src.crs,
            dst_transform=grid_transform,
            dst_crs=grid_crs,
            resampling=Resampling.bilinear,
            dst_nodata=np.nan,
        )

    inside = ~geometry_mask([geometry], out_shape=grid_shape, transform=grid_transform, all_touched=False)
    valid = inside & np.isfinite(source)
    if valid.sum() < MIN_PIXELS:
        raise ValueError(f"{row['field_slug']}: only {int(valid.sum())} valid terrain pixels")
    if scheme == "twi":
        # TWI is flow-accumulation derived and speckles at 10 m; a 3x3 median
        # keeps real wet corridors while removing single-pixel noise that would
        # otherwise shatter one logical zone into dozens of fragments.
        filled = np.where(valid, source, np.nanmedian(source[valid]))
        smoothed = median_filter(filled, size=3)
        smoothed[~valid] = np.nan
        source = smoothed

    # Within-field terciles of the terrain variable.
    edges = np.percentile(source[valid], [100 / BANDS * i for i in range(1, BANDS)])
    bands = np.zeros(grid_shape, dtype="uint8")
    bands[valid] = np.digitize(source[valid], edges, right=False) + 1

    # Soil map units -> soil classes (drainage x clay band), then rasterised.
    props_by_mukey = soil_properties(field)
    soil = json.loads(soil_geojson.read_text())
    lat_centre = float(grid_transform.f + grid_transform.e * grid_shape[0] / 2)
    degree_area = cell_area_m2(grid_transform, lat_centre)

    class_stats: dict[str, dict] = {}
    shapes_for_raster = []
    for feature in soil["features"]:
        mukey = str(feature["properties"].get("mukey"))
        attrs = props_by_mukey.get(mukey, {})
        label = soil_class_label(attrs)
        area_acres = shape(feature["geometry"]).area * degree_area / 4046.8564224
        stats = class_stats.setdefault(label, {"acres": 0.0, "drainage": attrs.get("drainage_class"), "parts": []})
        stats["acres"] += area_acres
        stats["parts"].append((attrs, area_acres))
        shapes_for_raster.append((feature["geometry"], label))

    # Order classes by area so class 1 is the field's dominant soil.
    classes = [label for label, _ in sorted(class_stats.items(), key=lambda kv: -kv[1]["acres"])]
    class_index = {label: position + 1 for position, label in enumerate(classes)}
    soil_index = rasterize(
        [(geom, class_index[label]) for geom, label in shapes_for_raster],
        out_shape=grid_shape,
        transform=grid_transform,
        fill=0,
        dtype="uint8",
        all_touched=False,
    )
    soil_index = np.where(valid, soil_index, 0)

    zone_code = bands.astype("int32") * 100 + soil_index.astype("int32")
    zone_code[~valid] = 0
    zone_code[soil_index == 0] = 0

    pixel_acres = degree_area / 4046.8564224
    if os.environ.get("ZONE_DEBUG"):
        print(
            f"[debug] {row['field_slug']} {scheme}: valid={int(valid.sum())} "
            f"bands={np.unique(bands[valid]).tolist()} "
            f"soil={np.unique(soil_index[valid]).tolist()} "
            f"codes={len([c for c in np.unique(zone_code) if c])} "
            f"pixel_acres={pixel_acres:.4f}"
        )
    features: list[dict] = []
    codes = [int(code) for code in np.unique(zone_code) if code != 0]
    for code in codes:
        mask = zone_code == code
        pixel_count = int(mask.sum())
        acres = pixel_count * pixel_acres
        if acres < min_acres or pixel_count < MIN_PIXELS:
            continue
        band = code // 100
        class_position = code % 100 - 1
        label = classes[class_position] if 0 <= class_position < len(classes) else "unknown"
        polygons = [
            shape(polygon)
            for polygon, value in shapes(mask.astype("uint8"), transform=grid_transform)
            if int(value) == 1
        ]
        if not polygons:
            continue
        # Drop sub-quarter-acre fragments (median-filter speckle) and simplify
        # slightly: a zone that arrives as dozens of islands costs a trace each
        # and makes the interactive map slow for no analytical gain.
        min_part_acres = 0.25
        parts = [p for p in polygons if p.area * degree_area / 4046.8564224 >= min_part_acres]
        if not parts:
            parts = [max(polygons, key=lambda p: p.area)]
        polygons = [p.simplify(0.00004, preserve_topology=True) for p in parts]

        stats = class_stats.get(label, {"parts": [], "drainage": None})
        weight_total = sum(area for _attrs, area in stats["parts"]) or 1.0

        def class_mean(column: str) -> float | None:
            parts = [(attrs.get(column), area) for attrs, area in stats["parts"] if attrs.get(column) is not None]
            if not parts:
                return None
            weight = sum(area for _value, area in parts)
            return sum(value * area for value, area in parts) / weight

        terrain_values = source[mask]
        features.append(
            {
                "type": "Feature",
                "geometry": mapping(unary_union(polygons)),
                "properties": {
                    "field_id": row["field_id"],
                    "field_slug": row["field_slug"],
                    "field_name": row["field_name"],
                    "grower_slug": row["grower_slug"],
                    "farm_slug": row["farm_slug"],
                    "scheme": scheme,
                    "zone_id": f"{row['field_slug']}-{scheme[:1]}{band}{class_position + 1}",
                    "terrain_band": int(band),
                    "soil_position": int(class_position + 1),
                    "soil_class": label,
                    "acres": round(acres, 2),
                    "pixels": pixel_count,
                    "terrain_mean": round(float(np.nanmean(terrain_values)), 3),
                    "terrain_p10": round(float(np.nanpercentile(terrain_values, 10)), 3),
                    "terrain_p90": round(float(np.nanpercentile(terrain_values, 90)), 3),
                    "drainage_class": stats.get("drainage"),
                    "clay_pct": class_mean("clay_pct"),
                    "sand_pct": class_mean("sand_pct"),
                    "om_pct": class_mean("om_pct"),
                    "awc_cm_cm": class_mean("awc_cm_cm"),
                    "ph": class_mean("ph"),
                },
            }
        )
    return features


def main() -> int:
    args = parse_args()
    if not args.data_root:
        raise SystemExit("DATA_PIPELINE_DATA_ROOT is not set and --data-root was not passed")
    base = Path(args.data_root).expanduser().resolve() / "data-pipeline"
    fields = pd.read_csv(base / "eda" / "field-eda" / "tables" / "fields.csv")
    fields["grower_slug"] = fields["grower"].map(GROWER_DIR).fillna(fields.get("grower_slug"))
    if args.grower:
        fields = fields[fields["grower_slug"].isin(args.grower)]
        if fields.empty:
            raise SystemExit(f"no fields for growers {args.grower}")

    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else base / "workshop" / "dashboard" / "zones"
    out_dir.mkdir(parents=True, exist_ok=True)
    schemes = args.scheme or list(SCHEMES)

    summary_rows: list[dict] = []
    for scheme in schemes:
        all_features: list[dict] = []
        fields_ok = 0
        for _, row in fields.iterrows():
            try:
                features = build_field_zones(base, row, scheme, args.min_acres)
            except Exception as exc:  # keep going, report per field
                print(f"skip {row['field_slug']} ({scheme}): {exc}", file=sys.stderr)
                continue
            all_features.extend(features)
            fields_ok += 1
            field_acres = sum(feature["properties"]["acres"] for feature in features)
            summary_rows.append(
                {
                    "scheme": scheme,
                    "field_slug": row["field_slug"],
                    "grower_slug": row["grower_slug"],
                    "zones": len(features),
                    "zone_acres": round(field_acres, 1),
                    "field_acres": round(float(row["acres"]), 1),
                    "coverage_pct": round(100 * field_acres / float(row["acres"]), 1),
                }
            )
        payload = {
            "type": "FeatureCollection",
            "name": f"zones_{scheme}",
            "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scheme": scheme,
            "band_source": SCHEMES[scheme],
            "terrains_classes": ["low", "mid", "high"] if scheme == "elevation" else ["low TWI (dry)", "mid TWI", "high TWI (wet)"],
            "min_acres": args.min_acres,
            "features": all_features,
        }
        target = out_dir / f"zones_{scheme}.geojson"
        target.write_text(json.dumps(payload))
        print(f"wrote {target} ({len(all_features)} zones from {fields_ok} fields, {target.stat().st_size / 1e6:.2f} MB)")

    pd.DataFrame(summary_rows).to_csv(out_dir / "zone_summary.csv", index=False)
    print("wrote", out_dir / "zone_summary.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
