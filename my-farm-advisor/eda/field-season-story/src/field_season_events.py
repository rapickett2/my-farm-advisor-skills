"""Event detection and generated captions for the field-season storyline.

Every threshold lives in ``field_season_metrics`` so a reader can audit why a
date was flagged. Events carry the panel that supports them, which keeps the
captions tied to plotted evidence instead of prose.
"""

from __future__ import annotations

import pandas as pd

from field_season_metrics import (
    DRY_SPELL_DAYS,
    DRY_SPELL_MM,
    FROST_C,
    HEAT_WAVE_DAYS,
    HEAVY_RAIN_MM,
    HOT_DAY_C,
    NDVI_DROP,
    runs,
    summarize,
)

from field_season_data import SCENE_GAP_DAYS


def _event(
    kind: str,
    start,
    end,
    days: int,
    magnitude: float,
    unit: str,
    panel: str,
    label: str,
    score: float,
    **extra,
) -> dict[str, object]:
    event = {
        "kind": kind,
        "start": pd.Timestamp(start).date().isoformat(),
        "end": pd.Timestamp(end).date().isoformat(),
        "days": int(days),
        "magnitude": float(magnitude),
        "unit": unit,
        "panel": panel,
        "label": label,
        "score": float(score),
        "highlight": False,
    }
    event.update(extra)
    return event


def detect_weather_events(season: pd.DataFrame) -> list[dict[str, object]]:
    """Heavy rain, dry spells, heat waves and frost from the daily weather rows."""
    events: list[dict[str, object]] = []

    for row in season[season["precip_mm"] >= HEAVY_RAIN_MM].itertuples():
        events.append(
            _event(
                "heavy_rain",
                row.date,
                row.date,
                1,
                row.precip_mm,
                "mm",
                "02",
                f"Heavy rain {row.precip_mm:.1f} mm on {row.date:%b %d}",
                row.precip_mm / HEAVY_RAIN_MM,
            )
        )

    for start_i, end_i in runs(season["precip_mm"] < DRY_SPELL_MM):
        length = end_i - start_i + 1
        if length < DRY_SPELL_DAYS:
            continue
        start = season["date"].iloc[start_i]
        end = season["date"].iloc[end_i]
        events.append(
            _event(
                "dry_spell",
                start,
                end,
                length,
                length,
                "days",
                "02",
                f"Dry spell {length} days ({start:%b %d}–{end:%b %d})",
                length / DRY_SPELL_DAYS,
            )
        )

    for start_i, end_i in runs(season["tmax_c"] >= HOT_DAY_C):
        length = end_i - start_i + 1
        if length < HEAT_WAVE_DAYS:
            continue
        start = season["date"].iloc[start_i]
        end = season["date"].iloc[end_i]
        peak = float(season["tmax_c"].iloc[start_i : end_i + 1].max())
        events.append(
            _event(
                "heat_wave",
                start,
                end,
                length,
                peak,
                "degC",
                "03",
                f"Heat wave {length} days ({start:%b %d}–{end:%b %d}), peak {peak:.1f} °C",
                length / HEAT_WAVE_DAYS,
            )
        )

    frost = season[season["tmin_c"] <= FROST_C]
    if not frost.empty:
        first = frost["date"].iloc[0]
        last = frost["date"].iloc[-1]
        events.append(
            _event(
                "frost",
                first,
                last,
                int(len(frost)),
                float(frost["tmin_c"].min()),
                "degC",
                "03",
                f"Frost {len(frost)} day(s), first {first:%b %d}, last {last:%b %d}",
                1.0,
            )
        )

    return events


