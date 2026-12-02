#!/usr/bin/env python3
"""Build aligned field-season mini-dashboards from data-pipeline outputs.

One PNG per field-year with NDVI, precipitation, temperature/extremes and
cumulative GDD on a shared date axis, plus a small events JSON and an aligned
daily table. Reads only pipeline outputs under ``${DATA_PIPELINE_DATA_ROOT}``.

Example:
    python run_field_season.py \\
        --field wrightland-brothers:wrightland:wrightland-lc-03 --years 2021
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import field_season_dashboard as dashboard  # noqa: E402
import field_season_data as data  # noqa: E402
import field_season_events as event_rules  # noqa: E402
import field_season_metrics as metrics  # noqa: E402

DEFAULT_SEASON = "04-01:10-31"


def _years(text: str) -> list[int]:
    start, _, end = text.partition("-")
    return list(range(int(start), int(end or start) + 1))


def _relative_to(path: Path, base: Path) -> str:
    """Path relative to the pipeline root when inside it, else just the file name."""
    try:
        return str(path.relative_to(base))
    except ValueError:
        return path.name


def _clean(value):
    """JSON-safe copy: numpy scalars to Python, NaN to None."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return None if np.isnan(value) else float(value)
    if isinstance(value, float):
        return None if np.isnan(value) else value
    return value


def build_year(
    *,
    ref: data.FieldRef,
    base: Path,
    root: Path,
    weather: pd.DataFrame,
    cdl_table: pd.DataFrame,
    cdl_path: Path,
    year: int,
    season_text: str,
    out_dir: Path,
    tables_dir: Path,
) -> dict[str, object]:
    start_md, _, end_md = season_text.partition(":")
    start, end = data.season_bounds(year, start_md or "04-01", end_md or "10-31")

    season = data.season_slice(weather, year, start, end)
    if season.empty:
        raise SystemExit(f"ERROR: no weather rows for {year} between {start} and {end}")
    season = metrics.add_daily_metrics(season)

    scenes = data.load_ndvi_series(base, root, year, start, end)
    cdl = data.cdl_crop_year(cdl_table, year, cdl_path, base)
    crop = str(cdl["crop"])

    summary = metrics.summarize(season)
    events = event_rules.detect_events(season, scenes)
    n_partial = int(scenes["partial"].sum()) if not scenes.empty else 0
    captions = event_rules.build_captions(
        summary, events, crop, n_scenes=len(scenes), n_partial=n_partial
    )

    out_png = out_dir / f"{ref.field_slug}_{year}_dashboard.png"
    dashboard.render_dashboard(
        out_png=out_png,
        field_id=ref.field_slug,
        year=year,
        crop=crop,
        cdl_purity=float(cdl["purity"]),
        season=season,
        scenes=scenes,
        summary=summary,
        events=events,
        captions=captions,
        season_start=start,
        season_end=end,
    )

    tables_dir.mkdir(parents=True, exist_ok=True)
    aligned_csv = tables_dir / f"{ref.field_slug}_{year}_aligned_daily.csv"
    season[
        [
            "date", "precip_mm", "precip_7d_mm", "precip_cum_mm",
            "tmax_c", "tmin_c", "tmean_c", "gdd_c", "gdd_cum_c",
        ]
    ].to_csv(aligned_csv, index=False)

    scene_rows = [
        {
            "scene_date": row.scene_date.date().isoformat(),
            "mean_ndvi": round(float(row.mean), 4),
            "p10": round(float(row.p10), 4),
            "p90": round(float(row.p90), 4),
            "valid_frac": round(float(row.valid_frac), 4),
            "partial": bool(row.partial),
            "cloud_cover": None if pd.isna(row.cloud_cover) else round(float(row.cloud_cover), 3),
        }
        for row in scenes.itertuples()
    ]

    intervals = scenes["scene_date"].diff().dt.days.dropna() if len(scenes) > 1 else pd.Series(dtype=float)
    cadence = {
        "scene_count": int(len(scenes)),
        "median_interval_days": float(intervals.median()) if not intervals.empty else None,
        "largest_interval_days": float(intervals.max()) if not intervals.empty else None,
        "partial_scenes": int(scenes["partial"].sum()) if not scenes.empty else 0,
    }

    payload = {
        "field": {
            "grower": ref.grower,
            "farm": ref.farm,
            "field_slug": ref.field_slug,
        },
        "year": year,
        "crop": {
            "name": crop,
            "cdl_purity_pct": cdl["purity"],
            "cdl_runner_up": cdl["runner_up"],
            "cdl_source": cdl["source"],
        },
        "season": {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "days": int(len(season)),
        },
        "sources": {
            "ndvi": "satellite/sentinel/<year>/*/*_ndvi.tif (Sentinel-2)",
            "weather": "weather/daily_weather.csv (NASA POWER)",
            "crop": "derived/tables/<farm>_cdl_*_full_composition.csv (USDA CDL)",
        },
        "thresholds": metrics.thresholds(),
        "metrics": summary,
        "scenes": scene_rows,
        "scene_cadence": cadence,
        "events": events,
        "captions": captions,
        "outputs": {
            "dashboard_png": out_png.name,
            "aligned_daily_csv": _relative_to(aligned_csv, base),
        },
    }
    events_json = out_dir / f"{ref.field_slug}_{year}_events.json"
    events_json.write_text(json.dumps(_clean(payload), indent=2) + "\n")

    return {
        "year": year,
        "crop": crop,
        "purity": float(cdl["purity"]),
        "png": out_png,
        "json": events_json,
        "events": len(events),
        "scenes": len(scenes),
        "precip_mm": summary["precip_total_mm"],
        "gdd": summary["gdd_total_c"],
        "captions": captions,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--field", required=True, help="<grower>:<farm>:<field-slug>")
    parser.add_argument("--years", default="2021-2023", help="2021 or 2021-2023")
    parser.add_argument("--season", default=DEFAULT_SEASON, help="MM-DD:MM-DD window")
    parser.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parents[1] / "dashboards"),
        help="dashboard image + events JSON directory",
    )
    parser.add_argument(
        "--tables-dir",
        default="",
        help="aligned daily CSV directory (default: runtime eda/field-season-story)",
    )
    args = parser.parse_args(argv)

    ref = data.FieldRef.parse(args.field)
    base = data.pipeline_root()
    root = data.field_dir(base, ref)
    if not root.exists():
        sys.exit(f"ERROR: no field directory {root}")

    out_dir = Path(args.out).resolve()
    tables_dir = (
        Path(args.tables_dir).resolve()
        if args.tables_dir
        else base / "eda" / "field-season-story" / ref.field_slug
    )

    weather = data.load_weather(root)
    cdl_table, cdl_path = data.load_cdl_table(base, ref)

    results = []
    for year in _years(args.years):
        if year not in set(weather["year"]):
            print(f"  Skip {year}: no weather rows")
            continue
        result = build_year(
            ref=ref,
            base=base,
            root=root,
            weather=weather,
            cdl_table=cdl_table,
            cdl_path=cdl_path,
            year=year,
            season_text=args.season,
            out_dir=out_dir,
            tables_dir=tables_dir,
        )
        results.append(result)
        print(
            f"  {year}  {result['crop']:<24s} purity={result['purity']:5.1f}%  "
            f"scenes={result['scenes']:2d}  events={result['events']:2d}  "
            f"rain={result['precip_mm']:6.1f} mm  GDD={result['gdd']:6.0f}"
        )
        print(f"       -> {result['png']}")

    if not results:
        print("ERROR: nothing built")
        return 1
    print(f"\n{len(results)} dashboard(s) written to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
