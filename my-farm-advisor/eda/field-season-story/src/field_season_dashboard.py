"""Aligned field-season mini-dashboard: NDVI, rain, temperature, cumulative GDD.

One figure per field-year. All four panels share a single date axis so a reader
can scan vertically: an NDVI dip sits directly under the rain or heat event that
explains it. Event highlights are drawn as vertical bands through every panel.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import matplotlib
import matplotlib.dates as mdates
import matplotlib.patheffects as pe

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from field_season_data import SCENE_GAP_DAYS  # noqa: E402
from field_season_metrics import (  # noqa: E402
    FROST_C,
    GDD_BASE_C,
    GDD_CAP_C,
    HEAVY_RAIN_MM,
    HOT_DAY_C,
)

NDVI_COLOR = "#267000"
RAIN_COLOR = "#0072B2"
RAIN_CUM_COLOR = "#0B3D91"
TMAX_COLOR = "#D55E00"
TMIN_COLOR = "#56B4E9"
GDD_COLOR = "#E69F00"
MUTED = "#9E9E9E"
DPI = 140

plt.rcParams.update(
    {
        "font.size": 9,
        "axes.titlesize": 10,
        "axes.titleweight": "bold",
        "axes.labelsize": 9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "figure.dpi": DPI,
        "savefig.dpi": DPI,
        "savefig.bbox": "tight",
    }
)


def _panel_title(ax, number: str, title: str, detail: str = "") -> None:
    ax.set_title(f"{number}  {title}", loc="left")
    if detail:
        ax.text(
            1.0, 1.02, detail, transform=ax.transAxes, ha="right", va="bottom",
            fontsize=8, color="#555555",
        )


BAND_COLORS = {
    "heavy_rain": RAIN_COLOR,
    "dry_spell": "#C9A227",
    "heat_wave": TMAX_COLOR,
    "frost": TMIN_COLOR,
}
BAND_LABELS = {
    "heavy_rain": "heavy-rain day",
    "dry_spell": "dry spell",
    "heat_wave": "heat wave",
    "frost": "frost",
}


def _highlight_bands(axes, events) -> list[str]:
    """Shade highlighted weather events through every panel; return kinds drawn."""
    drawn: list[str] = []
    for event in events:
        if not event.get("highlight") or event["kind"] not in BAND_COLORS:
            continue
        left = pd.Timestamp(event["start"]).to_pydatetime() - timedelta(hours=12)
        right = pd.Timestamp(event["end"]).to_pydatetime() + timedelta(hours=12)
        for ax in axes:
            ax.axvspan(left, right, color=BAND_COLORS[event["kind"]], alpha=0.16, lw=0, zorder=0)
        if event["kind"] not in drawn:
            drawn.append(event["kind"])
    return drawn


def _annotate(ax, x, y, text, color, offset=(0, 14), ha="center") -> None:
    ax.annotate(
        text,
        xy=(x, y),
        xytext=offset,
        textcoords="offset points",
        ha=ha,
        fontsize=8,
        color=color,
        arrowprops=dict(arrowstyle="-", color=color, lw=0.8, shrinkA=0, shrinkB=2),
        path_effects=[pe.withStroke(linewidth=2.5, foreground="white")],
        zorder=6,
    )


def render_dashboard(
    *,
    out_png: Path,
    field_id: str,
    year: int,
    crop: str,
    cdl_purity: float,
    season: pd.DataFrame,
    scenes: pd.DataFrame,
    summary: dict[str, float],
    events: list[dict[str, object]],
    captions: list[str],
    season_start: date,
    season_end: date,
) -> Path:
    """Write the four-panel dashboard PNG and return its path."""
    dates = pd.to_datetime(season["date"])
    fig = plt.figure(figsize=(11, 12.6))
    grid = fig.add_gridspec(
        5, 1, height_ratios=[1.05, 0.95, 0.95, 1.0, 0.9], hspace=0.34,
        top=0.925, bottom=0.03,
    )
    axes = [fig.add_subplot(grid[i, 0]) for i in range(4)]
    for ax in axes[1:]:
        ax.sharex(axes[0])

    drawn_bands = _highlight_bands(axes, events)

    # 01 NDVI ---------------------------------------------------------------
    ax = axes[0]
    if scenes.empty:
        ax.text(0.5, 0.5, "No Sentinel scenes inside the season window",
                transform=ax.transAxes, ha="center", va="center", color=MUTED)
    else:
        scene_dates = pd.to_datetime(scenes["scene_date"])
        ax.fill_between(
            scene_dates, scenes["p10"], scenes["p90"],
            color=NDVI_COLOR, alpha=0.16, lw=0, label="p10–p90 across field",
        )
        ordered = scenes.reset_index(drop=True)
        has_gap = False
        for i in range(1, len(ordered)):
            pair = (ordered["scene_date"].iloc[i - 1], ordered["scene_date"].iloc[i])
            is_gap = (pair[1] - pair[0]).days > SCENE_GAP_DAYS
            has_gap = has_gap or is_gap
            ax.plot(
                pair, (ordered["mean"].iloc[i - 1], ordered["mean"].iloc[i]),
                color=NDVI_COLOR, lw=1.4 if is_gap else 1.8,
                ls=(0, (2, 3)) if is_gap else "-", alpha=0.75 if is_gap else 1.0,
            )
        ax.plot(
            scene_dates, scenes["mean"], color=NDVI_COLOR, ls="none",
            marker="o", ms=5, label="Sentinel-2 mean NDVI (scene)",
        )
        if has_gap:
            ax.plot([], [], color=NDVI_COLOR, lw=1.4, ls=(0, (2, 3)), alpha=0.75,
                    label=f"> {SCENE_GAP_DAYS} d between scenes (not interpolated)")
        partial = scenes[scenes["partial"]]
        if not partial.empty:
            ax.plot(
                pd.to_datetime(partial["scene_date"]), partial["mean"], ls="none",
                marker="o", ms=7, mfc="white", mec=NDVI_COLOR, mew=1.4,
                label="partial scene (<90% valid pixels)",
            )
        ax.set_ylim(0.0, 1.48)
        ax.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
        ax.set_ylabel("NDVI")

        cumulative = ax.twinx()
        cumulative.plot(
            scene_dates, scenes["mean"].cumsum(), color=MUTED, lw=1.0, ls="--",
            label="cumulative NDVI (Σ scene means)",
        )
        cumulative.set_ylim(0, float(scenes["mean"].sum()) / 0.76)
        cumulative.set_ylabel("Σ NDVI", color=MUTED, fontsize=8)
        cumulative.tick_params(axis="y", labelcolor=MUTED, labelsize=7)
        cumulative.spines["right"].set_visible(True)
        cumulative.spines["right"].set_color(MUTED)

        peak = scenes.loc[scenes["mean"].idxmax()]
        _annotate(
            ax, peak["scene_date"], peak["mean"],
            f"peak {peak['mean']:.2f}", NDVI_COLOR, offset=(0, 16),
        )
        greens = [event for event in events if event["kind"] == "ndvi_greenup"]
        if greens:
            green = max(greens, key=lambda event: event["score"])
            _annotate(
                ax, pd.Timestamp(green["end"]), float(green.get("value_to", 0.0)),
                f"+{float(green['magnitude']):.2f}",
                "#1B5E20", offset=(-34, -18), ha="right",
            )
        drops = [event for event in events if event["kind"] == "ndvi_drop"]
        if drops:
            drop = max(drops, key=lambda event: event["score"])
            _annotate(
                ax, pd.Timestamp(drop["end"]), float(drop.get("value_to", 0.0)),
                f"−{abs(float(drop['magnitude'])):.2f}",
                "#8C2D04", offset=(16, 38), ha="left",
            )
        handles, labels = ax.get_legend_handles_labels()
        handles.append(plt.Line2D([], [], color=MUTED, lw=1.0, ls="--"))
        labels.append("cumulative NDVI (Σ scene means)")
        ax.legend(
            handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1.0),
            ncol=2, fontsize=7, framealpha=0.9,
        )
    _panel_title(
        ax, "01", "NDVI", f"Sentinel-2 · {len(scenes)} scenes in season"
    )

    # 02 Precipitation ------------------------------------------------------
    ax = axes[1]
    heavy = season["precip_mm"] >= HEAVY_RAIN_MM
    ax.bar(dates, season["precip_mm"], width=1.0, color=RAIN_COLOR, alpha=0.75, lw=0)
    if heavy.any():
        ax.bar(
            dates[heavy], season["precip_mm"][heavy], width=1.0,
            color=RAIN_COLOR, edgecolor="#7F2704", lw=0.6, zorder=3,
        )
    ax.set_ylabel("rain (mm day⁻¹)")
    ax.set_ylim(0, float(season["precip_mm"].max()) * 1.45)
    cumulative_rain = ax.twinx()
    cumulative_rain.plot(dates, season["precip_cum_mm"], color=RAIN_CUM_COLOR, lw=1.5)
    cumulative_rain.set_ylabel("cumulative (mm)", color=RAIN_CUM_COLOR, fontsize=8)
    cumulative_rain.tick_params(axis="y", labelcolor=RAIN_CUM_COLOR, labelsize=7)
    cumulative_rain.spines["right"].set_visible(True)
    cumulative_rain.spines["right"].set_color(RAIN_CUM_COLOR)
    top = season.loc[season["precip_mm"].idxmax()]
    _annotate(
        ax, top["date"], top["precip_mm"],
        f"{top['precip_mm']:.0f} mm", RAIN_CUM_COLOR, offset=(0, 12),
    )
    ax.legend(
        handles=[
            Patch(facecolor=RAIN_COLOR, alpha=0.75, label="daily rain"),
            Patch(facecolor=RAIN_COLOR, edgecolor="#7F2704", label=f"≥ {HEAVY_RAIN_MM:g} mm"),
            plt.Line2D([], [], color=RAIN_CUM_COLOR, lw=1.5, label="cumulative"),
        ],
        loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=3,
        fontsize=7, framealpha=0.9,
    )
    _panel_title(
        ax, "02", "Precipitation",
        f"{summary.get('precip_total_mm', 0):.0f} mm season total",
    )

    # 03 Temperature and extremes ------------------------------------------
    ax = axes[2]
    ax.fill_between(
        dates, season["tmin_c"], season["tmax_c"], color="#F6C28B", alpha=0.55, lw=0
    )
    ax.plot(dates, season["tmax_c"], color=TMAX_COLOR, lw=1.1, label="Tmax")
    ax.plot(dates, season["tmin_c"], color=TMIN_COLOR, lw=1.1, label="Tmin")
    ax.axhline(HOT_DAY_C, color=TMAX_COLOR, ls="--", lw=0.9, alpha=0.8)
    ax.axhline(FROST_C, color=TMIN_COLOR, ls="--", lw=0.9, alpha=0.8)
    ax.text(
        0.995, HOT_DAY_C, f"{HOT_DAY_C:g} °C", transform=ax.get_yaxis_transform(),
        va="bottom", ha="right", fontsize=7, color=TMAX_COLOR,
    )
    ax.text(
        0.995, FROST_C, f"{FROST_C:g} °C", transform=ax.get_yaxis_transform(),
        va="bottom", ha="right", fontsize=7, color=TMIN_COLOR,
    )
    ax.set_ylim(
        min(FROST_C - 4.0, float(season["tmin_c"].min()) - 2),
        max(HOT_DAY_C + 7.0, float(season["tmax_c"].max()) + 1.0),
    )
    ax.set_ylabel("temperature (°C)")
    heat = [e for e in events if e["kind"] == "heat_wave"]
    if heat:
        event = max(heat, key=lambda e: e["score"])
        mid = pd.Timestamp(event["start"]) + (
            pd.Timestamp(event["end"]) - pd.Timestamp(event["start"])
        ) / 2
        _annotate(
            ax, mid, float(season["tmax_c"].max()),
            f"{event['days']} d ≥ {HOT_DAY_C:g} °C", TMAX_COLOR, offset=(0, 12),
        )
    ax.legend(loc="upper left", fontsize=7, ncol=2, framealpha=0.9)
    _panel_title(
        ax, "03", "Temperature and extremes",
        f"{summary.get('hot_days', 0)} days ≥ {HOT_DAY_C:g} °C",
    )

    # 04 Cumulative GDD -----------------------------------------------------
    ax = axes[3]
    ax.fill_between(dates, 0, season["gdd_cum_c"], color=GDD_COLOR, alpha=0.25, lw=0)
    ax.plot(dates, season["gdd_cum_c"], color="#B36A00", lw=1.8)
    total = float(season["gdd_cum_c"].iloc[-1])
    ax.set_ylabel("cumulative GDD (°C-day)")
    ax.set_ylim(0, total * 1.18 if total else 1)
    half = summary.get("gdd_half_date")
    if half:
        half_date = pd.Timestamp(half)
        ax.plot([half_date], [total / 2], marker="o", ms=5, color="#B36A00")
        _annotate(
            ax, half_date, total / 2,
            f"half of season GDD ({total / 2:.0f}) by {half_date:%b %d}",
            "#7A4700", offset=(0, -26),
        )
    ax.text(
        0.995, 0.06, f"{total:.0f} °C-day total",
        transform=ax.transAxes, ha="right", va="bottom",
        fontsize=9, fontweight="bold", color="#7A4700",
    )
    _panel_title(
        ax, "04", "Cumulative GDD",
        f"base {GDD_BASE_C:g} °C, Tmax capped at {GDD_CAP_C:g} °C",
    )
    ax.set_xlabel(f"{year} growing season")

    # Shared axis -----------------------------------------------------------
    for ax in axes:
        ax.set_xlim(
            pd.Timestamp(season_start).to_pydatetime(),
            pd.Timestamp(season_end).to_pydatetime(),
        )
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
        ax.grid(axis="y", color="#E6E6E6", lw=0.6, zorder=0)
    for ax in axes[:-1]:
        ax.tick_params(labelbottom=False)

    # Title and generated captions -----------------------------------------
    purity = f" · CDL purity {cdl_purity:.0f}%" if cdl_purity else ""
    fig.suptitle(
        f"{field_id} · {year} · {crop}",
        x=0.01, y=0.995, ha="left", fontsize=15, fontweight="bold",
    )
    fig.text(
        0.01, 0.972,
        f"Field-season storyline, {season_start:%b %d}–{season_end:%b %d} {year}"
        f"{purity} · Sentinel-2 NDVI, NASA POWER daily weather, USDA CDL",
        ha="left", fontsize=8.5, color="#555555",
    )

    if drawn_bands:
        band_handles = [
            Patch(facecolor=BAND_COLORS[k], alpha=0.35, label=BAND_LABELS[k]) for k in drawn_bands
        ]
        fig.legend(
            handles=band_handles, loc="upper right", bbox_to_anchor=(0.995, 0.985),
            ncol=len(band_handles), fontsize=8, frameon=False,
            title="shaded through all panels", title_fontsize=7,
        )

    caption_ax = fig.add_subplot(grid[4, 0])
    caption_ax.axis("off")
    caption_ax.text(
        0.0, 1.0, "What the panels show",
        transform=caption_ax.transAxes, va="top", fontsize=10, fontweight="bold",
    )
    body = "\n".join(f"•  {line}" for line in captions)
    caption_ax.text(
        0.0, 0.80, body,
        transform=caption_ax.transAxes, va="top", fontsize=8.6, linespacing=1.55,
    )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, facecolor="white")
    plt.close(fig)
    return out_png
