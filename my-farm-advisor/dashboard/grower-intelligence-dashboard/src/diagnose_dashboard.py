"""Health check for the grower intelligence dashboard and the runtime data it reads.

Covers layer completeness, derived-table consistency, the statistical limits of the
sample, and the full-season vs Jun-Jul NDVI window comparison. Prints a report and
writes ``diagnostics.md`` / ``diagnostics.json`` next to the dashboard outputs.

Usage
-----
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" src/diagnose_dashboard.py
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from scipy.stats import spearmanr

YEARS = list(range(2021, 2026))
SCHEMES = ("elevation", "twi")
WET = {"AR": [2024, 2025], "MO": [2024, 2025], "MS": [2021, 2025]}
DRY = {"AR": [2022, 2023], "MO": [2022, 2023], "MS": [2022, 2023]}
STATE_BY_GROWER = {"wrightland-brothers": "AR", "steele-cooter-farms": "MO", "coahoma": "MS"}


def critical_rho(n: int, alpha: float = 0.05) -> float:
    """Smallest |Spearman rho| that would clear two-sided alpha at sample size n."""
    from scipy.stats import t as student_t

    if n <= 3:
        return float("nan")
    t_crit = student_t.ppf(1 - alpha / 2, n - 2)
    return float(t_crit / np.sqrt(t_crit**2 + n - 2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", default=os.environ.get("DATA_PIPELINE_DATA_ROOT"))
    args = parser.parse_args()
    if not args.data_root:
        raise SystemExit("DATA_PIPELINE_DATA_ROOT is not set and --data-root was not passed")

    base = Path(args.data_root).expanduser().resolve() / "data-pipeline"
    dash = base / "workshop" / "dashboard"
    lines: list[str] = []
    checks: list[dict] = []
    facts: dict = {}

    def say(text: str = "") -> None:
        lines.append(text)

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        mark = "PASS" if ok else "WARN"
        say(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))

    fields = pd.read_csv(dash / "field_metrics.csv")
    season = pd.read_csv(dash / "field_season_metrics.csv")
    weather = pd.read_csv(base / "eda" / "field-eda" / "tables" / "season_weather.csv")
    monthly = pd.read_csv(dash / "weather_monthly.csv")
    manifest = json.loads((dash / "run_manifest.json").read_text())
    grower_states = dict(zip(fields["grower_slug"], fields["state"]))

    say("# Dashboard diagnostic")
    say("")
    say("## 1. Inventory")
    field_dirs = sorted((base / "growers").glob("*/farms/*/fields/*"))
    say(f"- growers: {fields['grower_slug'].nunique()} · farms: {fields['farm_slug'].nunique()} · "
        f"field directories: {len(field_dirs)} · fields in metrics: {len(fields)} · "
        f"acres: {fields['acres'].sum():,.0f}")
    facts["fields"] = len(fields)
    facts["acres"] = float(fields["acres"].sum())
    layers = {
        "boundary": "boundary/field_boundary.geojson",
        "soil summary": "soil/ssurgo_summary.csv",
        "soil polygons": "soil/ssurgo_soil_types.geojson",
        "daily weather": "weather/daily_weather.csv",
        "DEM clip": "terrain/dem/dem_clipped.tif",
        "DEM source": "terrain/dem/dem_source_reference.json",
    }
    for label, rel in layers.items():
        present = sum(1 for d in field_dirs if (d / rel).exists())
        check(f"{label} present for every field", present == len(fields), f"{present}/{len(fields)}")

    say("")
    say("## 2. NDVI coverage")
    missing_full = [
        (f"{slug}_{year}")
        for slug in fields["field_slug"]
        for year in YEARS
        if not (dash / "ndvi_annual" / f"{slug}_{year}_ndvi.tif").exists()
    ]
    missing_junjul = [
        (f"{slug}_{year}")
        for slug in fields["field_slug"]
        for year in YEARS
        if not (dash / "ndvi_annual_junjul" / f"{slug}_{year}_ndvi.tif").exists()
    ]
    facts["ndvi_full"] = 150 - len(missing_full)
    facts["ndvi_junjul"] = 150 - len(missing_junjul)
    facts["missing_junjul"] = missing_junjul
    check("full-season NDVI: 150 field-years", not missing_full, f"{150 - len(missing_full)}/150")
    check("Jun-Jul NDVI: 150 field-years", not missing_junjul,
          f"{150 - len(missing_junjul)}/150" + (f"; missing {', '.join(missing_junjul)}" if missing_junjul else ""))

    # A file can exist yet be built from a truncated scene list (e.g. a capped STAC
    # query that only returned the newest dates). Check the manifest month coverage.
    patterns: Counter = Counter()
    short: list[str] = []
    for path in sorted((base / "growers").glob("*/farms/*/fields/*/satellite/sentinel/manifest.json")):
        slug = path.parts[path.parts.index("fields") + 1]
        manifest_years = json.loads(path.read_text()).get("years", [])
        for entry in manifest_years:
            if entry.get("year") not in YEARS:
                continue
            months = tuple(entry.get("coverage_months", []))
            patterns[months] += 1
            if len(months) < 7:
                short.append(f"{slug} {entry['year']} ({len(months)} mo)")
    check("Sentinel month coverage comparable across all field-years", not short,
          f"{len(patterns)} coverage patterns; " + (f"short: {', '.join(short)}" if short else "no field-year under 7 months"))
    facts["month_patterns"] = {"|".join(map(str, key)): value for key, value in patterns.items()}

    say("")
    say("## 3. DEM and terrain")
    nodata_share = []
    for d in field_dirs:
        tif = d / "terrain" / "dem" / "dem_clipped.tif"
        boundary_path = d / "boundary" / "field_boundary.geojson"
        if not (tif.exists() and boundary_path.exists()):
            continue
        feature = json.loads(boundary_path.read_text())["features"][0]
        with rasterio.open(tif) as ds:
            geom = transform_geom("EPSG:4326", ds.crs, feature["geometry"]) if ds.crs else feature["geometry"]
            inside = geometry_mask(
                [geom], out_shape=(ds.height, ds.width), transform=ds.transform,
                invert=True, all_touched=False,
            )
            band = ds.read(1, masked=True)
            valid = inside & ~np.asarray(band.mask)
            nodata_share.append(1.0 - valid.sum() / max(inside.sum(), 1))
    nodata_share = np.array(nodata_share)
    facts["dem_min_coverage"] = float(1 - nodata_share.max()) if nodata_share.size else None
    check("DEM in-field coverage ≥ 98 % for every field", bool(nodata_share.size and nodata_share.max() <= 0.02),
          f"min {100 * (1 - nodata_share.max()):.1f} % across {len(nodata_share)} fields")

    say("")
    say("## 4. Weather and crops")
    weather_dupes = weather.groupby(["grower", "year"])["precip_in"].nunique()
    check("rainfall identical across fields within a grower-year", bool((weather_dupes == 1).all()),
          "one NASA POWER grid cell per farm")
    check("weather monthly table has 3 growers × 5 years × 7 months",
          len(monthly) == 105, f"{len(monthly)} rows")
    crops = season[["field_slug", "year", "crop"]].dropna()
    check("crop label for every field-year", len(crops) == 150, f"{len(crops)}/150")
    say(f"- fallow field-years: {int(season['is_fallow'].sum())}")

    say("")
    say("## 5. Derived tables")
    check("field_metrics: 30 rows, one per field",
          len(fields) == 30 and fields["field_slug"].is_unique, f"{len(fields)} rows")
    check("field_season_metrics: 150 rows, 30 fields × 5 years",
          len(season) == 150 and season["field_slug"].nunique() == 30, f"{len(season)} rows")
    core = ["soil_health_score", "crop_stress_index", "ndvi_adjusted", "conservation_priority"]
    na_counts = {c: int(fields[c].isna().sum()) for c in core}
    check("no missing values in headline metrics", all(v == 0 for v in na_counts.values()), str(na_counts))
    key_na = int(season["ndvi_mean"].isna().sum())
    say(f"- missing seasonal NDVI values: {key_na}")
    say(f"- run manifest keys: {', '.join(list(manifest)[:8]) if isinstance(manifest, dict) else '—'}")
    zone_summary = pd.read_csv(dash / "zones" / "zone_summary.csv")
    check("zone coverage ≥ 80 % of field acres",
          bool(zone_summary["coverage_pct"].min() >= 80),
          f"min {zone_summary['coverage_pct'].min():.1f} %, median {zone_summary['coverage_pct'].median():.1f} %")
    response = pd.read_csv(dash / "zones" / "zone_response.csv")
    junjul = pd.read_csv(dash / "zones_junjul" / "zone_response.csv")
    check("zone response: 361 zones across both schemes", len(response) == 361, f"{len(response)} rows")
    check("Jun-Jul zone response: 361 zones", len(junjul) == 361, f"{len(junjul)} rows")
    say(f"- zone classes (full season): {response['zone_class'].value_counts().to_dict()}")
    say(f"- zone classes (Jun-Jul):     {junjul['zone_class'].value_counts().to_dict()}")

    say("")
    say("## 6. HTML pages")
    pages = sorted(dash.glob("*.html"))
    check("7 pages present (index, 3 grower, 3 zone)", len(pages) == 7, f"{len(pages)} pages")
    external = 0
    attribution = 0
    link_problems = []
    for page in pages:
        html = page.read_text(encoding="utf-8")
        external += len(re.findall(r'<(?:script|img)[^>]+src="https?://|<link[^>]+href="https?://', html))
        attribution += len(re.findall(r'<a[^>]+href="https?://', html))
        for target in re.findall(r'href="([^"#]+\.html)"', html):
            if not (dash / target).exists():
                link_problems.append(f"{page.name} -> {target}")
    check("pages load no external resources (self-contained)", external == 0,
          f"{external} resource loads; {attribution} attribution links")
    check("all internal page links resolve", not link_problems, "; ".join(link_problems) or "ok")

    say("")
    say("## 7. Statistical limits and window comparison")
    sd = fields.groupby("grower_slug")["ndvi_adjusted"].std()
    facts["sd_ndvi_adjusted"] = {k: round(float(v), 4) for k, v in sd.items()}
    say(f"- between-field SD of crop-year-adjusted NDVI: {sd.min():.4f}–{sd.max():.4f}")
    rain_sd = weather.groupby(["grower", "year"])["precip_in"].std().max()
    say(f"- between-field SD of season rainfall within a grower-year: {rain_sd:.2f} in "
        "(constant, so no cross-field variance to test)")
    say(f"- minimum |rho| for p < 0.05: {critical_rho(30):.3f} (30 fields), "
        f"{critical_rho(171):.3f} (171 elevation zones), {critical_rho(190):.3f} (190 TWI zones)")

    stats_full = json.loads((dash / "zones" / "zone_stats.json").read_text())
    stats_junjul = json.loads((dash / "zones_junjul" / "zone_stats.json").read_text())
    rows = []
    for label, stats in (("Full season", stats_full), ("Jun-Jul", stats_junjul)):
        for scheme in SCHEMES:
            d = stats["schemes"][scheme]
            rows.append({
                "window": label, "scheme": scheme, "zones": d["zones"],
                "classified %": round(100 * d["classified_share"], 1),
                "mean_abs_delta": d["mean_abs_delta"],
                "rho": d["rho_terrain_vs_delta"], "p": d["p"],
                "rho crop-ctrl": d["rho_terrain_vs_delta_crop_controlled"],
                "p crop-ctrl": d["p_crop_controlled"],
            })
    table = pd.DataFrame(rows)
    say("")
    header = "| " + " | ".join(table.columns) + " |"
    say(header)
    say("| " + " | ".join("---" for _ in table.columns) + " |")
    for _, row in table.iterrows():
        say("| " + " | ".join(str(row[col]) for col in table.columns) + " |")
    facts["window_table"] = rows
    zone_years_full = len(pd.read_csv(dash / "zones" / "zone_year_ndvi.csv"))
    zone_years_junjul = len(pd.read_csv(dash / "zones_junjul" / "zone_year_ndvi.csv"))
    say(f"- zone-year rows: full {zone_years_full}, Jun-Jul {zone_years_junjul} "
        f"({100 * zone_years_junjul / zone_years_full:.0f} % of full)")
    for label, stats in (("Full season", stats_full), ("Jun-Jul", stats_junjul)):
        crops = "; ".join(
            f"{row['crop']} n={row['fields']} {row['mean_wet_minus_dry']:+.3f}"
            for row in stats.get("crop_response", [])
        )
        say(f"- crop wet-minus-dry, {label}: {crops}")
    facts["zone_year_rows"] = {"full": zone_years_full, "junjul": zone_years_junjul}

    say("")
    passed = sum(1 for c in checks if c["ok"])
    say(f"**Summary: {passed}/{len(checks)} checks passed, {len(checks) - passed} warnings.**")

    report = "\n".join(lines)
    (dash / "diagnostics.md").write_text(report + "\n")
    (dash / "diagnostics.json").write_text(json.dumps({"checks": checks, "facts": facts}, indent=2))
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
