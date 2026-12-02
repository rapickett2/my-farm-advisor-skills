"""Seasonal weather metrics for the field-season storyline.

GDD uses the standard corn/soybean convention in Celsius: Tmax capped at 30 °C,
Tmin floored at 10 °C, daily mean minus a 10 °C base, clipped at zero. That is
the same 86/50 °F method the field-eda skill uses, expressed in °C so the panel
axis matches the rest of the dashboard.
"""

from __future__ import annotations

import pandas as pd

GDD_BASE_C = 10.0
GDD_CAP_C = 30.0
HEAVY_RAIN_MM = 25.4  # 1 inch in a day
DRY_SPELL_DAYS = 14
DRY_SPELL_MM = 2.5  # ~0.1 in; below this a day is treated as no effective rain
HOT_DAY_C = 35.0  # 95 °F
HEAT_WAVE_DAYS = 3
FROST_C = 0.0
NDVI_DROP = 0.15
ROLLING_DAYS = 7


def add_daily_metrics(season: pd.DataFrame) -> pd.DataFrame:
    """Daily GDD, 7-day rolling precipitation and cumulative season totals."""
    df = season.copy()
    tmax = df["tmax_c"].clip(upper=GDD_CAP_C)
    tmin = df["tmin_c"].clip(lower=GDD_BASE_C)
    df["gdd_c"] = ((tmax + tmin) / 2.0 - GDD_BASE_C).clip(lower=0.0)
    df["gdd_cum_c"] = df["gdd_c"].cumsum()
    df["precip_7d_mm"] = df["precip_mm"].rolling(ROLLING_DAYS, min_periods=1).mean()
    df["precip_cum_mm"] = df["precip_mm"].cumsum()
    return df


def summarize(season: pd.DataFrame) -> dict[str, float]:
    """Season totals and extremes used by captions and the events JSON."""
    if season.empty:
        return {}
    precip = season["precip_mm"]
    tmax = season["tmax_c"]
    tmin = season["tmin_c"]
    gdd = season["gdd_cum_c"]
    gdd_total = float(gdd.iloc[-1])
    half_row = season[gdd >= gdd_total / 2.0]
    return {
        "days": int(len(season)),
        "season_start": season["date"].iloc[0].date().isoformat(),
        "season_end": season["date"].iloc[-1].date().isoformat(),
        "precip_total_mm": float(precip.sum()),
        "precip_max_day_mm": float(precip.max()),
        "precip_max_day": season.loc[precip.idxmax(), "date"].date().isoformat(),
        "wet_days": int((precip >= DRY_SPELL_MM).sum()),
        "dry_days": int((precip < DRY_SPELL_MM).sum()),
        "hot_days": int((tmax >= HOT_DAY_C).sum()),
        "frost_days": int((tmin <= FROST_C).sum()),
        "tmax_mean_c": float(tmax.mean()),
        "tmax_max_c": float(tmax.max()),
        "tmin_min_c": float(tmin.min()),
        "gdd_total_c": gdd_total,
        "gdd_half_date": half_row["date"].iloc[0].date().isoformat() if not half_row.empty else None,
    }


def runs(mask: pd.Series) -> list[tuple[int, int]]:
    """Index runs of consecutive True values as (start, end) inclusive pairs."""
    found: list[tuple[int, int]] = []
    start: int | None = None
    for position, flag in enumerate(mask.to_numpy()):
        if flag and start is None:
            start = position
        elif not flag and start is not None:
            found.append((start, position - 1))
            start = None
    if start is not None:
        found.append((start, len(mask) - 1))
    return found


def thresholds() -> dict[str, float]:
    """Every threshold the metrics and event rules use, for the events JSON."""
    return {
        "gdd_base_c": GDD_BASE_C,
        "gdd_cap_c": GDD_CAP_C,
        "heavy_rain_mm": HEAVY_RAIN_MM,
        "dry_spell_days": DRY_SPELL_DAYS,
        "dry_spell_mm": DRY_SPELL_MM,
        "hot_day_c": HOT_DAY_C,
        "heat_wave_days": HEAT_WAVE_DAYS,
        "frost_c": FROST_C,
        "ndvi_change": NDVI_DROP,
        "rolling_days": ROLLING_DAYS,
    }
