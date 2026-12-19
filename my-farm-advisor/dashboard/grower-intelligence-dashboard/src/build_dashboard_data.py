"""Build the integrated field metrics behind the Row Crop Intelligence dashboard.

Reads only standard data-pipeline runtime outputs for one or more growers and
writes analysis-ready tables to ``<data-root>/data-pipeline/workshop/dashboard``.
It never writes inside the repository checkout, and it never re-downloads data.

Usage
-----
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" build_dashboard_data.py \
    --grower wrightland-brothers --grower coahoma

Outputs
-------
field_season_metrics.csv   one row per field-year (NDVI, crop, weather)
field_metrics.csv          one row per field (scores, soil, terrain, baseline)
dashboard_fields.geojson   field boundaries joined to field_metrics
insights.json              per-grower ranking, attribution and headline numbers
run_manifest.json          inputs, counts, thresholds and problems encountered
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom

sys.path.insert(0, str(Path(__file__).resolve().parent))

import metrics  # noqa: E402  (local module, resolved next to this file)
import ndvi_annual  # noqa: E402

SEASON_START_MONTHDAY = (4, 1)
SEASON_END_MONTHDAY = (10, 31)
DRY_SPELL_MIN_DAYS = 14
DRY_SPELL_MAX_MM = 2.5
FALLOW_CROP_TOKENS = ("fallow", "idle")

GROWER_DISPLAY = {
    "wrightland-brothers": "Wrightland Brothers",
    "steele-cooter-farms": "Steele-Cooter Farms",
    "coahoma": "Coahoma",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--grower", action="append", default=None, help="Grower slug (repeatable); default all")
    parser.add_argument("--data-root", default=os.environ.get("DATA_PIPELINE_DATA_ROOT"), help="Runtime root")
    parser.add_argument("--out-dir", default=None, help="Output directory (default workshop/dashboard)")
    parser.add_argument("--years", default=None, help="Year window, e.g. 2021-2025")
    return parser.parse_args()


def data_root(raw: str | None) -> Path:
    if not raw:
        raise SystemExit("DATA_PIPELINE_DATA_ROOT is not set and --data-root was not passed")
    root = Path(raw).expanduser().resolve()
    base = root / "data-pipeline"
    if not base.is_dir():
        raise SystemExit(f"No data-pipeline directory under {root}")
    return base


def parse_years(raw: str | None) -> tuple[int, int] | None:
    if not raw:
        return None
    if "-" not in raw:
        year = int(raw)
        return (year, year)
    start, end = raw.split("-", 1)
    return (int(start), int(end))


def field_dir(base: Path, row: pd.Series) -> Path:
    return base / "growers" / row["grower_slug"] / "farms" / row["farm_slug"] / "fields" / row["field_slug"]


def dry_spell_days(daily: pd.DataFrame) -> int:
    """Days falling inside runs of >=14 consecutive days under 2.5 mm."""
    if daily.empty:
        return 0
    ordered = daily.sort_values("date")
    dry = ordered["precip_mm"].fillna(0.0).to_numpy() < DRY_SPELL_MAX_MM
    total = 0
    run = 0
    for is_dry in dry:
        if is_dry:
            run += 1
        else:
            if run >= DRY_SPELL_MIN_DAYS:
                total += run
            run = 0
    if run >= DRY_SPELL_MIN_DAYS:
        total += run
    return int(total)


def season_weather(field_path: Path, year: int) -> dict:
    """Season rainfall/GDD from the EDA table plus dry-spell days from daily data."""
    path = field_path / "weather" / "daily_weather.csv"
    if not path.exists():
        return {"dry_spell_days": None}
    daily = pd.read_csv(path, usecols=["date", "PRECTOTCORR"])
    daily["date"] = pd.to_datetime(daily["date"], errors="coerce")
    daily["precip_mm"] = pd.to_numeric(daily["PRECTOTCORR"], errors="coerce")
    daily = daily[daily["date"].dt.year == year]
    start = pd.Timestamp(year=year, month=SEASON_START_MONTHDAY[0], day=SEASON_START_MONTHDAY[1])
    end = pd.Timestamp(year=year, month=SEASON_END_MONTHDAY[0], day=SEASON_END_MONTHDAY[1])
    window = daily[(daily["date"] >= start) & (daily["date"] <= end)]
    return {"dry_spell_days": dry_spell_days(window)}


def monthly_weather(field_path: Path, year: int) -> list[dict]:
    """Per-month rainfall and mean Tmax inside the growing season."""
    path = field_path / "weather" / "daily_weather.csv"
    if not path.exists():
        return []
    daily = pd.read_csv(path, usecols=["date", "T2M_MAX", "PRECTOTCORR"])
    daily["date"] = pd.to_datetime(daily["date"], errors="coerce")
    daily = daily[daily["date"].dt.year == year]
    start = pd.Timestamp(year=year, month=SEASON_START_MONTHDAY[0], day=SEASON_START_MONTHDAY[1])
    end = pd.Timestamp(year=year, month=SEASON_END_MONTHDAY[0], day=SEASON_END_MONTHDAY[1])
    window = daily[(daily["date"] >= start) & (daily["date"] <= end)].copy()
    if window.empty:
        return []
    window["precip_in"] = pd.to_numeric(window["PRECTOTCORR"], errors="coerce") / 25.4
    window["tmax_c"] = pd.to_numeric(window["T2M_MAX"], errors="coerce")
    grouped = window.groupby(window["date"].dt.month).agg(
        precip_in=("precip_in", "sum"), tmax_c=("tmax_c", "mean")
    )
    return [
        {"month": int(month), "precip_in": round(float(row["precip_in"]), 3), "tmax_c": round(float(row["tmax_c"]), 2)}
        for month, row in grouped.iterrows()
    ]


def ndvi_for_year(field_path: Path, year: int, geometry: dict) -> dict:
    """Season-mean NDVI from full-coverage scenes (see ndvi_annual.py)."""
    path = field_path
    if not path.exists():
        return {"ndvi_mean": None, "ndvi_p95": None, "ndvi_cv": None, "ndvi_valid_px": 0}
    with rasterio.open(path) as dataset:
        projected = transform_geom("EPSG:4326", dataset.crs, geometry)
        inside = ~geometry_mask([projected], out_shape=(dataset.height, dataset.width), transform=dataset.transform)
        array = dataset.read(1)
        if dataset.nodata is not None:
            array = np.where(array == dataset.nodata, np.nan, array)
        return metrics.ndvi_stats(array, inside)


def soil_summary(field_path: Path) -> dict:
    path = field_path / "soil" / "ssurgo_summary.csv"
    if not path.exists():
        return {}
    frame = pd.read_csv(path)
    return {} if frame.empty else frame.iloc[0].to_dict()


def terrain_summary(field_path: Path) -> dict:
    path = field_path / "derived" / "tables" / "dem_terrain_summary.json"
    if not path.exists():
        return {}
    payload = json.loads(path.read_text())
    slope = (payload.get("slope_percentiles") or {}).get("p50")
    elevation = (payload.get("elevation_range_m") or {}).get("range")
    valid_cells = payload.get("valid_cell_count") or 0
    ponding_cells = (payload.get("ponding_risk_area") or {}).get("cell_count") or 0
    return {
        "slope_p50_pct": slope,
        "elev_range_m": elevation,
        "ponding_risk_pct": (100.0 * ponding_cells / valid_cells) if valid_cells else None,
    }


def crop_rows(base: Path) -> pd.DataFrame:
    path = base / "eda" / "field-eda" / "tables" / "cdl_majority_crop.csv"
    frame = pd.read_csv(path)
    frame["year"] = pd.to_numeric(frame["year"], errors="coerce").astype("Int64")
    return frame


def build(base: Path, growers: list[str] | None, years: tuple[int, int] | None, out_dir: Path) -> dict:
    fields = pd.read_csv(base / "eda" / "field-eda" / "tables" / "fields.csv")
    weather_table = pd.read_csv(base / "eda" / "field-eda" / "tables" / "season_weather.csv")
    crops = crop_rows(base)

    if growers:
        fields = fields[fields["grower_slug"].isin(growers)]
        if fields.empty:
            raise SystemExit(f"No fields matched growers {growers}")
    if years:
        weather_table = weather_table[weather_table["year"].between(*years)]
        crops = crops[crops["year"].between(*years)]

    problems: list[str] = []
    season_records: list[dict] = []
    monthly_records: list[dict] = []
    field_records: list[dict] = []

    for _, row in fields.iterrows():
        path = field_dir(base, row)
        if not path.is_dir():
            problems.append(f"{row['field_slug']}: field directory missing")
            continue
        boundary_path = path / "boundary" / "field_boundary.geojson"
        if not boundary_path.exists():
            problems.append(f"{row['field_slug']}: boundary missing")
            continue
        boundary = json.loads(boundary_path.read_text())
        geometry = boundary["features"][0]["geometry"]

        crop_years = crops[crops["field_id"] == row["field_id"]].dropna(subset=["year"])
        crop_by_year = {int(r["year"]): (r["crop"], float(r["crop_pct"])) for _, r in crop_years.iterrows()}

        weather_rows = weather_table[weather_table["field_id"] == row["field_id"]]
        for _, weather in weather_rows.sort_values("year").iterrows():
            year = int(weather["year"])
            crop, crop_pct = crop_by_year.get(year, (None, None))
            extra = season_weather(path, year)
            # Rebuilt from full-coverage Sentinel scenes: the pipeline composite
            # is a strip for six Holland fields in 2021 and 2023.
            annual = ndvi_annual.load_annual_ndvi(base, path, year, geometry)
            stats = ndvi_for_year(annual, year, geometry)
            for month_row in monthly_weather(path, year):
                monthly_records.append(
                    {
                        "grower_slug": row["grower_slug"],
                        "field_slug": row["field_slug"],
                        "year": year,
                        **month_row,
                    }
                )
            season_records.append(
                {
                    "grower_slug": row["grower_slug"],
                    "farm_slug": row["farm_slug"],
                    "field_slug": row["field_slug"],
                    "field_name": row["field_name"],
                    "year": year,
                    "crop": crop,
                    "crop_pct": crop_pct,
                    "is_fallow": bool(crop and any(token in str(crop).lower() for token in FALLOW_CROP_TOKENS)),
                    "gdd_f": weather.get("gdd_f"),
                    "precip_in": weather.get("precip_in"),
                    "hot_days": weather.get("hot_days"),
                    "mean_tmax_f": weather.get("mean_tmax_f"),
                    "dry_spell_days": extra.get("dry_spell_days"),
                    **stats,
                }
            )

        soil = soil_summary(path)
        score, parts = metrics.soil_health_score(soil)
        terrain = terrain_summary(path)
        latest = crop_years.sort_values("year").tail(1)
        latest_year = int(latest["year"].iloc[0]) if not latest.empty else None
        latest_crop = latest["crop"].iloc[0] if not latest.empty else None
        latest_pct = float(latest["crop_pct"].iloc[0]) if not latest.empty else None
        field_records.append(
            {
                "grower_slug": row["grower_slug"],
                "grower_display": GROWER_DISPLAY.get(row["grower_slug"], row["grower_slug"].replace("-", " ").title()),
                "farm_slug": row["farm_slug"],
                "field_slug": row["field_slug"],
                "field_id": row["field_id"],
                "field_name": row["field_name"],
                "state": row["state"],
                "county_name": row["county_name"],
                "acres": float(row["acres"]),
                "irrigation": row.get("irrigation"),
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
                "latest_year": latest_year,
                "latest_crop": latest_crop,
                "latest_crop_pct": latest_pct,
                "soil_health_score": score,
                **{f"soil_{name}": value for name, value in parts.items()},
                "avg_om_pct": metrics._num(soil.get("avg_om_pct")),
                "avg_ph": metrics._num(soil.get("avg_ph")),
                "avg_cec": metrics._num(soil.get("avg_cec")),
                "total_aws_inches": metrics._num(soil.get("total_aws_inches")),
                "avg_clay_pct": metrics._num(soil.get("avg_clay_pct")),
                "avg_sand_pct": metrics._num(soil.get("avg_sand_pct")),
                "dominant_soil": soil.get("dominant_soil"),
                "drainage_class": soil.get("drainage_class"),
                "erosion_risk": soil.get("erosion_risk"),
                **terrain,
            }
        )

    season = pd.DataFrame(season_records)
    field_frame = pd.DataFrame(field_records)

    # Peer residual: NDVI against the median of the same grower, crop and year.
    # This controls for rotation and season before any field is called weak.
    season["peer_residual"] = np.nan
    season["peer_rank"] = np.nan
    for (_grower, _year, _crop), group in season.groupby(["grower_slug", "year", "crop"], dropna=True):
        baseline = group["ndvi_mean"].median()
        season.loc[group.index, "peer_residual"] = group["ndvi_mean"] - baseline
        # A crop grown in only one field that year has no peer group: stay neutral
        # rather than scoring it as both best and worst.
        season.loc[group.index, "peer_rank"] = (
            group["ndvi_mean"].rank(pct=True) if len(group) > 1 else 0.5
        )

    crop_seasons = season[~season["is_fallow"].fillna(False) & season["ndvi_mean"].notna()]
    aggregates = (
        crop_seasons.groupby("field_slug")
        .agg(
            ndvi_baseline=("ndvi_mean", "mean"),
            ndvi_cv_mean=("ndvi_cv", "mean"),
            peer_residual=("peer_residual", "mean"),
            peer_rank=("peer_rank", "mean"),
            peer_rank_std=("peer_rank", "std"),
            years_bottom_third=("peer_rank", lambda s: int((s < 1 / 3).sum())),
            years_observed=("peer_rank", lambda s: int(s.notna().sum())),
            precip_mean_in=("precip_in", "mean"),
            ndvi_raw_mean=("ndvi_mean", "mean"),
            gdd_mean_f=("gdd_f", "mean"),
            dry_spell_days=("dry_spell_days", "mean"),
            hot_days_mean=("hot_days", "mean"),
            crop_years=("year", "nunique"),
        )
        .reset_index()
    )
    field_frame = field_frame.merge(aggregates, on="field_slug", how="left")

    # Terrain screen from the DEM (leveled ground / irrigation fit); written by
    # terrain_leveling.py and merged when present.
    leveling_path = out_dir / "terrain_leveling.csv"
    if leveling_path.exists():
        leveling = pd.read_csv(leveling_path)
        keep = ["field_slug", "terrain_relief_ft", "plane_slope_pct", "plane_resid_rmse_ft", "terrain_class"]
        field_frame = field_frame.merge(leveling[[c for c in keep if c in leveling.columns]], on="field_slug", how="left")

    # Crop-year-adjusted vigour: peer residual plus the overall mean NDVI. This
    # removes the rotation effect (corn vs double-crop soybean differ by ~0.08
    # in the same year) while keeping a readable NDVI-like scale.
    overall_ndvi = float(season["ndvi_mean"].mean())
    field_frame["ndvi_adjusted"] = (overall_ndvi + field_frame["peer_residual"]).round(3)
    field_frame["ndvi_baseline"] = field_frame["ndvi_raw_mean"]

    for grower, group in field_frame.groupby("grower_slug"):
        mask = field_frame["grower_slug"] == grower
        field_frame.loc[mask, "crop_stress_index"] = metrics.crop_stress_index(group).values
        field_frame.loc[mask, "conservation_priority"] = metrics.conservation_priority(group).values

    # Persistence beats a single bad year: a field that sits in its grower's
    # bottom third most seasons is a credible underperformer even when the
    # cross-sectional drivers are null.
    field_frame["bottom_third_share"] = (
        field_frame["years_bottom_third"] / field_frame["years_observed"].replace(0, pd.NA)
    ).round(3)

    field_frame = field_frame.round(
        {column: 3 for column in field_frame.select_dtypes("number").columns if column not in {"acres"}}
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    season.to_csv(out_dir / "field_season_metrics.csv", index=False)

    # Fields inside one farm share a NASA POWER cell, so the grower-level
    # monthly series is identical per field; average to one series per grower.
    monthly = pd.DataFrame(monthly_records)
    if not monthly.empty:
        monthly = (
            monthly.groupby(["grower_slug", "year", "month"], as_index=False)
            .agg(precip_in=("precip_in", "mean"), tmax_c=("tmax_c", "mean"), field_count=("field_slug", "nunique"))
            .round(3)
        )
    monthly.to_csv(out_dir / "weather_monthly.csv", index=False)
    field_frame.to_csv(out_dir / "field_metrics.csv", index=False)

    # Boundaries for the map, joined to the same metrics the charts use.
    frames = []
    for _, row in fields.iterrows():
        path = field_dir(base, row) / "boundary" / "field_boundary.geojson"
        if not path.exists():
            continue
        frames.append(gpd.read_file(path))
    if frames:
        boundaries = pd.concat(frames, ignore_index=True)
        boundaries = boundaries.merge(
            field_frame[
                [
                    "field_id",
                    "field_slug",
                    "grower_display",
                    "field_name",
                    "acres",
                    "soil_health_score",
                    "crop_stress_index",
                    "conservation_priority",
                    "ndvi_baseline",
                    "ndvi_adjusted",
                    "peer_rank",
                    "bottom_third_share",
                    "precip_mean_in",
                    "latest_crop",
                ]
            ],
            on="field_id",
            how="left",
        )
        boundaries.to_file(out_dir / "dashboard_fields.geojson", driver="GeoJSON")

    insights = build_insights(field_frame, season)
    (out_dir / "insights.json").write_text(json.dumps(insights, indent=2))

    manifest = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_root": str(base),
        "out_dir": str(out_dir),
        "growers": sorted(field_frame["grower_slug"].unique().tolist()),
        "field_count": int(len(field_frame)),
        "season_rows": int(len(season)),
        "monthly_rows": int(len(monthly)),
        "year_range": [int(season["year"].min()), int(season["year"].max())] if not season.empty else [],
        "thresholds": {
            "dry_spell_days": DRY_SPELL_MIN_DAYS,
            "dry_spell_mm": DRY_SPELL_MAX_MM,
            "season_window": "Apr 1 - Oct 31",
            "soil_weights": metrics.SOIL_WEIGHTS,
            "stress_weights": metrics.STRESS_WEIGHTS,
            "conservation_weights": metrics.CONSERVATION_WEIGHTS,
        },
        "problems": problems,
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2))
    return {"fields": field_frame, "season": season, "insights": insights, "problems": problems, "out_dir": out_dir}


def build_insights(fields: pd.DataFrame, season: pd.DataFrame) -> dict:
    """Per-grower ranking, drivers and headline numbers for the narrative panel."""
    result: dict = {
        "growers": {},
        "generated_from_fields": int(len(fields)),
        "pooled": {
            "vigour_vs_soil": metrics.pooled_within_grower(fields, "soil_health_score", "ndvi_adjusted"),
            "vigour_vs_within_field_cv": metrics.pooled_within_grower(fields, "ndvi_cv_mean", "ndvi_adjusted"),
            "vigour_vs_slope": metrics.pooled_within_grower(fields, "slope_p50_pct", "ndvi_adjusted"),
            "vigour_vs_ponding": metrics.pooled_within_grower(fields, "ponding_risk_pct", "ndvi_adjusted"),
        },
        "persistent_underperformers": (
            fields[fields["bottom_third_share"] >= 0.6]
            .sort_values("bottom_third_share", ascending=False)[
                ["grower_slug", "field_slug", "field_name", "bottom_third_share", "years_bottom_third", "years_observed", "latest_crop"]
            ]
            .round(2)
            .to_dict(orient="records")
        ),
        "drainage_summary": (
            fields.groupby("drainage_class")
            .agg(fields=("field_slug", "count"), mean_cv=("ndvi_cv_mean", "mean"), mean_vigour=("ndvi_adjusted", "mean"))
            .round(3)
            .reset_index()
            .to_dict(orient="records")
        ),
    }
    for grower, group in fields.groupby("grower_slug"):
        ranked = group.sort_values("crop_stress_index", ascending=False)
        best = group.sort_values("ndvi_adjusted", ascending=False).head(1)
        worst = ranked.head(1)
        result["growers"][grower] = {
            "display": group["grower_display"].iloc[0],
            "field_count": int(len(group)),
            "acres": round(float(group["acres"].sum()), 1),
            "state": group["state"].iloc[0],
            "mean_ndvi": round(float(group["ndvi_raw_mean"].mean()), 3),
            "mean_soil_health": round(float(group["soil_health_score"].mean()), 1),
            "mean_precip_in": round(float(group["precip_mean_in"].mean()), 1),
            "mean_stress": round(float(group["crop_stress_index"].mean()), 1),
            "highest_vigour": {
                "field_slug": best["field_slug"].iloc[0],
                "ndvi": round(float(best["ndvi_adjusted"].iloc[0]), 3),
                "crop": best["latest_crop"].iloc[0],
            },
            "most_stressed": {
                "field_slug": worst["field_slug"].iloc[0],
                "stress": round(float(worst["crop_stress_index"].iloc[0]), 1),
                "crop": worst["latest_crop"].iloc[0],
            },
            "attribution": metrics.attribution(group),
            "ranking": [
                {
                    "field_slug": row["field_slug"],
                    "field_name": row["field_name"],
                    "stress": round(float(row["crop_stress_index"]), 1),
                    "ndvi": round(float(row["ndvi_adjusted"]), 3),
                    "soil": round(float(row["soil_health_score"]), 1),
                }
                for _, row in ranked.iterrows()
            ],
        }
    return result


def main() -> int:
    args = parse_args()
    base = data_root(args.data_root)
    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else base / "workshop" / "dashboard"
    result = build(base, args.grower, parse_years(args.years), out_dir)
    print(f"Wrote {result['out_dir']} ({len(result['fields'])} fields, {len(result['season'])} field-years)")
    if result["problems"]:
        print(f"{len(result['problems'])} problems:")
        for problem in result["problems"]:
            print(f"  - {problem}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
