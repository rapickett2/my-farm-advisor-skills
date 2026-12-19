"""End-to-end check for the grower intelligence dashboard.

Builds one grower into a temporary directory, renders the HTML, and asserts the
things that silently break: missing fields, dropped years, NaN scores, an HTML
page without charts, or plotly.js not inlined.

Run from this directory with the runtime virtualenv:

    "$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" src/smoke_dashboard.py

Exit code 0 = pass. Nothing under the runtime tables is modified.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROWER = "wrightland-brothers"
EXPECTED_FIELDS = 10
EXPECTED_YEARS = 5


class SmokeFailure(Exception):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def main() -> int:
    root = os.environ.get("DATA_PIPELINE_DATA_ROOT")
    if not root:
        print("FAIL: DATA_PIPELINE_DATA_ROOT is not set", file=sys.stderr)
        return 2
    base = Path(root).expanduser().resolve() / "data-pipeline"
    if not base.is_dir():
        print(f"FAIL: no data-pipeline directory under {root}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="dashboard-smoke-") as tmp:
        out = Path(tmp) / "dashboard"
        build = subprocess.run(
            [sys.executable, str(HERE / "build_dashboard_data.py"), "--grower", GROWER, "--out-dir", str(out)],
            capture_output=True,
            text=True,
        )
        check(build.returncode == 0, f"build failed:\n{build.stdout}\n{build.stderr}")

        import pandas as pd  # imported here so --help works without the venv

        metrics = pd.read_csv(out / "field_metrics.csv")
        seasons = pd.read_csv(out / "field_season_metrics.csv")
        check(len(metrics) == EXPECTED_FIELDS, f"expected {EXPECTED_FIELDS} fields, got {len(metrics)}")
        check(
            seasons["year"].nunique() == EXPECTED_YEARS,
            f"expected {EXPECTED_YEARS} years, got {sorted(seasons['year'].unique())}",
        )
        for column in ("soil_health_score", "crop_stress_index", "ndvi_adjusted", "conservation_priority"):
            check(metrics[column].notna().all(), f"{column} has missing values")
        for column in ("ndvi_mean", "peer_rank", "precip_in", "dry_spell_days"):
            check(seasons[column].notna().all(), f"{column} has missing values in season rows")
        check(
            metrics["soil_health_score"].between(0, 100).all(),
            "soil_health_score outside 0-100",
        )
        check(
            metrics["crop_stress_index"].between(0, 100).all(),
            "crop_stress_index outside 0-100",
        )

        geojson = json.loads((out / "dashboard_fields.geojson").read_text())
        check(len(geojson["features"]) == EXPECTED_FIELDS, "geojson feature count does not match field count")
        check(
            all(feature["properties"].get("soil_health_score") is not None for feature in geojson["features"]),
            "geojson lost its metric join",
        )

        zones = subprocess.run(
            [sys.executable, str(HERE / "build_zones.py"), "--grower", GROWER, "--out-dir", str(out / "zones")],
            capture_output=True,
            text=True,
        )
        check(zones.returncode == 0, f"zones failed:\n{zones.stdout}\n{zones.stderr}")

        response = subprocess.run(
            [
                sys.executable,
                str(HERE / "build_zone_response.py"),
                "--data-dir", str(out),
                "--zones-dir", str(out / "zones"),
                "--annual-dir", str(base / "workshop" / "dashboard" / "ndvi_annual"),
            ],
            capture_output=True,
            text=True,
        )
        check(response.returncode == 0, f"zone response failed:\n{response.stdout}\n{response.stderr}")

        render = subprocess.run(
            [sys.executable, str(HERE / "render_dashboard.py"), "--data-dir", str(out)],
            capture_output=True,
            text=True,
        )
        check(render.returncode == 0, f"render failed:\n{render.stdout}\n{render.stderr}")

        zones_dir = out / "zones"
        check((zones_dir / "zone_response.csv").exists(), "zone_response.csv missing")
        zone_response = pd.read_csv(zones_dir / "zone_response.csv")
        check(len(zone_response) > 0, "zone_response.csv is empty")
        check(zone_response["zone_class"].notna().all(), "zone_class has missing values")
        zone_stats = json.loads((zones_dir / "zone_stats.json").read_text())
        check("elevation" in zone_stats.get("schemes", {}), "scheme comparison missing elevation")
        check("twi" in zone_stats.get("schemes", {}), "scheme comparison missing twi")

        page = out / f"{GROWER}_dashboard.html"
        check(page.exists(), "grower page not written")
        check((out / "index.html").exists(), "index page not written")
        html = page.read_text(encoding="utf-8")
        check(html.count("plotly-graph-div") >= 6, "expected at least 6 chart containers on the grower page")
        check("Do low zones fare worse" in html, "zone summary missing from page")
        check("{0}_zones.html".format(GROWER) in html, "link to the zone page missing")
        zone_page = out / f"{GROWER}_zones.html"
        check(zone_page.exists(), "zone page not written")
        zone_html = zone_page.read_text(encoding="utf-8")
        check(zone_html.count("plotly-graph-div") >= 2, "zone page should carry map and scatter")
        check("IRRIGATION" in zone_html.upper(), "irrigation table missing from zone page")
        check("Plotly.newPlot" in html or "Plotly.react" in html, "no Plotly initialisation in page")
        check(len(html) > 1_000_000, "plotly.js does not look inlined")
        check("LC 01" in html, "field labels missing from page")
        # Only the rendered markup matters; plotly.js itself contains the odd "nan".
        import re

        without_scripts = re.sub(r"<script.*?</script>", "", html, flags=re.S)
        text = re.sub(r"<[^>]+>", " ", without_scripts)
        check(not re.search(r"\bnan\b", text, re.I), "page contains visible 'nan' text")
        check(not re.search(r"\bNone\b", text), "page contains visible 'None' text")

        insights = json.loads((out / "insights.json").read_text())
        check(GROWER in insights["growers"], "grower missing from insights")
        check("attribution" in insights["growers"][GROWER], "attribution missing from insights")

    print("PASS: dashboard build, metrics and HTML render")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SmokeFailure as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
