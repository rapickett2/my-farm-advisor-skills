#!/usr/bin/env python3
"""Smoke test: build one field-year into a temp folder and check the artifacts.

Needs DATA_PIPELINE_DATA_ROOT and a finished data-pipeline run for the field.
Defaults to wrightland-lc-03, 2021.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_field_season as runner  # noqa: E402

MAX_BYTES = 1_000_000


def check(condition: bool, message: str) -> None:
    print(f"{'PASS' if condition else 'FAIL'}: {message}")
    if not condition:
        raise SystemExit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--field", default="wrightland-brothers:wrightland:wrightland-lc-03")
    parser.add_argument("--year", type=int, default=2021)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "dashboards"
        code = runner.main(
            [
                "--field", args.field, "--years", str(args.year),
                "--out", str(out), "--tables-dir", str(Path(tmp) / "tables"),
            ]
        )
        check(code == 0, "runner exited cleanly")

        slug = args.field.split(":")[-1]
        png = out / f"{slug}_{args.year}_dashboard.png"
        payload_path = out / f"{slug}_{args.year}_events.json"
        check(png.exists(), "dashboard PNG written")
        check(png.stat().st_size < MAX_BYTES, f"PNG under 1 MB ({png.stat().st_size:,} bytes)")
        check(payload_path.exists(), "events JSON written")
        check(
            (Path(tmp) / "tables" / f"{slug}_{args.year}_aligned_daily.csv").exists(),
            "aligned daily CSV written",
        )

        payload = json.loads(payload_path.read_text())
        check(payload["crop"]["name"] not in {"", "Unknown"}, f"CDL crop resolved: {payload['crop']['name']}")
        check(payload["crop"]["cdl_purity_pct"] > 0, "CDL purity recorded from the pipeline CDL table")
        check("cdl_" in payload["crop"]["cdl_source"], f"crop source: {payload['crop']['cdl_source']}")
        check(not payload["outputs"]["dashboard_png"].startswith("/"), "no absolute paths in the events JSON")
        check(payload["scene_cadence"]["scene_count"] >= 3, "at least 3 Sentinel scenes in season")
        check(payload["season"]["days"] >= 150, f"season has {payload['season']['days']} weather days")
        for key in ("precip_total_mm", "hot_days", "gdd_total_c", "tmax_max_c"):
            check(payload["metrics"].get(key) is not None, f"metric present: {key}")
        check(payload["metrics"]["gdd_total_c"] > 0, "cumulative GDD is positive")
        check(3 <= len(payload["captions"]) <= 5, f"{len(payload['captions'])} captions (3-5 expected)")
        check(payload["thresholds"]["hot_day_c"] > 0, "thresholds recorded in the events JSON")
        panels = {event["panel"] for event in payload["events"]}
        check({"01", "02"} <= panels, f"events cover NDVI and rain panels: {sorted(panels)}")
    print("Smoke test OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