def detect_ndvi_events(scenes: pd.DataFrame) -> list[dict[str, object]]:
    """Peak, largest drop, fastest green-up and observation gaps in the NDVI series."""
    events: list[dict[str, object]] = []
    # Partial scenes stay on the plot but never drive an event: their field mean
    # covers only part of the field, so a change measured from one is unreliable.
    scenes = scenes[~scenes["partial"]].reset_index(drop=True)
    if scenes.empty:
        return events

    peak = scenes.loc[scenes["mean"].idxmax()]
    events.append(
        _event(
            "ndvi_peak",
            peak["scene_date"],
            peak["scene_date"],
            1,
            float(peak["mean"]),
            "ndvi",
            "01",
            f"NDVI peak {peak['mean']:.2f} on {peak['scene_date']:%b %d}",
            1.0,
        )
    )

    ordered = scenes.sort_values("scene_date").reset_index(drop=True)
    drops = ordered["mean"].diff()
    if drops.notna().any():
        drop_i = drops.idxmin()
        if drops.loc[drop_i] <= -NDVI_DROP:
            events.append(
                _event(
                    "ndvi_drop",
                    ordered["scene_date"].iloc[drop_i - 1],
                    ordered["scene_date"].iloc[drop_i],
                    1,
                    float(drops.loc[drop_i]),
                    "ndvi",
                    "01",
                    (
                        f"NDVI fell from {ordered['mean'].iloc[drop_i - 1]:.2f} to "
                        f"{ordered['mean'].iloc[drop_i]:.2f} between "
                        f"{ordered['scene_date'].iloc[drop_i - 1]:%b %d} and "
                        f"{ordered['scene_date'].iloc[drop_i]:%b %d}"
                    ),
                    abs(drops.loc[drop_i]) / NDVI_DROP,
                    value_from=float(ordered["mean"].iloc[drop_i - 1]),
                    value_to=float(ordered["mean"].iloc[drop_i]),
                )
            )
        green_i = drops.idxmax()
        if drops.loc[green_i] >= NDVI_DROP:
            events.append(
                _event(
                    "ndvi_greenup",
                    ordered["scene_date"].iloc[green_i - 1],
                    ordered["scene_date"].iloc[green_i],
                    1,
                    float(drops.loc[green_i]),
                    "ndvi",
                    "01",
                    (
                        f"NDVI rose from {ordered['mean'].iloc[green_i - 1]:.2f} to "
                        f"{ordered['mean'].iloc[green_i]:.2f} between "
                        f"{ordered['scene_date'].iloc[green_i - 1]:%b %d} and "
                        f"{ordered['scene_date'].iloc[green_i]:%b %d}"
                    ),
                    drops.loc[green_i] / NDVI_DROP,
                    value_from=float(ordered["mean"].iloc[green_i - 1]),
                    value_to=float(ordered["mean"].iloc[green_i]),
                )
            )

    dates = ordered["scene_date"].reset_index(drop=True)
    for i in range(1, len(dates)):
        gap = (dates.iloc[i] - dates.iloc[i - 1]).days
        if gap > SCENE_GAP_DAYS:
            events.append(
                _event(
                    "scene_gap",
                    dates.iloc[i - 1],
                    dates.iloc[i],
                    gap,
                    gap,
                    "days",
                    "01",
                    f"No Sentinel scene for {gap} days ({dates.iloc[i - 1]:%b %d}–{dates.iloc[i]:%b %d})",
                    gap / SCENE_GAP_DAYS,
                )
            )

    return events


HIGHLIGHT_KINDS = ("heavy_rain", "dry_spell", "heat_wave")


def mark_highlights(events: list[dict[str, object]]) -> list[dict[str, object]]:
    """Flag the strongest event of each weather type, the same ones the captions cite."""
    for kind in HIGHLIGHT_KINDS:
        candidates = [event for event in events if event["kind"] == kind]
        if candidates:
            max(candidates, key=lambda event: event["score"])["highlight"] = True
    return events


SPARSE_SCENES = 5


