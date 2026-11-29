"""Load one field-year of data-pipeline outputs for the field-season storyline.

Only pipeline outputs are read, never grower source exports:

    growers/<grower>/farms/<farm>/derived/tables/<farm>_cdl_<years>_full_composition.csv
    growers/<grower>/farms/<farm>/fields/<slug>/weather/daily_weather.csv
    growers/<grower>/farms/<farm>/fields/<slug>/satellite/sentinel/manifest.json
    growers/<grower>/farms/<farm>/fields/<slug>/satellite/sentinel/<year>/*/*_ndvi.tif

Nothing here depends on where the field is or how its boundary was drawn: a
field is addressed as ``<grower>:<farm>:<field>`` and every input is a standard
pipeline output. The crop for a field-year comes from the pipeline's CDL table.
The NDVI series is Sentinel-2 only. Every scene keeps its own valid-pixel
fraction so a partially cloudy scene is flagged instead of treated as clean.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio

# A scene below this fraction of the fullest scene's valid pixels is flagged partial.
PARTIAL_SCENE_VALID_FRAC = 0.90
# Consecutive scenes further apart than this are reported as an observation gap.
# Sentinel cadence in these clips is roughly monthly, so 21 days would flag a
# normal interval; 35 days catches only genuine holes.
SCENE_GAP_DAYS = 35

CDL_TABLE_PATTERN = "*_cdl_*_full_composition.csv"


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


def farm_dir(base: Path, ref: FieldRef) -> Path:
    return base / "growers" / ref.grower / "farms" / ref.farm


def field_dir(base: Path, ref: FieldRef) -> Path:
    return farm_dir(base, ref) / "fields" / ref.field_slug


def load_weather(root: Path) -> pd.DataFrame:
    """Daily NASA POWER rows with the columns used by the dashboard."""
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
    df["tmax_c"] = df["T2M_MAX"].astype(float)
    df["tmin_c"] = df["T2M_MIN"].astype(float)
    df["tmean_c"] = df["T2M"].astype(float) if "T2M" in df.columns else (df.tmax_c + df.tmin_c) / 2
    df["precip_mm"] = df["PRECTOTCORR"].astype(float).clip(lower=0.0)
    return df


def _table_years(path: Path) -> tuple[int, int]:
    """(end year, start year) from ``<farm>_cdl_<start>_<end>_full_composition.csv``."""
    match = re.search(r"_cdl_(\d{4})_(\d{4})_full_composition", path.name)
    return (int(match.group(2)), -int(match.group(1))) if match else (0, 0)


def load_cdl_table(base: Path, ref: FieldRef) -> tuple[pd.DataFrame, Path]:
    """The farm's CDL composition rows for this field, plus the table path."""
    tables = farm_dir(base, ref) / "derived" / "tables"
    matches = sorted(tables.glob(CDL_TABLE_PATTERN), key=_table_years)
    if not matches:
        sys.exit(f"ERROR: no CDL composition table ({CDL_TABLE_PATTERN}) in {tables}")
    path = matches[-1]
    df = pd.read_csv(path)
    needed = {"field_id", "year", "crop_name", "pct"}
    if needed - set(df.columns):
        sys.exit(f"ERROR: {path} is missing columns {sorted(needed - set(df.columns))}")
    df = df[df["field_id"] == ref.field_slug].copy()
    if df.empty:
        sys.exit(f"ERROR: {ref.field_slug} has no rows in {path}")
    df["year"] = df["year"].astype(int)
    return df, path


def cdl_crop_year(cdl: pd.DataFrame, year: int, table_path: Path, base: Path) -> dict[str, object]:
    """Majority CDL crop for the field-year, its share, and the runner-up if any."""
    rows = cdl[cdl["year"] == year].sort_values("pct", ascending=False)
    if rows.empty:
        years = sorted(int(y) for y in cdl["year"].unique())
        sys.exit(
            f"ERROR: the CDL table has no rows for {year} (it covers {years[0]}-{years[-1]}); "
            "the crop for this field-year is not available from the pipeline"
        )
    top = rows.iloc[0]
    second = rows.iloc[1] if len(rows) > 1 else None
    return {
        "crop": str(top["crop_name"]),
        "purity": float(top["pct"]),
        "year": year,
        "runner_up": None
        if second is None
        else {"crop": str(second["crop_name"]), "pct": float(second["pct"])},
        "source": str(table_path.relative_to(base)),
    }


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
    """Mean, p10 and p90 NDVI over valid pixels, plus the valid-pixel count."""
    with rasterio.open(path) as ds:
        array = ds.read(1, masked=True)
    values = array.compressed().astype("float64")
    if values.size == 0:
        return {"mean": float("nan"), "p10": float("nan"), "p90": float("nan"), "valid_px": 0}
    return {
        "mean": float(values.mean()),
        "p10": float(np.percentile(values, 10)),
        "p90": float(np.percentile(values, 90)),
        "valid_px": int(values.size),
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


def season_bounds(year: int, start_md: str, end_md: str) -> tuple[date, date]:
    """Season window from two MM-DD strings applied to ``year``."""
    start_month, start_day = (int(part) for part in start_md.split("-"))
    end_month, end_day = (int(part) for part in end_md.split("-"))
    return date(year, start_month, start_day), date(year, end_month, end_day)


def season_slice(weather: pd.DataFrame, year: int, start: date, end: date) -> pd.DataFrame:
    """Weather rows for one year inside the season window, with a gap check."""
    season = weather[
        (weather["year"] == year)
        & (weather["date"].dt.date >= start)
        & (weather["date"].dt.date <= end)
    ].copy()
    expected = (end - start).days + 1
    if len(season) < expected:
        print(f"  Warning: {year} season has {len(season)} of {expected} expected days")
    return season.reset_index(drop=True)
