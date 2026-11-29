"""Load one field-year of data-pipeline outputs for the field-season storyline.

Only pipeline outputs are read, never grower source exports:

    growers/<grower>/farms/<farm>/boundary/field_boundaries.geojson
    growers/<grower>/farms/<farm>/fields/<slug>/weather/daily_weather.csv
    growers/<grower>/farms/<farm>/fields/<slug>/satellite/sentinel/manifest.json
    growers/<grower>/farms/<farm>/fields/<slug>/derived/tables/ndvi_year_crop_join.csv
    shared/cdl/rasters/CDL_<year>_<state_fips>.tif

The NDVI series is Sentinel-2 only. Every scene keeps its own valid-pixel
fraction so a partially cloudy scene is plotted as partial rather than silently
treated as a clean observation.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.mask import mask

_SKILL_ROOT = Path(__file__).resolve().parents[3]
_CDL_SRC = _SKILL_ROOT / "soil" / "cdl-cropland" / "src"

# A scene below this valid-pixel fraction is plotted as partial and flagged.
PARTIAL_SCENE_VALID_FRAC = 0.90
# Consecutive scenes further apart than this are reported as an observation gap.
# Sentinel cadence in these clips is roughly monthly, so 21 days would flag a
# normal interval; 35 days catches only genuine holes.
SCENE_GAP_DAYS = 35


@dataclass(frozen=True)
class FieldRef:
    """A field inside the pipeline layout: grower / farm / field slug."""

    grower: str
    farm: str
    field_slug: str

    @classmethod
    def parse(cls, text: str) -> "FieldRef":
        parts = text.split(":")
        if len(parts) != 3 or not all(parts):
            raise ValueError(f"expected <grower>:<farm>:<field>, got {text!r}")
        return cls(*parts)

    def __str__(self) -> str:
        return f"{self.grower}:{self.farm}:{self.field_slug}"


def pipeline_root() -> Path:
    root = os.environ.get("DATA_PIPELINE_DATA_ROOT", "")
    if not root or not Path(root).is_absolute():
        sys.exit("ERROR: export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime")
    return Path(root) / "data-pipeline"


def field_dir(base: Path, ref: FieldRef) -> Path:
    return base / "growers" / ref.grower / "farms" / ref.farm / "fields" / ref.field_slug


def load_field_geometry(base: Path, ref: FieldRef) -> tuple[gpd.GeoDataFrame, str]:
    """The field polygon (EPSG:4326) plus its two-digit state FIPS code."""
    path = base / "growers" / ref.grower / "farms" / ref.farm / "boundary" / "field_boundaries.geojson"
    if not path.exists():
        sys.exit(f"ERROR: missing boundary file {path}")
    gdf = gpd.read_file(path)
    row = gdf[gdf["field_id"] == ref.field_slug]
    if row.empty:
        sys.exit(f"ERROR: {ref.field_slug} not in {path}")
    row = row.to_crs("EPSG:4326").reset_index(drop=True)
    state_fips = str(row.iloc[0].get("state_fips", "")).zfill(2)
    return row, state_fips


def load_weather(root: Path) -> pd.DataFrame:
    """Daily NASA POWER rows with SI columns used by the dashboard."""
    path = root / "weather" / "daily_weather.csv"
    if not path.exists():
        sys.exit(f"ERROR: missing weather file {path}")
    df = pd.read_csv(path)
    required = {"date", "T2M_MAX", "T2M_MIN", "PRECTOTCORR"}
    missing = required - set(df.columns)
    if missing:
        sys.exit(f"ERROR: {path} is missing columns {sorted(missing)}")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    if df.empty:
        sys.exit(f"ERROR: no usable dates in {path}")
    df["year"] = df["date"].dt.year
    df["doy"] = df["date"].dt.dayofyear
    df["tmax_c"] = df["T2M_MAX"].astype(float)
    df["tmin_c"] = df["T2M_MIN"].astype(float)
    df["tmean_c"] = df["T2M"].astype(float) if "T2M" in df.columns else (df.tmax_c + df.tmin_c) / 2
    df["precip_mm"] = df["PRECTOTCORR"].astype(float).clip(lower=0.0)
    return df


def load_crop_table(root: Path) -> pd.DataFrame:
    """Year -> CDL crop rows built by the pipeline's NDVI composite step."""
    path = root / "derived" / "tables" / "ndvi_year_crop_join.csv"
    if not path.exists():
        sys.exit(f"ERROR: missing crop table {path}")
    df = pd.read_csv(path)
    df["year"] = df["year"].astype(int)
    return df


def crop_for_year(crop_table: pd.DataFrame, year: int) -> str:
    row = crop_table[crop_table["year"] == year]
    if row.empty:
        return "Unknown"
    return str(row.iloc[0]["crop_name"])


def load_sentinel_scenes(base: Path, root: Path, year: int) -> pd.DataFrame:
    """Sentinel-2 scenes for one year with resolved NDVI raster paths."""
    manifest_path = root / "satellite" / "sentinel" / "manifest.json"
    if not manifest_path.exists():
        sys.exit(f"ERROR: missing Sentinel manifest {manifest_path}")
    manifest = json.loads(manifest_path.read_text())
    rows: list[dict[str, object]] = []
    for entry in manifest.get("years", []):
        if int(entry.get("year", -1)) != year:
            continue
        for scene in entry.get("scenes", []):
            ndvi = scene.get("ndvi_tif")
            if not ndvi:
                continue
            path = base / ndvi
            if not path.exists():
                continue
            rows.append(
                {
                    "scene_date": pd.to_datetime(scene["scene_date"]),
                    "cloud_cover": float(scene.get("cloud_cover", np.nan)),
                    "ndvi_path": path,
                }
            )
    if not rows:
        return pd.DataFrame(columns=["scene_date", "cloud_cover", "ndvi_path"])
    return pd.DataFrame(rows).sort_values("scene_date").reset_index(drop=True)


