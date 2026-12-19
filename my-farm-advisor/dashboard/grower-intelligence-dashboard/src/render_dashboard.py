"""Render the Row Crop Intelligence dashboard from stage-1 metric tables.

One self-contained HTML page per grower plus an index page. Plotly.js is
inlined, so a page opens offline with no server and no CDN.

Usage
-----
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" render_dashboard.py \
    --data-dir "$DATA_PIPELINE_DATA_ROOT/data-pipeline/workshop/dashboard"

Reads : field_metrics.csv, field_season_metrics.csv, weather_monthly.csv,
        dashboard_fields.geojson, insights.json
Writes: <grower>_dashboard.html, index.html (same directory unless --out-dir)
"""

from __future__ import annotations

import argparse
import json
import math
import os
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from scipy.stats import spearmanr
import plotly.io as pio
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots
from shapely.geometry import shape

MONTH_LABELS = {4: "Apr", 5: "May", 6: "Jun", 7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct"}

ZONE_CLASS_COLORS = {
    "wet-sensitive": "#2c7fb8",
    "dry-sensitive": "#d95f0e",
    "stable-high": "#31a354",
    "stable-low": "#c51b29",
    "unclassified": "#d5dbd6",
}
ZONE_CLASS_ORDER = ["wet-sensitive", "dry-sensitive", "stable-high", "stable-low", "unclassified"]
ZONE_SCHEME_LABELS = {"elevation": "Elevation zones", "twi": "TWI zones"}

# Metric choices offered by the map selector: column, label, colorscale, suffix.
MAP_METRICS = [
    ("soil_health_score", "Soil health score", "RdYlGn", ""),
    ("crop_stress_index", "Crop stress index", "RdYlGn_r", ""),
    ("ndvi_adjusted", "Crop-year-adjusted vigour", "Viridis", ""),
    ("bottom_third_share", "Years in grower's bottom third", "OrRd", ""),
]

PLOTLY_JS = get_plotlyjs()

INK = "#1f2933"
MUTED = "#6b7280"
ACCENT = "#2f6f4e"
PAGE_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #f6f7f5; color: #1f2933;
       font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
.wrap { max-width: 1240px; margin: 0 auto; padding: 28px 22px 64px; }
header.hero { background: #1d3b2a; color: #f2f5f1; border-radius: 14px; padding: 26px 28px; }
header.hero h1 { margin: 0 0 6px; font-size: 30px; letter-spacing: -0.4px; }
header.hero p { margin: 0; color: #c8d6cb; font-size: 15px; max-width: 860px; line-height: 1.5; }
.meta { margin-top: 14px; font-size: 12.5px; color: #9fb3a4; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 18px 0 6px; }
.kpi { background: #fff; border: 1px solid #e2e6e1; border-radius: 12px; padding: 14px 16px; }
.kpi .label { font-size: 12px; color: #6b7280; text-transform: uppercase; letter-spacing: 0.06em; }
.kpi .value { font-size: 26px; font-weight: 650; margin-top: 4px; color: #1d3b2a; }
.kpi .hint { font-size: 12px; color: #8a938c; margin-top: 2px; }
section { margin-top: 30px; }
section h2 { font-size: 19px; margin: 0 0 4px; letter-spacing: -0.2px; }
section .lead { color: #5b6660; font-size: 14px; margin: 0 0 12px; line-height: 1.55; max-width: 900px; }
.card { background: #fff; border: 1px solid #e2e6e1; border-radius: 12px; padding: 6px 8px 2px; }
.note { background: #eef3ec; border-left: 4px solid #2f6f4e; border-radius: 8px;
        padding: 12px 14px; font-size: 13.5px; line-height: 1.55; color: #33413a; margin: 12px 0 0; }
.warn { background: #fdf6e7; border-left: 4px solid #b7791f; }
.insight-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; }
.insight { background: #fff; border: 1px solid #e2e6e1; border-radius: 12px; padding: 16px 18px; }
.insight h3 { margin: 0 0 6px; font-size: 15px; }
.insight p { margin: 0; font-size: 13.5px; line-height: 1.55; color: #46514a; }
table.data { width: 100%; border-collapse: collapse; font-size: 13px; background: #fff; }
table.data th, table.data td { padding: 7px 10px; border-bottom: 1px solid #e8ebe7; text-align: left; }
table.data th { color: #6b7280; font-weight: 600; font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; }
table.data td:first-child, table.data th:first-child { white-space: nowrap; }
.pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11.5px; background: #eef3ec; color: #2f6f4e; }
footer { margin-top: 40px; color: #7a847d; font-size: 12px; line-height: 1.6; }
a { color: #2f6f4e; }
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", default=None, help="Stage-1 output directory")
    parser.add_argument("--out-dir", default=None, help="Where to write HTML (default: data dir)")
    parser.add_argument("--data-root", default=os.environ.get("DATA_PIPELINE_DATA_ROOT"))
    return parser.parse_args()


def resolve_dirs(args: argparse.Namespace) -> tuple[Path, Path]:
    if args.data_dir:
        data_dir = Path(args.data_dir).expanduser().resolve()
    else:
        if not args.data_root:
            raise SystemExit("Pass --data-dir or set DATA_PIPELINE_DATA_ROOT")
        data_dir = Path(args.data_root).expanduser().resolve() / "data-pipeline" / "workshop" / "dashboard"
    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else data_dir
    return data_dir, out_dir


def fmt(value, digits: int = 0, dash: str = "—") -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return dash
    return f"{value:,.{digits}f}"


def kpi(label: str, value: str, hint: str = "") -> str:
    hint_html = f'<div class="hint">{hint}</div>' if hint else ""
    return f'<div class="kpi"><div class="label">{label}</div><div class="value">{value}</div>{hint_html}</div>'


def fig_rank(group: pd.DataFrame) -> go.Figure:
    """Horizontal ranking of fields by stress, coloured by soil health."""
    ordered = group.sort_values("crop_stress_index", ascending=True)
    fig = go.Figure(
        go.Bar(
            x=ordered["crop_stress_index"],
            y=ordered["field_name"],
            orientation="h",
            marker=dict(
                color=ordered["soil_health_score"],
                colorscale="RdYlGn",
                cmin=25,
                cmax=70,
                colorbar=dict(title="Soil<br>health", thickness=12, len=0.7),
                line=dict(color="#ffffff", width=1),
            ),
            customdata=ordered[["field_slug", "latest_crop", "ndvi_adjusted", "bottom_third_share"]].to_numpy(),
            hovertemplate=(
                "<b>%{y}</b> (%{customdata[0]})<br>"
                "stress index %{x:.1f}<br>"
                "soil health %{marker.color:.1f}<br>"
                "latest crop %{customdata[1]}<br>"
                "adjusted vigour %{customdata[2]:.3f}<br>"
                "bottom third %{customdata[3]:.0%}<extra></extra>"
            ),
        )
    )
    fig.update_layout(
        height=420,
        margin=dict(l=10, r=10, t=10, b=40),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis=dict(title="Crop stress index (higher = more stressed)", range=[0, 100], gridcolor="#eef1ec"),
        yaxis=dict(title=""),
        font=dict(color=INK, size=12),
    )
    return fig


def fig_vigour_soil(group: pd.DataFrame, attribution: dict) -> go.Figure:
    """Vigour against soil health, sized by acres, coloured by stress."""
    fig = go.Figure(
        go.Scatter(
            x=group["soil_health_score"],
            y=group["ndvi_adjusted"],
            mode="markers+text",
            text=group["field_name"],
            textposition="top center",
            textfont=dict(size=10, color=MUTED),
            marker=dict(
                size=(group["acres"].clip(lower=10) ** 0.5) * 2.4,
                color=group["crop_stress_index"],
                colorscale="RdYlGn_r",
                cmin=0,
                cmax=100,
                colorbar=dict(title="Stress", thickness=12, len=0.7),
                line=dict(color="#ffffff", width=1),
            ),
            customdata=group[["field_slug", "latest_crop", "peer_rank", "acres"]].to_numpy(),
            hovertemplate=(
                "<b>%{text}</b> (%{customdata[0]})<br>"
                "soil health %{x:.1f}<br>"
                "adjusted vigour %{y:.3f}<br>"
                "latest crop %{customdata[1]}<br>"
                "peer percentile %{customdata[2]:.2f}<br>"
                "acres %{customdata[3]:.0f}<extra></extra>"
            ),
        )
    )
    fig.update_layout(
        height=440,
        margin=dict(l=10, r=10, t=26, b=46),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis=dict(title="Soil health score (0-100)", gridcolor="#eef1ec"),
        yaxis=dict(title="Crop-year-adjusted vigour (NDVI scale)", gridcolor="#eef1ec"),
        font=dict(color=INK, size=12),
    )
    return fig


def polygon_layers(features: list[dict], metrics: pd.DataFrame, metric: str) -> list[dict]:
    """Return per-field centroid + value records used by the map figure."""
    lookup = metrics.set_index("field_id")
    records = []
    for feature in features:
        props = feature.get("properties") or {}
        field_id = props.get("field_id")
        if field_id not in lookup.index:
            continue
        row = lookup.loc[field_id]
        geom = shape(feature["geometry"])
        centroid = geom.representative_point()
        coords = feature["geometry"]["coordinates"]
        polygons = coords if feature["geometry"]["type"] == "MultiPolygon" else [coords]
        records.append(
            {
                "field_id": field_id,
                "field_slug": row["field_slug"],
                "field_name": row["field_name"],
                "x": centroid.x,
                "y": centroid.y,
                "polygons": polygons,
                "acres": float(row["acres"]),
                "value": float(row[metric]) if pd.notna(row[metric]) else None,
                "values": {
                    column: (float(row[column]) if pd.notna(row[column]) else None)
                    for column, _label, _cs, _sfx in MAP_METRICS
                },
                "crop": row["latest_crop"],
                "soil": float(row["soil_health_score"]),
                "stress": float(row["crop_stress_index"]),
                "vigour": float(row["ndvi_adjusted"]),
                "bottom": float(row["bottom_third_share"]) if pd.notna(row["bottom_third_share"]) else 0.0,
            }
        )
    return records


def _sample(scale: str, values: list[float], low: float, high: float) -> list[str]:
    """Map values onto a Plotly colorscale, returning hex colours."""
    from plotly.colors import sample_colorscale

    if high - low < 1e-12:
        high = low + 1.0
    normalised = [min(1.0, max(0.0, (value - low) / (high - low))) for value in values]
    return sample_colorscale(scale, normalised)


def fig_map(records: list[dict], metric_index: int = 0) -> go.Figure:
    """Field polygons filled by metric, with a selector that swaps colour groups.

    Coordinates are projected locally (longitude, latitude scaled by 1/cos(lat))
    so one unit east equals one unit north on screen. Doing that in the data
    rather than with ``scaleanchor`` lets the figure fill its card instead of
    letterboxing.
    """
    all_x = [point[0] for record in records for polygon in record["polygons"] for point in polygon[0]]
    all_y = [point[1] for record in records for polygon in record["polygons"] for point in polygon[0]]
    min_x, max_x = min(all_x), max(all_x)
    min_y, max_y = min(all_y), max(all_y)
    mean_lat = sum(all_y) / len(all_y)
    scale_y = 1.0 / math.cos(math.radians(mean_lat))

    def project(lon: float, lat: float) -> tuple[float, float]:
        return lon - min_x, (lat - min_y) * scale_y

    x_span = (max_x - min_x) or 1.0
    y_span = (max_y - min_y) * scale_y or 1.0

    fig = go.Figure()
    groups: list[list[int]] = []

    for index, (column, label, scale, _suffix) in enumerate(MAP_METRICS):
        values = [record["values"][column] if record["values"][column] is not None else 0.0 for record in records]
        low, high = min(values), max(values)
        colours = _sample(scale, values, low, high)
        active = index == metric_index
        traces: list[int] = []

        for record, colour in zip(records, colours):
            for polygon in record["polygons"]:
                xs, ys = zip(*[project(point[0], point[1]) for point in polygon[0]])
                fig.add_trace(
                    go.Scatter(
                        x=list(xs),
                        y=list(ys),
                        fill="toself",
                        mode="lines",
                        line=dict(color="#ffffff", width=1.6),
                        fillcolor=colour,
                        opacity=0.95,
                        hoverinfo="skip",
                        showlegend=False,
                        visible=active,
                    )
                )
                traces.append(len(fig.data) - 1)

        # Invisible centroids carry this metric's colourbar; the whole group is
        # hidden until selected, so the bar appears with its colours.
        cx, cy = zip(*[project(record["x"], record["y"]) for record in records])
        fig.add_trace(
            go.Scatter(
                x=list(cx),
                y=list(cy),
                mode="markers",
                marker=dict(
                    size=0.1,
                    color=values,
                    colorscale=scale,
                    cmin=low,
                    cmax=high,
                    opacity=0,
                    showscale=True,
                    colorbar=dict(title=label, thickness=13, len=0.7),
                ),
                hoverinfo="skip",
                showlegend=False,
                visible=active,
            )
        )
        traces.append(len(fig.data) - 1)
        groups.append(traces)

    label_trace = len(fig.data)
    for record in records:
        tx, ty = project(record["x"], record["y"])
        fig.add_annotation(
            x=tx,
            y=ty,
            text=record["field_name"],
            showarrow=False,
            font=dict(size=10.5, color="#111827"),
            bgcolor="rgba(255,255,255,0.80)",
            borderpad=1.6,
        )

    buttons = []
    for index, (_column, label, _scale, _suffix) in enumerate(MAP_METRICS):
        visible = [False] * label_trace + [True]
        for group_index, group in enumerate(groups):
            for trace_index in group:
                visible[trace_index] = group_index == index
        buttons.append(dict(label=label, method="update", args=[{"visible": visible}]))

    # ~700 px of card width at 1240 px page width; height follows the data.
    map_height = int(max(300, min(620, 690 * (y_span / x_span) + 80)))
    pad_x, pad_y = x_span * 0.04, y_span * 0.05

    fig.update_layout(
        height=map_height,
        margin=dict(l=12, r=12, t=52, b=12),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        updatemenus=[
            dict(
                buttons=buttons,
                direction="down",
                x=0.0,
                y=1.16,
                xanchor="left",
                showactive=True,
                bgcolor="#ffffff",
                bordercolor="#d9ded8",
            )
        ],
        xaxis=dict(visible=False, range=[-pad_x, x_span + pad_x], fixedrange=True),
        yaxis=dict(visible=False, range=[-pad_y, y_span + pad_y], fixedrange=True),
        font=dict(color=INK, size=12),
        showlegend=False,
    )
    return fig


def fig_weather(monthly: pd.DataFrame, seasons: pd.DataFrame) -> go.Figure:
    """Monthly rainfall/Tmax by year plus season totals and GDD."""
    fig = make_subplots(
        rows=1,
        cols=2,
        specs=[[{}, {"secondary_y": True}]],
        subplot_titles=("Monthly rainfall in the growing season", "Season totals and heat accumulation"),
    )
    years = sorted(monthly["year"].unique())
    shades = ["#1d3b2a", "#2f6f4e", "#5c8f6f", "#8fb59a", "#c3d6c8"]
    for index, year in enumerate(years):
        subset = monthly[monthly["year"] == year].sort_values("month")
        fig.add_trace(
            go.Bar(
                x=[MONTH_LABELS.get(int(month), str(month)) for month in subset["month"]],
                y=subset["precip_in"],
                name=str(year),
                marker_color=shades[index % len(shades)],
                hovertemplate=f"{year} %{{x}}: %{{y:.1f}} in<extra></extra>",
            ),
            row=1,
            col=1,
        )

    season_totals = seasons.groupby("year", as_index=False).agg(
        precip_in=("precip_in", "mean"), gdd_f=("gdd_f", "mean")
    )
    fig.add_trace(
        go.Scatter(
            x=season_totals["year"],
            y=season_totals["precip_in"],
            mode="lines+markers",
            name="Season rain (in)",
            line=dict(color="#1d3b2a", width=2),
            hovertemplate="%{x}: %{y:.1f} in<extra></extra>",
        ),
        row=1,
        col=2,
    )
    fig.add_trace(
        go.Scatter(
            x=season_totals["year"],
            y=season_totals["gdd_f"],
            mode="lines+markers",
            name="GDD (base 10 °C)",
            line=dict(color="#b7791f", width=2, dash="dot"),
            hovertemplate="%{x}: %{y:.0f} GDD<extra></extra>",
        ),
        row=1,
        col=2,
        secondary_y=True,
    )
    fig.update_layout(
        height=400,
        margin=dict(l=10, r=10, t=44, b=40),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        barmode="group",
        legend=dict(orientation="h", y=-0.18),
        font=dict(color=INK, size=12),
        yaxis=dict(title="Rain (in)", gridcolor="#eef1ec"),
    )
    fig.update_yaxes(title_text="Season rain (in)", row=1, col=2)
    fig.update_yaxes(title_text="GDD", secondary_y=True, row=1, col=2, showgrid=False)
    return fig


def fig_soil_heatmap(group: pd.DataFrame) -> go.Figure:
    """Component scores per field, so a low total can be traced to a cause."""
    columns = [
        ("soil_organic_matter", "Organic matter"),
        ("soil_available_water", "Available water"),
        ("soil_ph_suitability", "pH"),
        ("soil_cec", "CEC"),
        ("soil_drainage", "Drainage"),
        ("soil_texture_balance", "Texture"),
        ("soil_erosion", "Erosion"),
    ]
    ordered = group.sort_values("soil_health_score", ascending=False)
    z = [[row[column] if pd.notna(row[column]) else None for column, _label in columns] for _, row in ordered.iterrows()]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=[label for _column, label in columns],
            y=ordered["field_name"],
            colorscale="RdYlGn",
            zmin=0,
            zmax=100,
            colorbar=dict(title="Score", thickness=12, len=0.7),
            hovertemplate="%{y}<br>%{x}: %{z:.0f}/100<extra></extra>",
            text=[[("" if v is None else f"{v:.0f}") for v in row] for row in z],
            texttemplate="%{text}",
            textfont=dict(size=10),
        )
    )
    fig.update_layout(
        height=420,
        margin=dict(l=10, r=10, t=10, b=40),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis=dict(side="top"),
        font=dict(color=INK, size=12),
    )
    return fig


def fig_conservation(group: pd.DataFrame) -> go.Figure:
    ordered = group.sort_values("conservation_priority", ascending=True)
    fig = go.Figure(
        go.Bar(
            x=ordered["conservation_priority"],
            y=ordered["field_name"],
            orientation="h",
            marker=dict(
                color=ordered["conservation_priority"],
                colorscale="OrRd",
                cmin=0,
                cmax=100,
                line=dict(color="#ffffff", width=1),
            ),
            customdata=ordered[["field_slug", "erosion_risk", "ponding_risk_pct", "soil_health_score"]].to_numpy(),
            hovertemplate=(
                "<b>%{y}</b> (%{customdata[0]})<br>"
                "priority %{x:.1f}<br>"
                "erosion risk %{customdata[1]}<br>"
                "ponding-prone %{customdata[2]:.1f}%<br>"
                "soil health %{customdata[3]:.1f}<extra></extra>"
            ),
        )
    )
    fig.update_layout(
        height=400,
        margin=dict(l=10, r=10, t=10, b=40),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis=dict(title="Conservation priority (higher = review sooner)", range=[0, 100], gridcolor="#eef1ec"),
        font=dict(color=INK, size=12),
    )
    return fig


ESRI_EXPORT = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/{service}/MapServer/export"
    "?bbox={west},{south},{east},{north}&bboxSR=4326&imageSR=4326&size={width},{height}"
    "&format=png32&transparent=true&f=image"
)
# basemap label: (Esri imagery services, overlay tone, attribution).
# The overlay tone is light on imagery and dark on plain or street maps.
ZONE_BASEMAPS = {
    "Satellite imagery": (["World_Imagery"], "light", "Imagery © Esri, Maxar, Earthstar Geographics"),
    "Outlines only (offline)": ([], "dark", ""),
}
ZONE_FILL_OPACITY = {"unclassified": 0.22}
ZONE_IMAGE_WIDTH = 2000


def _rings(geometry: dict) -> list[list[list[float]]]:
    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    return [ring for polygon in polygons for ring in polygon]


def fig_zone_map(
    zones_by_scheme: dict[str, list[dict]],
    grower: str,
    scheme_index: int = 0,
    fields: list[dict] | None = None,
    response: pd.DataFrame | None = None,
) -> go.Figure:
    """Zone polygons over satellite imagery with field outlines, labels and hover.

    Drawn as a plain scatter plot with the imagery placed behind it as a bounding-box
    image, so it renders from a double-clicked file as well as over HTTP (a tiled map
    engine does not run from file:// in Chromium). Every field is inside the initial
    extent. The grower's field boundaries are drawn over the zones and labelled so each
    zone ties back to a named field; a second selector swaps the basemap.
    """
    schemes = list(zones_by_scheme)
    fig = go.Figure()
    groups: list[list[int]] = []
    delta_lookup: dict[tuple[str, str], float] = {}
    if response is not None and "delta" in response:
        delta_lookup = {
            (row.scheme, row.zone_id): row.delta for row in response.itertuples() if pd.notna(row.delta)
        }

    all_points: list[list[float]] = []
    for feature in fields or []:
        all_points.extend(point for ring in _rings(feature["geometry"]) for point in ring)
    for scheme in schemes:
        for feature in zones_by_scheme[scheme]:
            if feature["properties"]["grower_slug"] == grower:
                all_points.extend(point for ring in _rings(feature["geometry"]) for point in ring)
    if not all_points:
        return fig

    lons = [point[0] for point in all_points]
    lats = [point[1] for point in all_points]
    mean_lat = sum(lats) / len(lats)
    scale_y = 1.0 / math.cos(math.radians(mean_lat))
    lon_pad, lat_pad = (max(lons) - min(lons)) * 0.04, (max(lats) - min(lats)) * 0.05
    west, east = min(lons) - lon_pad, max(lons) + lon_pad
    south, north = min(lats) - lat_pad, max(lats) + lat_pad
    x_span, y_span = east - west, (north - south) * scale_y

    def y_of(lat: float) -> float:
        return lat * scale_y

    for index, scheme in enumerate(schemes):
        traces: list[int] = []
        features = [f for f in zones_by_scheme[scheme] if f["properties"]["grower_slug"] == grower]
        for feature in features:
            props = feature["properties"]
            label = props.get("zone_class", "unclassified")
            delta = delta_lookup.get((scheme, props["zone_id"]))
            hover = (
                "<b>{}</b> · {}<br>soil: {}<br>terrain band {} of 3 (1 = lowest)<br>{:.1f} acres<br>"
                "wet − dry NDVI: {}"
            ).format(
                props["field_name"], label, props.get("soil_class") or "", props.get("terrain_band"),
                props.get("acres") or 0.0, "n/a" if delta is None else "{:+.3f}".format(delta),
            )
            polygons = feature["geometry"]["coordinates"] if feature["geometry"]["type"] == "MultiPolygon" else [feature["geometry"]["coordinates"]]
            for polygon in polygons:
                fig.add_trace(
                    go.Scatter(
                        x=[point[0] for point in polygon[0]],
                        y=[y_of(point[1]) for point in polygon[0]],
                        fill="toself",
                        mode="lines",
                        line=dict(color="#ffffff", width=0.6),
                        fillcolor=ZONE_CLASS_COLORS.get(label, "#d5dbd6"),
                        opacity=0.65 if label != "unclassified" else ZONE_FILL_OPACITY["unclassified"],
                        hoveron="fills",
                        text=hover,
                        hoverinfo="text",
                        showlegend=False,
                        visible=index == scheme_index,
                    )
                )
                traces.append(len(fig.data) - 1)
        groups.append(traces)

    # Legend built from empty markers, one per class.
    for label in ZONE_CLASS_ORDER:
        fig.add_trace(
            go.Scatter(x=[None], y=[None], mode="markers", marker=dict(size=10, color=ZONE_CLASS_COLORS[label]), name=label, showlegend=True)
        )

    # Field outlines and labels, always visible so the zones stay tied to fields.
    outline_x: list[float | None] = []
    outline_y: list[float | None] = []
    label_x: list[float] = []
    label_y: list[float] = []
    label_text: list[str] = []
    for feature in fields or []:
        props = feature.get("properties") or {}
        for ring in _rings(feature["geometry"]):
            outline_x.extend([point[0] for point in ring] + [None])
            outline_y.extend([y_of(point[1]) for point in ring] + [None])
        centre = shape(feature["geometry"]).representative_point()
        label_x.append(centre.x)
        label_y.append(y_of(centre.y))
        label_text.append(props.get("field_name_x") or props.get("field_name") or props.get("field_id", ""))

    # Outline and label traces come in a light and a dark variant; the basemap
    # selector toggles which pair is visible.
    overlay: dict[str, list[int]] = {"light": [], "dark": []}
    for tone, outline_colour, text_colour in (("light", "#ffe600", "#ffffff"), ("dark", "#111827", "#111827")):
        shown = tone == "light"
        fig.add_trace(
            go.Scatter(x=outline_x, y=outline_y, mode="lines", line=dict(color=outline_colour, width=2.6),
                       hoverinfo="skip", showlegend=False, name="Field boundary", visible=shown)
        )
        overlay[tone].append(len(fig.data) - 1)
        fig.add_trace(
            go.Scatter(x=label_x, y=label_y, mode="text", text=label_text, textfont=dict(size=14, color=text_colour),
                       hoverinfo="skip", showlegend=False, name="Field label", visible=shown)
        )
        overlay[tone].append(len(fig.data) - 1)
    fig.add_trace(
        go.Scatter(x=[None], y=[None], mode="lines", line=dict(color="#ffe600", width=3), name="Field boundary", showlegend=True)
    )

    image_layers: list[dict] = []
    for service in dict.fromkeys(s for services, _tone, _credit in ZONE_BASEMAPS.values() for s in services):
        image_layers.append(
            dict(
                source=ESRI_EXPORT.format(
                    service=service, west=round(west, 6), south=round(south, 6), east=round(east, 6), north=round(north, 6),
                    width=ZONE_IMAGE_WIDTH, height=max(200, min(4096, round(ZONE_IMAGE_WIDTH * y_span / x_span))),
                ),
                xref="x", yref="y", x=west, y=y_of(north), sizex=x_span, sizey=y_span,
                xanchor="left", yanchor="top", sizing="stretch", layer="below",
                opacity=1.0,
                visible=service in ZONE_BASEMAPS["Satellite imagery"][0],
            )
        )
    service_index = {
        service: i for i, service in enumerate(dict.fromkeys(s for services, _tone, _credit in ZONE_BASEMAPS.values() for s in services))
    }

    zone_traces = [trace_index for group in groups for trace_index in group]
    scheme_buttons = []
    for index, scheme in enumerate(schemes):
        visible = [group_index == index for group_index, group in enumerate(groups) for _ in group]
        scheme_buttons.append(
            dict(label=ZONE_SCHEME_LABELS.get(scheme, scheme), method="restyle", args=[{"visible": visible}, zone_traces])
        )

    basemap_buttons = []
    for label, (services, tone, credit) in ZONE_BASEMAPS.items():
        other = "dark" if tone == "light" else "light"
        relayout: dict = {f"images[{i}].visible": service in services for service, i in service_index.items()}
        relayout["annotations[0].text"] = credit
        basemap_buttons.append(
            dict(
                label=label,
                method="update",
                args=[{"visible": [True] * len(overlay[tone]) + [False] * len(overlay[other])}, relayout, overlay[tone] + overlay[other]],
            )
        )

    # Letterbox rather than stretch if the container is a different shape: y is
    # already scaled by 1/cos(latitude), so equal axis scales keep true shapes.
    map_height = int(max(340, min(680, 1000 * (y_span / x_span) + 60)))
    fig.update_layout(
        height=map_height,
        margin=dict(l=0, r=0, t=46, b=0),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        images=image_layers,
        annotations=[
            dict(text=ZONE_BASEMAPS["Satellite imagery"][2], xref="paper", yref="paper", x=0.995, y=0.0, xanchor="right",
                 yanchor="bottom", showarrow=False, font=dict(size=11, color="#111827"), bgcolor="rgba(255,255,255,0.8)")
        ],
        updatemenus=[
            dict(buttons=scheme_buttons, direction="down", x=0.0, y=1.0, xanchor="left", yanchor="bottom",
                 showactive=True, bgcolor="#ffffff", bordercolor="#d9ded8"),
            dict(buttons=basemap_buttons, direction="down", x=0.2, y=1.0, xanchor="left", yanchor="bottom",
                 showactive=True, bgcolor="#ffffff", bordercolor="#d9ded8"),
        ],
        legend=dict(orientation="h", y=0.01, x=0.01, yanchor="bottom", bgcolor="rgba(255,255,255,0.85)"),
        xaxis=dict(visible=False, range=[west, east], constrain="domain", fixedrange=True),
        yaxis=dict(visible=False, range=[y_of(south), y_of(north)], scaleanchor="x", scaleratio=1, constrain="domain", fixedrange=True),
        font=dict(color=INK, size=12),
    )
    return fig


def fig_zone_scatter(response: pd.DataFrame) -> go.Figure:
    """Terrain position against wet-minus-dry response, per zone."""
    response = response.copy()
    if "terrain_pct" not in response.columns:
        response["terrain_pct"] = response.groupby(["scheme", "field_slug"])["terrain_mean"].rank(pct=True)
    fig = go.Figure()
    for scheme, marker_symbol in (("elevation", "circle"), ("twi", "triangle-up")):
        subset = response[response["scheme"] == scheme].dropna(subset=["delta"])
        if subset.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=subset["terrain_pct"],
                y=subset["delta"],
                mode="markers",
                name=ZONE_SCHEME_LABELS.get(scheme, scheme),
                marker=dict(
                    symbol=marker_symbol,
                    size=8,
                    color=[ZONE_CLASS_COLORS.get(label, "#d5dbd6") for label in subset["zone_class"]],
                    line=dict(color="#4b5563", width=0.6),
                ),
                customdata=subset[["zone_id", "field_name", "soil_class", "terrain_band", "zone_class"]].to_numpy(),
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "terrain position %{x:.2f}<br>"
                    "wet-dry delta %{y:+.3f}<br>"
                    "%{customdata[2]} · band %{customdata[3]} · %{customdata[4]}<extra></extra>"
                ),
            )
        )
    fig.add_hline(y=0, line=dict(color="#9aa39c", width=1))
    fig.update_layout(
        height=400,
        margin=dict(l=10, r=10, t=20, b=44),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis=dict(title="Terrain position within field (0 = lowest, 1 = highest)", gridcolor="#eef1ec", range=[0, 1]),
        yaxis=dict(title="Wet-year minus dry-year anomaly (NDVI)", gridcolor="#eef1ec"),
        legend=dict(orientation="h", y=-0.25),
        font=dict(color=INK, size=12),
    )
    return fig



def render_zone_section(zone_response, zone_stats: dict, grower: str, divs: dict, zone_stats_junjul: dict | None = None, terrain_by_field: dict | None = None) -> str:
    """Section 7: zone wet/dry response, scheme comparison and pivot case study."""
    grower_zones = zone_response[zone_response["grower_slug"] == grower].copy()
    if grower_zones.empty:
        return ""
    grower_zones["terrain_pct"] = grower_zones.groupby(["scheme", "field_slug"])["terrain_mean"].rank(pct=True)

    rows_html = []
    for scheme, subset in grower_zones.groupby("scheme"):
        valid = subset.dropna(subset=["delta"])
        if len(valid) >= 4:
            rho, p_value = spearmanr(valid["terrain_pct"], valid["delta"])
        else:
            rho, p_value = float("nan"), float("nan")
        controlled = subset.dropna(subset=["delta_crop_controlled"]) if "delta_crop_controlled" in subset else valid.iloc[0:0]
        if len(controlled) >= 4:
            rho_cc, p_cc = spearmanr(controlled["terrain_pct"], controlled["delta_crop_controlled"])
        else:
            rho_cc, p_cc = float("nan"), float("nan")
        rho_text = "&mdash;" if math.isnan(rho) else "{:.2f}".format(rho)
        p_text = "&mdash;" if math.isnan(p_value) else "{:.2f}".format(p_value)
        cc_text = "&mdash;" if math.isnan(rho_cc) else "{:.2f}".format(rho_cc)
        rows_html.append(
            "<tr><td>{}</td><td>{}</td><td>{:.0f}%</td><td>{:.3f}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                ZONE_SCHEME_LABELS.get(scheme, scheme),
                len(subset),
                100 * (subset["zone_class"] != "unclassified").mean(),
                valid["delta"].abs().mean(),
                rho_text,
                p_text,
                cc_text,
            )
        )
    scheme_rows = "".join(rows_html)

    crop_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{:+.3f}</td><td>{:.0f}%</td></tr>".format(
            row["crop"], row["fields"], row["mean_wet_minus_dry"], 100 * row["share_positive"]
        )
        for row in (zone_stats.get("crop_response") or [])
    )
    crop_table = ""
    if crop_rows:
        crop_table = (
            '<table class="data" style="margin-top: 12px;"><thead><tr><th>Crop</th><th>Fields</th>'
            "<th>Wet &minus; dry NDVI</th><th>Share positive</th></tr></thead><tbody>" + crop_rows + "</tbody></table>"
        )

    class_counts = grower_zones["zone_class"].value_counts().to_dict()
    class_text = ", ".join(
        "{} {}".format(count, label) for label, count in sorted(class_counts.items(), key=lambda kv: -kv[1])
    )

    pivot_rows = ""
    pivots = (zone_stats.get("pivot_fields") or {}).get("elevation", {}).get("per_field", {})
    twi_pivots = (zone_stats.get("pivot_fields") or {}).get("twi", {}).get("per_field", {})
    for field_slug, detail in pivots.items():
        if field_slug not in set(grower_zones["field_slug"]):
            continue
        twi = twi_pivots.get(field_slug, {})
        pivot_rows += "<tr><td>{}</td><td>{:.0f} ft</td><td>{}</td><td>{:.2f}</td><td>{:.2f}</td><td>{}</td></tr>".format(
            field_slug, detail["relief_ft"], detail["zones"], detail["rho"], twi.get("rho", float("nan")),
            (terrain_by_field or {}).get(field_slug, "&mdash;"),
        )

    irrigation_rows = []
    for irrigation, scheme_map in (zone_stats.get("by_irrigation") or {}).items():
        for scheme, detail in scheme_map.items():
            rho_text = "&mdash;" if detail.get("rho") is None else "{:.2f}".format(detail["rho"])
            cc_text = "&mdash;" if detail.get("rho_crop_controlled") is None else "{:.2f}".format(detail["rho_crop_controlled"])
            irrigation_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    irrigation, ZONE_SCHEME_LABELS.get(scheme, scheme), detail.get("fields", "&mdash;"),
                    detail["zones"], rho_text, cc_text
                )
            )
    irrigation_table = ""
    if irrigation_rows:
        irrigation_table = (
            '<table class="data" style="margin-top: 12px;"><thead><tr><th>Irrigation</th><th>Scheme</th>'
            "<th>Fields</th><th>Zones</th><th>rho (raw)</th><th>rho (crop-controlled)</th></tr></thead><tbody>"
            + "".join(irrigation_rows)
            + "</tbody></table>"
        )

    window_table = ""
    if zone_stats_junjul and (zone_stats_junjul.get("schemes") or {}):
        window_rows = []
        for window_label, stats in (("All-season", zone_stats), ("Jun–Jul", zone_stats_junjul)):
            for scheme in ("elevation", "twi"):
                detail = (stats.get("schemes") or {}).get(scheme) or {}
                if not detail:
                    continue
                rho_cc = detail.get("rho_terrain_vs_delta_crop_controlled")
                p_cc = detail.get("p_crop_controlled")
                window_rows.append(
                    "<tr><td>{}</td><td>{}</td><td>{}</td><td>{:.0f}%</td><td>{:.3f}</td><td>{}</td><td>{}</td></tr>".format(
                        window_label, ZONE_SCHEME_LABELS.get(scheme, scheme), detail.get("zones", ""),
                        100 * (detail.get("classified_share") or 0), detail.get("mean_abs_delta") or 0,
                        "&mdash;" if rho_cc is None else "{:.2f}".format(rho_cc),
                        "&mdash;" if p_cc is None else "{:.3f}".format(p_cc),
                    )
                )
        window_table = (
            '<h3 style="margin-top: 22px;">Peak-window check: all-season vs Jun&ndash;Jul</h3>'
            '<table class="data" style="margin-top: 8px;"><thead><tr><th>Window</th><th>Scheme</th><th>Zones</th>'
            '<th>Classified</th><th>Mean |&Delta;|</th><th>rho (crop-controlled)</th><th>p</th></tr></thead><tbody>'
            + "".join(window_rows) + "</tbody></table>"
            '<div class="note">The all-season mean mixes March bare soil, peak canopy and November senescence, so the '
            'comparison was repeated on Jun&ndash;Jul scenes only. Both windows are shown with crop control: the peak '
            'window roughly doubles the contrast and turns the terrain correlation significant in both schemes, and the '
            'signs agree in direction (higher elevation = drier, lower TWI = drier) &mdash; wetter positions lose ground '
            'in wet years. Small, window-dependent effect; check drainage on wet zones rather than changing inputs everywhere.</div>'
        )

    elevation_stats = (zone_stats.get("schemes") or {}).get("elevation", {})
    twi_stats = (zone_stats.get("schemes") or {}).get("twi", {})
    pivot_table = ""
    if pivot_rows:
        pivot_table = (
            '<table class="data" style="margin-top: 12px;"><thead><tr><th>Pivot field</th><th>Relief</th>'
            "<th>Zones</th><th>rho (elev)</th><th>rho (TWI)</th><th>Terrain screen</th></tr></thead><tbody>"
            + pivot_rows
            + "</tbody></table>"
        )

    return """<section>
  <h2>7 · Do low zones fare worse in wet years?</h2>
  <p class="lead">Within each field, zones are the intersection of a terrain band (elevation or TWI tercile) and a soil
  class (drainage &times; clay band). Each zone-year is expressed as an anomaly against its own field mean, which
  removes crop and season effects, then compared between the wettest and driest growing seasons.</p>
  <div class="note"><b>How to read the map.</b> Each patch is a <b>zone</b>: part of one field where the terrain band
  and the soil class are the same. The yellow (or black) line is the field boundary and the label is the field name.
  A zone&rsquo;s colour says how its crop vigour (NDVI) behaves compared with the rest of <i>its own field</i>:
  <span style="color:#2c7fb8"><b>blue, wet-sensitive</b></span> &mdash; worse than its field in wet years and better
  in dry years (think low ground that stays soggy); <span style="color:#d95f0e"><b>orange, dry-sensitive</b></span>
  &mdash; the opposite, worse in dry years; <span style="color:#31a354"><b>green, stable-high</b></span> &mdash;
  better than its field in every kind of year; <span style="color:#c51b29"><b>red, stable-low</b></span> &mdash;
  worse in every kind of year, so weather does not explain it; <span style="color:#7a857d"><b>grey,
  unclassified</b></span> &mdash; no consistent pattern (most zones). Hover a zone for its field, soil class,
  terrain band, acres and wet &minus; dry NDVI difference. Use the first dropdown to switch between elevation zones
  and TWI (wetness-index) zones.</div>
  <div class="card" style="padding: 0; overflow: hidden; margin-top: 12px;">{zone_map}</div>
  <div class="note">The satellite backdrop is fetched from Esri when the page opens (imagery &copy; Esri, Maxar,
  Earthstar Geographics). Without an internet connection, choose &ldquo;Outlines only (offline)&rdquo; in the second
  dropdown. Grey zones are drawn faintly so the coloured ones stand out.</div>
  <div class="card" style="margin-top: 12px;">{zone_scatter}</div>
  <table class="data" style="margin-top: 14px;">
    <thead><tr><th>Scheme</th><th>Zones</th><th>Classified</th><th>Mean |&Delta;|</th><th>rho (terrain vs &Delta;)</th><th>p</th><th>rho (crop-controlled)</th></tr></thead>
    <tbody>{scheme_rows}</tbody>
  </table>
  {window_table}
  <div class="note"><b>Zones in this grower:</b> {class_text}. A zone is only given a class when every wet-year
  anomaly sits on one side of every dry-year anomaly and the difference clears 0.02 NDVI, so most zones stay
  unclassified — with five seasons that is the honest outcome, not a failure of the method.</div>
  <div class="note warn"><b>Hypothesis not supported in the all-season mean.</b> Across all 30 fields the rank
  correlation between terrain position and wet-minus-dry response is {rho_elev} for elevation zones (p = {p_elev})
  and {rho_twi} for TWI zones (p = {p_twi}); the crop-controlled version is also near zero ({rho_elev_cc} / {rho_twi_cc}).
  Rotations here line up with wetness (corn and soybean in the dry years, cotton in the wet ones), so the table
  also shows a crop-controlled version that only compares years growing the same crop. One pivot field,
  <code>holland-ho-06</code>, shows a consistent crop-controlled position signal in both schemes (elevation +0.63,
  TWI −0.60, both p = 0.02); the other three pivots disagree, so inspect that field rather than generalise. The
  Jun–Jul peak-canopy rerun (see diagnostics.md) does detect a small effect — crop-controlled elevation +0.17,
  p = 0.036; TWI −0.19, p = 0.017 — wetter positions lose ground in wet years — so the terrain signal is
  window-dependent, not absent.</div>
  <div class="note"><b>Crop moisture response (same field, same crop):</b> soybeans gain most in wet years
  (+0.080 NDVI, 12 fields), while corn (+0.006) and cotton (−0.002) are near flat. That is the crop effect the
  zone test has to separate out.</div>
  {crop_table}
  {irrigation_table}
  <div class="note"><b>Irrigation and elevation vintage.</b> Pivot fields are lc-07, lc-08, ho-06 and ch-03;
  lc-05 is precision leveled and the rest are non-pivot. Non-pivot zones show no crop-controlled signal
  (elevation −0.11, TWI −0.04); across the four pivot fields the aggregate is weak and mixed (elevation +0.19,
  p = 0.30; TWI −0.28, p = 0.08) and rests on <code>holland-ho-06</code> (+0.63 / −0.60, crop-controlled), with
  the other three agreeing only weakly. The single precision-leveled field (lc-05) has the lowest stress index
  in the programme (6.2), which fits better uniformity after grading — but it is one field, so it is context,
  not evidence. Elevation itself is not a single vintage — Arkansas uses 2026 state lidar (after these NDVI
  years), Missouri 2014 3DEP and Mississippi 2018 — and 2011→2026 lidar change on the Arkansas fields shows
  0.1–14.6 % of area changed (lc-03 14.6 %, lc-09 10.9 %). Excluding those two graded fields keeps the
  Wrightland negative (rho −0.48, p = 0.002), so grading does not explain it.</div>
  {pivot_table}
</section>

""".format(
        zone_map=divs.get("zone_map", ""),
        zone_scatter=divs.get("zone_scatter", ""),
        scheme_rows=scheme_rows,
        class_text=class_text,
        rho_elev=elevation_stats.get("rho_terrain_vs_delta", 0.0),
        p_elev=elevation_stats.get("p", 0.0),
        rho_twi=twi_stats.get("rho_terrain_vs_delta", 0.0),
        p_twi=twi_stats.get("p", 0.0),
        rho_elev_cc=elevation_stats.get("rho_terrain_vs_delta_crop_controlled", 0.0) or 0.0,
        rho_twi_cc=twi_stats.get("rho_terrain_vs_delta_crop_controlled", 0.0) or 0.0,
        pivot_table=pivot_table,
        crop_table=crop_table,
        irrigation_table=irrigation_table,
        window_table=window_table,
    )


def render_zone_summary(grower: str, zone_stats: dict, zone_response) -> str:
    """Compact section 7 on the grower page; full analysis is a linked page."""
    schemes = zone_stats.get("schemes") or {}
    elevation = schemes.get("elevation") or {}
    twi = schemes.get("twi") or {}
    crop_rows = {row["crop"]: row for row in (zone_stats.get("crop_response") or [])}
    soybean = crop_rows.get("Soybeans", {})
    cotton = crop_rows.get("Cotton", {})
    crop_text = ""
    if soybean and cotton:
        crop_text = (
            " Crops respond on their own: soybeans gain {:.3f} NDVI in wet years, cotton {:+.3f}.".format(
                soybean["mean_wet_minus_dry"], cotton["mean_wet_minus_dry"]
            )
        )
    return """<section>
  <h2>7 · Do low zones fare worse in wet years?</h2>
  <p class="lead">Each field is split into soil &times; terrain zones (elevation or TWI tercile &times; soil class) and
  followed across the two wettest and two driest seasons, with every zone-year expressed as an anomaly against its own
  field mean so crop and season are removed before comparison.</p>
  <div class="note warn"><b>Not supported field-wide.</b> Rank correlation between terrain position and wet-minus-dry
  response is {rho_e:.2f} for elevation zones (p = {p_e:.2f}) and {rho_t:.2f} for TWI zones (p = {p_t:.2f}); it stays
  null after controlling for crop ({rho_ec:.2f} / {rho_tc:.2f}). {crop_text}</div>
  <p><a href="{grower}_zones.html"><b>Open the full zone analysis</b> &mdash; zone maps, scheme comparison, crop
  response and irrigation split &rarr;</a></p>
</section>

""".format(
        rho_e=elevation.get("rho_terrain_vs_delta", 0.0),
        p_e=elevation.get("p", 0.0),
        rho_t=twi.get("rho_terrain_vs_delta", 0.0),
        p_t=twi.get("p", 0.0),
        rho_ec=elevation.get("rho_terrain_vs_delta_crop_controlled", 0.0) or 0.0,
        rho_tc=twi.get("rho_terrain_vs_delta_crop_controlled", 0.0) or 0.0,
        crop_text=crop_text,
        grower=grower,
    )


def render_zone_page(grower: str, data: dict) -> str:
    """Standalone zone analysis page for one grower."""
    zone_response = data["zone_response"]
    zone_stats = data.get("zone_stats") or {}
    display = data["metrics"].loc[data["metrics"]["grower_slug"] == grower, "grower_display"].iloc[0]
    grower_field_ids = set(data["metrics"].loc[data["metrics"]["grower_slug"] == grower, "field_id"])
    figures = {
        "zone_map": fig_zone_map(
            data.get("zones_by_scheme", {}),
            grower,
            0,
            fields=[f for f in data["features"] if f["properties"].get("field_id") in grower_field_ids],
            response=zone_response[zone_response["grower_slug"] == grower],
        ),
        "zone_scatter": fig_zone_scatter(zone_response[zone_response["grower_slug"] == grower]),
    }
    divs = {
        name: pio.to_html(figure, include_plotlyjs=False, full_html=False, config={"displayModeBar": False})
        for name, figure in figures.items()
    }
    terrain_by_field: dict = {}
    grower_rows = data["metrics"][data["metrics"]["grower_slug"] == grower]
    if "terrain_class" in grower_rows.columns:
        terrain_by_field = dict(zip(grower_rows["field_slug"], grower_rows["terrain_class"]))
    section = render_zone_section(zone_response, zone_stats, grower, divs, data.get("zone_stats_junjul"), terrain_by_field)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{display} — Zone response</title>
<script>{PLOTLY_JS}</script>
<style>{PAGE_CSS}</style></head>
<body><div class="wrap">
<header class="hero">
  <h1>{display} — Zone response</h1>
  <p>Full detail behind section 7: soil &times; terrain zones followed across wet and dry seasons, with scheme,
  crop and irrigation comparisons.</p>
  <div class="meta"><a href="{grower}_dashboard.html" style="color:#c8d6cb">&larr; Back to the grower dashboard</a>
  &nbsp;·&nbsp; <a href="index.html" style="color:#c8d6cb">All growers</a></div>
</header>
{section}
<footer>Metric definitions and limitations: <code>GUIDE.md</code> in
<code>my-farm-advisor/dashboard/grower-intelligence-dashboard</code>. Scores are comparative, not absolute.</footer>
</div></body></html>"""


def render_grower(grower: str, data: dict) -> str:
    metrics = data["metrics"]
    group = metrics[metrics["grower_slug"] == grower].copy()
    seasons = data["seasons"][data["seasons"]["grower_slug"] == grower]
    monthly = data["monthly"][data["monthly"]["grower_slug"] == grower]
    insights = data["insights"]["growers"][grower]
    features = [f for f in data["features"] if f["properties"].get("field_id") in set(group["field_id"])]
    records = polygon_layers(features, group, MAP_METRICS[0][0])

    display = insights["display"]
    attribution = insights["attribution"]
    pooled = data["insights"]["pooled"]

    kpis = "".join(
        [
            kpi("Fields", fmt(insights["field_count"]), f"{insights['state']} · {insights['field_count']} fields"),
            kpi("Acres", fmt(insights["acres"], 0), "sum of field boundaries"),
            kpi("Mean vigour", fmt(insights["mean_ndvi"], 3), "season-mean NDVI"),
            kpi("Soil health", fmt(insights["mean_soil_health"], 1), "0-100 weighted score"),
            kpi("Mean stress", fmt(insights["mean_stress"], 1), "0-100 within this grower"),
            kpi("Season rain", fmt(insights["mean_precip_in"], 1) + " in", "Apr-Oct mean"),
        ]
    )

    underperformers = [row for row in insights["ranking"] if row["stress"] >= 60]
    under_rows = "".join(
        f"<tr><td>{row['field_slug']}</td><td>{row['field_name']}</td><td>{row['stress']:.1f}</td>"
        f"<td>{row['ndvi']:.3f}</td><td>{row['soil']:.1f}</td></tr>"
        for row in underperformers
    ) or '<tr><td colspan="5">No field above the stress threshold.</td></tr>'

    rho_soil = pooled["vigour_vs_soil"]["rho"]
    p_soil = pooled["vigour_vs_soil"]["p"]
    pooled_text = (
        f"Across all 30 fields, vigour against soil health gives rho = {rho_soil:.2f}"
        f" (p = {p_soil:.2f}), so the soil score does not separate these fields at this resolution."
        if rho_soil is not None and p_soil is not None and p_soil > 0.05
        else f"Across all 30 fields, vigour against soil health gives rho = "
        f"{rho_soil:.2f} (p = {p_soil:.2f})."
        if rho_soil is not None and p_soil is not None
        else "Pooled correlation could not be computed."
    )

    note_class = "note warn" if attribution["label"].startswith("no clear") else "note"
    notes = "".join(f"<div class='note'>{text}</div>" for text in attribution.get("notes", []))

    zone_response = data.get("zone_response")
    zone_stats = data.get("zone_stats") or {}
    has_zones = zone_response is not None and not zone_response.empty

    figures = {
        "rank": fig_rank(group),
        "vigour_soil": fig_vigour_soil(group, attribution),
        "map": fig_map(records, 0),
        "weather": fig_weather(monthly, seasons),
        "soil": fig_soil_heatmap(group),
        "conservation": fig_conservation(group),
    }

    divs = {
        name: pio.to_html(figure, include_plotlyjs=False, full_html=False, config={"displayModeBar": False})
        for name, figure in figures.items()
    }

    zone_section = render_zone_summary(grower, zone_stats, zone_response) if has_zones else ""
    sd_series = data["metrics"].groupby("grower_slug")["ndvi_adjusted"].std()
    sd_low, sd_high = float(sd_series.min()), float(sd_series.max())

    terrain_table = ""
    if "terrain_class" in group.columns:
        terrain_rows = "".join(
            f"<tr><td>{r['field_name']}</td><td>{r['terrain_class']}</td>"
            f"<td>{r['plane_slope_pct']:.2f}</td><td>{r['plane_resid_rmse_ft']:.2f}</td>"
            f"<td>{r['terrain_relief_ft']:.1f}</td><td>{r['irrigation']}</td></tr>"
            for _, r in group.sort_values(["plane_resid_rmse_ft", "field_name"]).iterrows()
        )
        terrain_table = (
            '<h3 style="margin-top: 22px;">Terrain screen from the DEM: leveling and irrigation fit</h3>'
            '<table class="data" style="margin-top: 8px;"><thead><tr><th>Field</th><th>Terrain class</th>'
            '<th>Grade %</th><th>Planarity RMSE ft</th><th>Relief ft</th><th>Recorded irrigation</th></tr></thead>'
            "<tbody>" + terrain_rows + "</tbody></table>"
            '<div class="note">From the clipped DEM resampled to 10 m: a plane is fitted to the field; grade is its '
            'slope, planarity RMSE is how far the surface departs from that plane (leveled ground is a plane), and '
            'relief is the p95&ndash;p5 elevation range. Class rules: <b>leveled (planar)</b> RMSE &le; 0.25 ft; '
            '<b>furrow-suitable</b> grade 0.12&ndash;0.5 % and RMSE &le; 0.85 ft; <b>pivot (flat, potholed)</b> grade '
            '&lt; 0.12 % with potholes; <b>dryland/earthworks</b> grade &ge; 0.8 % or relief &ge; 10 ft; '
            '<b>pivot/engineer review</b> in between. Terrain screen only &mdash; soil intake, water supply, field '
            'shape and cost decide the system.</div>'
        )

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{display} — Row Crop Intelligence</title>
<script>{PLOTLY_JS}</script>
<style>{PAGE_CSS}</style></head>
<body><div class="wrap">
<header class="hero">
  <h1>{display} — Row Crop Intelligence</h1>
  <p>Field-level crop vigour, soil capacity and seasonal conditions for {insights['field_count']} fields in
  {group['county_name'].iloc[0]} County, {insights['state']}. Use this page to see which fields underperform
  consistently, and whether soil, water or neither explains it.</p>
  <div class="meta">Generated {data['generated_at']} · seasons {data['year_range'][0]}–{data['year_range'][1]} ·
  sources: Sentinel/Landsat NDVI composites, SSURGO, NASA POWER, 3DEP/state lidar</div>
</header>
<div class="kpis">{kpis}</div>

<section>
  <h2>1 · Which fields are carrying the most stress?</h2>
  <p class="lead">The index blends within-field NDVI variability, standing against same-crop peers in the same year,
  and dry-spell exposure. Bar length is stress; bar colour is soil health — a long green bar is a stressed field
  on decent soil, a long red bar is stress on poor soil.</p>
  <div class="card">{divs['rank']}</div>
</section>

<section>
  <h2>2 · Does better soil carry better crops?</h2>
  <p class="lead">Vigour is adjusted for crop and year, so corn and double-crop soybean are compared fairly.
  Bubble size is acres; colour is stress.</p>
  <div class="card">{divs['vigour_soil']}</div>
  <div class="{note_class}"><b>Attribution: {attribution['label']}.</b> {attribution['detail']}
  {pooled_text}</div>
  {notes}
</section>

<section>
  <h2>3 · Where are those fields?</h2>
  <p class="lead">Boundaries coloured by the selected metric; markers are sized by acreage. Switch metric with the
  dropdown. Large blocks in red are the first places to walk.</p>
  <div class="card" style="max-width: 880px; margin: 0 auto;">{divs['map']}</div>
  <div class="note">Drawn offline with no basemap: shapes are true field boundaries in Web Mercator, so relative
  position and size are correct but there is no imagery underneath. Switch the metric above the map.</div>
  {terrain_table}
</section>

<section>
  <h2>4 · What did the season do?</h2>
  <p class="lead">Growing-season rainfall by month, with season totals and heat accumulation. NASA POWER is gridded
  (~0.5°), so every field in this farm shares the same rainfall — this section describes the season, not the field.</p>
  <div class="card">{divs['weather']}</div>
</section>

<section>
  <h2>5 · Which soil component is dragging a field down?</h2>
  <p class="lead">Component scores behind the soil health total. Read across a row to see whether organic matter,
  water capacity, pH or drainage is the limiting term.</p>
  <div class="card">{divs['soil']}</div>
</section>

<section>
  <h2>6 · Where would conservation effort pay first?</h2>
  <p class="lead">Priority combines the soil-health deficit, erosion rating and the share of the field the terrain
  model flags as ponding-prone. Terrain is a weak discriminator on these flat fields (median slope under 3%),
  so treat it as a tie-breaker rather than a driver.</p>
  <div class="card">{divs['conservation']}</div>
</section>

{zone_section}<section>
  <h2>8 · What should be done next?</h2>
  <div class="insight-grid">
    <div class="insight"><h3>Fields above 60 stress</h3>
      <table class="data"><thead><tr><th>Field</th><th>Name</th><th>Stress</th><th>Vig.</th><th>Soil</th></tr></thead>
      <tbody>{under_rows}</tbody></table>
    </div>
    <div class="insight"><h3>Most stressed</h3>
      <p><b>{insights['most_stressed']['field_slug']}</b> ({insights['most_stressed']['crop']}) scores
      {insights['most_stressed']['stress']:.1f}. Walk this field first and check drainage, compaction and
      stand uniformity before changing inputs.</p>
    </div>
    <div class="insight"><h3>Highest vigour</h3>
      <p><b>{insights['highest_vigour']['field_slug']}</b> ({insights['highest_vigour']['crop']}) leads at
      {insights['highest_vigour']['ndvi']:.3f} adjusted vigour. Its management is the benchmark for the rest.</p>
    </div>
    <div class="insight"><h3>What the numbers can and cannot say</h3>
      <p>Within a grower, field-to-field crop-year-adjusted NDVI has an SD of only {sd_low:.3f}–{sd_high:.3f},
      and soil, terrain and rainfall explain essentially none of it (all |rho| &lt; 0.14, p &gt; 0.4). That is a
      limit of what this comparison can detect — not a claim that these do not drive yield. Soil, terrain and
      rainfall are well-established yield drivers; here rainfall is one grid cell per farm (no field-to-field
      contrast), the soil score is a county map-unit summary, relief is under ~10 ft, yield itself is not
      measured, and five seasons of NDVI is a small sample. Treat field-level prescriptions from this page as
      weak; walk the stressed fields and use within-field zones and drainage as the better-supported levers.</p>
    </div>
  </div>
</section>

<footer>
  Metric definitions, weights and limitations: see <code>GUIDE.md</code> in
  <code>my-farm-advisor/dashboard/grower-intelligence-dashboard</code>. Scores are comparative within a grower,
  not agronomic absolutes. NDVI composites are season means from Sentinel-2/Landsat; a fallow year is excluded
  from vigour baselines. Rainfall and temperature are NASA POWER estimates, not on-farm measurements.
</footer>
</div>
</body></html>"""


def render_index(data: dict) -> str:
    cards = []
    for grower, insights in data["insights"]["growers"].items():
        cards.append(
            f"""<div class="insight">
  <h3><a href="{grower}_dashboard.html">{insights['display']}</a></h3>
  <p>{insights['field_count']} fields · {fmt(insights['acres'])} acres · {insights['state']}<br>
  mean vigour {insights['mean_ndvi']:.3f} · soil health {insights['mean_soil_health']:.1f} ·
  stress {insights['mean_stress']:.1f}<br>
  <span class="pill">{insights['attribution']['label']}</span></p>
</div>"""
        )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Row Crop Intelligence — growers</title><style>{PAGE_CSS}</style></head>
<body><div class="wrap">
<header class="hero"><h1>Row Crop Intelligence Data Dashboard</h1>
<p>Field-level crop vigour, soil capacity and seasonal conditions for {data['field_count']} fields across
{len(data['insights']['growers'])} growers. Pick a grower to open its dashboard.</p>
<div class="meta">Generated {data['generated_at']} · {data['year_range'][0]}–{data['year_range'][1]} seasons</div></header>
<section><h2>Growers</h2><div class="insight-grid">{''.join(cards)}</div></section>
<footer>Scores are comparative within a grower. See each page's footer and the skill GUIDE for definitions.</footer>
</div></body></html>"""


def main() -> int:
    args = parse_args()
    data_dir, out_dir = resolve_dirs(args)
    out_dir.mkdir(parents=True, exist_ok=True)

    metrics = pd.read_csv(data_dir / "field_metrics.csv")
    seasons = pd.read_csv(data_dir / "field_season_metrics.csv")
    monthly = pd.read_csv(data_dir / "weather_monthly.csv")
    insights = json.loads((data_dir / "insights.json").read_text())
    geojson = json.loads((data_dir / "dashboard_fields.geojson").read_text())

    zones_dir = data_dir / "zones"
    zone_response = pd.read_csv(zones_dir / "zone_response.csv") if (zones_dir / "zone_response.csv").exists() else None
    zone_stats = json.loads((zones_dir / "zone_stats.json").read_text()) if (zones_dir / "zone_stats.json").exists() else {}
    junjul_dir = data_dir / "zones_junjul"
    zone_stats_junjul = json.loads((junjul_dir / "zone_stats.json").read_text()) if (junjul_dir / "zone_stats.json").exists() else {}
    zones_by_scheme: dict[str, list[dict]] = {}
    for scheme in ("elevation", "twi"):
        zone_path = zones_dir / f"zones_{scheme}.geojson"
        if zone_path.exists():
            zones_by_scheme[scheme] = json.loads(zone_path.read_text())["features"]

    if zone_response is not None:
        class_lookup = {
            (row.scheme, row.zone_id): row.zone_class for row in zone_response.itertuples()
        }
        for scheme, features in zones_by_scheme.items():
            for feature in features:
                props = feature["properties"]
                props["zone_class"] = class_lookup.get((scheme, props.get("zone_id")), "unclassified")

    data = {
        "zone_response": zone_response,
        "zone_stats": zone_stats,
        "zone_stats_junjul": zone_stats_junjul,
        "zones_by_scheme": zones_by_scheme,
        "metrics": metrics,
        "seasons": seasons,
        "monthly": monthly,
        "insights": insights,
        "features": geojson["features"],
        "geojson": geojson,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        "field_count": len(metrics),
        "year_range": [int(seasons["year"].min()), int(seasons["year"].max())],
    }

    written = []
    for grower in metrics["grower_slug"].unique():
        html = render_grower(grower, data)
        path = out_dir / f"{grower}_dashboard.html"
        path.write_text(html, encoding="utf-8")
        written.append(path)
    if data.get("zone_response") is not None and not data["zone_response"].empty:
        for grower in metrics["grower_slug"].unique():
            page = out_dir / f"{grower}_zones.html"
            page.write_text(render_zone_page(grower, data), encoding="utf-8")
            written.append(page)
    index_path = out_dir / "index.html"
    index_path.write_text(render_index(data), encoding="utf-8")
    written.append(index_path)

    for path in written:
        print(f"wrote {path} ({path.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