def build_captions(
    summary: dict[str, float],
    events: list[dict[str, object]],
    crop: str,
    n_scenes: int | None = None,
    n_partial: int = 0,
) -> list[str]:
    """Three to five short callouts, each tied to a date, a number and a panel."""
    captions: list[str] = []
    by_kind: dict[str, dict[str, object]] = {}
    for event in events:
        current = by_kind.get(str(event["kind"]))
        if current is None or float(event["score"]) > float(current["score"]):
            by_kind[str(event["kind"])] = event

    peak = by_kind.get("ndvi_peak")
    drop = by_kind.get("ndvi_drop")
    green = by_kind.get("ndvi_greenup")
    if peak and drop and green:
        captions.append(
            f"01 NDVI ({crop.lower()}): rose {green['value_from']:.2f} "
            f"({pd.Timestamp(green['start']):%b %d}) → {green['value_to']:.2f} "
            f"({pd.Timestamp(green['end']):%b %d}); largest fall "
            f"{drop['value_from']:.2f} ({pd.Timestamp(drop['start']):%b %d}) → "
            f"{drop['value_to']:.2f} ({pd.Timestamp(drop['end']):%b %d})."
        )
    elif peak and drop and "value_from" in drop:
        captions.append(
            f"01 NDVI: {crop.lower()} peaked {peak['magnitude']:.2f} "
            f"({pd.Timestamp(peak['start']):%b %d}); largest fall "
            f"{drop['value_from']:.2f} ({pd.Timestamp(drop['start']):%b %d}) → "
            f"{drop['value_to']:.2f} ({pd.Timestamp(drop['end']):%b %d})."
        )
    elif peak and green:
        captions.append(
            f"01 NDVI ({crop.lower()}): rose {green['value_from']:.2f} "
            f"({pd.Timestamp(green['start']):%b %d}) → {green['value_to']:.2f} "
            f"({pd.Timestamp(green['end']):%b %d}); peaked {peak['magnitude']:.2f} "
            f"({pd.Timestamp(peak['start']):%b %d})."
        )
    elif peak:
        captions.append(
            f"01 NDVI: peaked {peak['magnitude']:.2f} "
            f"({pd.Timestamp(peak['start']):%b %d})."
        )

    if captions and n_scenes is not None:
        usable = n_scenes - n_partial
        if usable < SPARSE_SCENES:
            captions[0] += f" Only {usable} usable scenes; timing is approximate."
        elif n_partial:
            captions[0] += f" {n_partial} partial scene(s) excluded."

    if summary:
        captions.append(
            f"02 Rain: {summary['precip_total_mm']:.0f} mm for the season; heaviest day "
            f"{summary['precip_max_day_mm']:.1f} mm "
            f"({pd.Timestamp(summary['precip_max_day']):%b %d})."
        )

    dry = by_kind.get("dry_spell")
    heat = by_kind.get("heat_wave")
    if dry:
        captions.append(
            f"02 Dry: {dry['days']} consecutive days under "
            f"{DRY_SPELL_MM:.1f} mm ({pd.Timestamp(dry['start']):%b %d}–"
            f"{pd.Timestamp(dry['end']):%b %d})."
        )
    if heat:
        overlaps = dry is not None and (
            pd.Timestamp(heat["start"]) <= pd.Timestamp(dry["end"])
            and pd.Timestamp(heat["end"]) >= pd.Timestamp(dry["start"])
        )
        captions.append(
            f"03 Heat: {heat['days']} days ≥ {HOT_DAY_C:.0f} °C "
            f"({pd.Timestamp(heat['start']):%b %d}–{pd.Timestamp(heat['end']):%b %d}), "
            f"peak {heat['magnitude']:.1f} °C"
            + (" — overlaps the dry spell." if overlaps else ".")
        )

    if summary:
        half = summary.get("gdd_half_date")
        captions.append(
            f"04 GDD: {summary['gdd_total_c']:.0f} °C-day by season end"
            + (f"; half reached {pd.Timestamp(half):%b %d}." if half else ".")
        )

    frost = by_kind.get("frost")
    if frost:
        days = int(frost["days"])
        captions.append(
            f"03 Frost: {days} day{'s' if days != 1 else ''} ≤ 0 °C "
            f"({pd.Timestamp(frost['start']):%b %d}, min {frost['magnitude']:.1f} °C)."
        )

    return captions[:5]


def detect_events(season: pd.DataFrame, scenes: pd.DataFrame) -> list[dict[str, object]]:
    events = detect_weather_events(season) + detect_ndvi_events(scenes)
    return mark_highlights(events)


def event_summary(season: pd.DataFrame) -> dict[str, float]:
    return summarize(season)