def scene_stats(path: Path) -> dict[str, float]:
    """Mean, p10 and p90 NDVI over valid pixels, plus the valid-pixel fraction."""
    with rasterio.open(path) as ds:
        array = ds.read(1, masked=True)
    values = array.compressed().astype("float64")
    if values.size == 0:
        return {
            "mean": float("nan"),
            "p10": float("nan"),
            "p90": float("nan"),
            "valid_px": 0,
            "valid_frac": 0.0,
        }
    return {
        "mean": float(values.mean()),
        "p10": float(np.percentile(values, 10)),
        "p90": float(np.percentile(values, 90)),
        "valid_px": int(values.size),
        "valid_frac": float(values.size / array.size),
    }


def load_ndvi_series(
    base: Path, root: Path, year: int, season_start: date, season_end: date
) -> pd.DataFrame:
    """Per-scene NDVI statistics inside the season window."""
    columns = [
        "scene_date", "cloud_cover", "mean", "p10", "p90",
        "valid_px", "valid_frac", "partial",
    ]
    scenes = load_sentinel_scenes(base, root, year)
    if scenes.empty:
        return pd.DataFrame(columns=columns)
    rows = []
    for row in scenes.itertuples():
        stats = scene_stats(row.ndvi_path)
        stats["scene_date"] = row.scene_date
        stats["cloud_cover"] = row.cloud_cover
        rows.append(stats)
    df = pd.DataFrame(rows).sort_values("scene_date").reset_index(drop=True)
    # The clipped rasters keep the field's bounding box, so valid pixels are
    # compared with the fullest scene of the year rather than the array size.
    reference = float(df["valid_px"].max())
    df["valid_frac"] = df["valid_px"] / reference if reference else 0.0
    df["partial"] = df["valid_frac"] < PARTIAL_SCENE_VALID_FRAC
    df = df[
        (df["scene_date"].dt.date >= season_start)
        & (df["scene_date"].dt.date <= season_end)
    ]
    return df.dropna(subset=["mean"]).reset_index(drop=True)


def cdl_composition(
    geom, state_fips: str, year: int, base: Path
) -> pd.DataFrame:
    """Full CDL pixel composition for one field-year, including non-crop classes.

    Purity is computed over every zonal pixel so a field that is partly wetland or
    developed cannot look like a pure crop field.
    """
    sys.path.insert(0, str(_CDL_SRC))
    from cdl_reporting import CDL_CODES  # noqa: E402

    raster = base / "shared" / "cdl" / "rasters" / f"CDL_{year}_{state_fips}.tif"
    if not raster.exists():
        return pd.DataFrame(columns=["crop_code", "crop_name", "pixels", "pct"])
    with rasterio.open(raster) as ds:
        projected = gpd.GeoSeries([geom], crs="EPSG:4326").to_crs(ds.crs)
        data, _ = mask(
            ds, [projected.iloc[0].__geo_interface__], crop=True, filled=True
        )
    values = data[data > 0].ravel()
    if values.size == 0:
        return pd.DataFrame(columns=["crop_code", "crop_name", "pixels", "pct"])
    codes, counts = np.unique(values.astype("int32"), return_counts=True)
    total = int(counts.sum())
    rows = [
        {
            "crop_code": int(code),
            "crop_name": CDL_CODES.get(int(code), f"Code_{int(code)}"),
            "pixels": int(count),
            "pct": round(float(count) / total * 100.0, 2),
        }
        for code, count in zip(codes, counts)
    ]
    return pd.DataFrame(rows).sort_values("pct", ascending=False).reset_index(drop=True)


def cdl_crop_year(base: Path, geom, state_fips: str, year: int) -> dict[str, object]:
    """Majority CDL crop for the field-year with its share of all zonal pixels."""
    comp = cdl_composition(geom, state_fips, year, base)
    if comp.empty:
        return {"crop": "Unknown", "purity": 0.0, "year": year, "source": "unavailable"}
    top = comp.iloc[0]
    return {
        "crop": str(top["crop_name"]),
        "purity": float(top["pct"]),
        "year": year,
        "source": f"shared/cdl/rasters/CDL_{year}_{state_fips}.tif",
    }


def season_bounds(year: int, start_md: str, end_md: str) -> tuple[date, date]:
    """Season window from two MM-DD strings applied to ``year``."""
    start_month, start_day = (int(part) for part in start_md.split("-"))
    end_month, end_day = (int(part) for part in end_md.split("-"))
    return date(year, start_month, start_day), date(year, end_month, end_day)


def season_slice(weather: pd.DataFrame, year: int, start: date, end: date) -> pd.DataFrame:
    """Weather rows for one year inside the season window, with gap checks."""
    season = weather[
        (weather["year"] == year)
        & (weather["date"].dt.date >= start)
        & (weather["date"].dt.date <= end)
    ].copy()
    expected = (end - start).days + 1
    if len(season) < expected:
        print(f"  Warning: {year} season has {len(season)} of {expected} expected days")
    return season.reset_index(drop=True)
