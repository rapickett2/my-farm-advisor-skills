"""Score definitions for the Row Crop Intelligence dashboard.

Every weight and threshold used by the dashboard lives here so the GUIDE can
cite one source of truth. Scores are unitless 0-100 indices, higher = better
for ``soil_health_score`` and higher = worse for ``crop_stress_index`` and
``conservation_priority``.

Design notes
------------
* Soil sub-scores are linear ramps over ranges that bracket the values in this
  runtime's SSURGO data (delta soils: OM 0.5-3 %, AWC 1-4 in, pH 4.8-7.5,
  CEC 5-30 meq). Values outside a ramp are clipped, not extrapolated.
* ``crop_stress_index`` deliberately mixes a within-field term (variability)
  with a between-field term (residual against same-crop, same-year peers), so
  a uniformly poor field and a patchy field both score as stressed.
* Nothing here uses terrain as a driver: these fields are flat (median slope
  ~2 %), so slope/TWI enter only through the conservation-priority wetness
  term and are reported as weak discriminators in the narrative.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

# --- Soil health weights (must sum to 1.0) ---------------------------------
SOIL_WEIGHTS = {
    "organic_matter": 0.22,
    "available_water": 0.20,
    "ph_suitability": 0.16,
    "cec": 0.12,
    "drainage": 0.12,
    "texture_balance": 0.10,
    "erosion": 0.08,
}

# Linear ramps: (value_at_0, value_at_100). Values are clipped to [0, 100].
OM_RAMP = (0.75, 3.0)          # percent organic matter
AWC_RAMP = (1.0, 4.0)          # inches plant-available water in the profile
CEC_RAMP = (6.0, 25.0)         # meq/100 g
PH_OPTIMUM = 6.5
PH_PENALTY_PER_UNIT = 40.0     # 1.0 pH unit from optimum costs 40 points

DRAINAGE_SCORE = {
    "excessively drained": 80,
    "somewhat excessively drained": 80,
    "well drained": 100,
    "moderately well drained": 85,
    "somewhat poorly drained": 60,
    "poorly drained": 40,
    "very poorly drained": 25,
}

EROSION_SCORE = {"none": 100, "slight": 90, "moderate": 60, "severe": 20}

# --- Stress index weights (must sum to 1.0) --------------------------------
STRESS_WEIGHTS = {
    "within_field_cv": 0.40,
    "peer_residual": 0.40,
    "dry_spell": 0.20,
}

# --- Conservation priority weights (must sum to 1.0) ----------------------
CONSERVATION_WEIGHTS = {
    "soil_deficit": 0.50,
    "erosion": 0.30,
    "ponding": 0.20,
}

# A correlation weaker than this, or with fewer than 8 paired fields, is
# reported as "no clear field-level driver" rather than dressed up as a finding.
MIN_ABS_RHO = 0.30
MIN_PAIRED_FIELDS = 8


def _clip(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _ramp(value: float, span: tuple[float, float]) -> float:
    """Map ``value`` linearly onto 0-100 across ``span``, clipped at both ends."""
    low, high = span
    if high == low:
        return 50.0
    return _clip(100.0 * (value - low) / (high - low))


def _num(value) -> float | None:
    """Tolerant float conversion: missing/NA/blank becomes None, never nan."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def soil_sub_scores(soil: dict) -> dict[str, float | None]:
    """Return the seven soil sub-scores (0-100) for one field's SSURGO summary."""
    om = _num(soil.get("avg_om_pct"))
    awc = _num(soil.get("total_aws_inches"))
    ph = _num(soil.get("avg_ph"))
    cec = _num(soil.get("avg_cec"))
    clay = _num(soil.get("avg_clay_pct"))
    sand = _num(soil.get("avg_sand_pct"))
    drainage = str(soil.get("drainage_class") or "").strip().lower()
    erosion = str(soil.get("erosion_risk") or "").strip().lower()

    texture = None
    if clay is not None and sand is not None:
        # Loam window: 18-34 % clay with sand below 45 % scores best; distance
        # outside that window costs points on both axes.
        clay_penalty = abs(clay - 26.0) * 2.5
        sand_penalty = max(0.0, sand - 45.0) * 1.5
        texture = _clip(100.0 - clay_penalty - sand_penalty)

    return {
        "organic_matter": None if om is None else _ramp(om, OM_RAMP),
        "available_water": None if awc is None else _ramp(awc, AWC_RAMP),
        "ph_suitability": None if ph is None else _clip(100.0 - abs(ph - PH_OPTIMUM) * PH_PENALTY_PER_UNIT),
        "cec": None if cec is None else _ramp(cec, CEC_RAMP),
        "drainage": DRAINAGE_SCORE.get(drainage),
        "texture_balance": texture,
        "erosion": EROSION_SCORE.get(erosion),
    }


def soil_health_score(soil: dict) -> tuple[float | None, dict[str, float | None]]:
    """Weighted soil health score plus the sub-scores it was built from.

    Weights of missing components are redistributed proportionally, so a field
    with no erosion rating is not silently scored as if erosion were zero.
    """
    parts = soil_sub_scores(soil)
    available = {name: score for name, score in parts.items() if score is not None}
    if not available:
        return None, parts
    weight_total = sum(SOIL_WEIGHTS[name] for name in available)
    score = sum(SOIL_WEIGHTS[name] * value for name, value in available.items()) / weight_total
    return round(score, 1), parts


def _minmax(series: pd.Series) -> pd.Series:
    """Scale to 0-1; a flat series maps to 0.5 rather than dividing by zero."""
    numeric = pd.to_numeric(series, errors="coerce")
    low, high = numeric.min(), numeric.max()
    if pd.isna(low) or pd.isna(high) or high == low:
        return pd.Series(0.5, index=series.index)
    return (numeric - low) / (high - low)


def crop_stress_index(fields: pd.DataFrame) -> pd.Series:
    """0-100 stress index (higher = more stressed) within one grower.

    Requires ``ndvi_cv_mean``, ``peer_rank`` (0-1 percentile of NDVI against the
    same grower/crop/year) and ``dry_spell_days``. The peer term is    a rank, not
    a magnitude: between-field NDVI residuals here have a median absolute value
    of about 0.011, and min-max scaling those would turn sensor noise into a
    ranking.

    Components are scaled inside the grower, so the index ranks fields rather
    than scoring them against an absolute agronomic standard.
    """
    cv_term = _minmax(fields["ndvi_cv_mean"])
    peer = pd.to_numeric(fields["peer_rank"], errors="coerce").fillna(0.5)
    peer_term = 1.0 - peer  # low percentile = weaker than peers = more stress
    dry_term = _minmax(fields["dry_spell_days"])
    combined = (
        STRESS_WEIGHTS["within_field_cv"] * cv_term
        + STRESS_WEIGHTS["peer_residual"] * peer_term
        + STRESS_WEIGHTS["dry_spell"] * dry_term
    )
    return (100 * combined).round(1)


def conservation_priority(fields: pd.DataFrame) -> pd.Series:
    """0-100 priority for conservation attention (higher = act sooner).

    Combines soil-health deficit, erosion rating and the share of the field the
    terrain model flags as ponding-prone.
    """
    soil_deficit = 100 - pd.to_numeric(fields["soil_health_score"], errors="coerce")
    erosion_map = {"none": 0.0, "slight": 10.0, "moderate": 50.0, "severe": 100.0}
    erosion = fields["erosion_risk"].astype(str).str.lower().map(erosion_map).fillna(25.0)
    ponding = _minmax(fields["ponding_risk_pct"])
    combined = (
        CONSERVATION_WEIGHTS["soil_deficit"] * (soil_deficit.fillna(soil_deficit.median()) / 100.0)
        + CONSERVATION_WEIGHTS["erosion"] * (erosion / 100.0)
        + CONSERVATION_WEIGHTS["ponding"] * ponding
    )
    return (100 * combined).round(1)


def spearman(x: pd.Series, y: pd.Series) -> tuple[float | None, int]:
    """Spearman rho with pairwise-complete rows; returns (rho, n)."""
    frame = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    n = len(frame)
    if n < 4 or frame["x"].nunique() < 3 or frame["y"].nunique() < 3:
        return None, n
    return float(frame["x"].rank().corr(frame["y"].rank())), n


def spearman_p(rho: float | None, n: int) -> float | None:
    """Two-sided p-value for Spearman rho via the Fisher z approximation."""
    if rho is None or n < 4:
        return None
    rho = max(-0.999999, min(0.999999, rho))
    z = abs(rho) * math.sqrt(n - 1)
    return round(math.erfc(z / math.sqrt(2)), 4)


def pooled_within_grower(fields: pd.DataFrame, x: str, y: str) -> dict:
    """Correlate two columns after centring each within its grower.

    Per-grower n is 10, which needs |rho| ~ 0.56 for significance. Centring
    removes the grower (state/soil-region) offset and pools the 30 fields, so a
    consistent within-farm relationship can be detected even when no single
    grower clears the bar alone.
    """
    frame = pd.DataFrame(
        {
            "grower": fields["grower_slug"],
            "x": pd.to_numeric(fields[x], errors="coerce"),
            "y": pd.to_numeric(fields[y], errors="coerce"),
        }
    ).dropna()
    if frame["x"].nunique() < 3 or frame["y"].nunique() < 3:
        return {"rho": None, "n": int(len(frame)), "p": None}
    frame["x_centred"] = frame["x"] - frame.groupby("grower")["x"].transform("median")
    frame["y_centred"] = frame["y"] - frame.groupby("grower")["y"].transform("median")
    rho, n = spearman(frame["x_centred"], frame["y_centred"])
    return {"rho": rho, "n": n, "p": spearman_p(rho, n)}


def attribution(fields: pd.DataFrame) -> dict:
    """Decide whether vigour tracks soil capacity, seasonal water, or neither.

    Compares crop-year-adjusted vigour (``ndvi_adjusted``) against soil health
    and two water measures. The expected signs differ by driver: better soil and
    more rain should raise vigour, more dry-spell days should lower it. A
    coefficient that clears the threshold with the *opposite* sign is reported
    as an inverse relationship rather than relabelled as a driver, because that
    usually means the metric is missing whatever actually limits the field.

    Returns "no clear field-level driver" when nothing clears MIN_ABS_RHO or when a driver
    has no variance across the grower's fields.
    """
    series = {
        "soil": fields["soil_health_score"],
        "rainfall": fields["precip_mean_in"],
        "dry_spells": fields["dry_spell_days"],
    }
    constant = [name for name, values in series.items() if pd.to_numeric(values, errors="coerce").nunique() < 3]
    drivers = {name: spearman(fields["ndvi_adjusted"], values) for name, values in series.items()}
    notes = [
        f"{name.replace('_', ' ')} is identical across this grower's fields (NASA POWER resolves one "
        "grid cell), so it cannot explain differences between them."
        for name in constant
    ]

    expected_sign = {"soil": 1, "rainfall": 1, "dry_spells": -1}
    usable = {name: rho for name, (rho, n) in drivers.items() if rho is not None and n >= MIN_PAIRED_FIELDS}
    payload = {
        "rhos": {name: rho for name, (rho, _n) in drivers.items()},
        "n": {name: n for name, (_rho, n) in drivers.items()},
        "notes": notes,
    }
    if not usable:
        return {**payload, "label": "no clear field-level driver", "detail": "Field-level inputs do not vary enough inside this grower to test a driver; this is a detection limit, not evidence that they do not matter."}

    best = max(usable, key=lambda name: abs(usable[name]))
    rho = usable[best]
    if abs(rho) < MIN_ABS_RHO:
        return {
            **payload,
            "label": "no clear field-level driver",
            "detail": "Vigour does not track the soil score or seasonal water strongly enough to name a driver at field level in this sample; this is a detection limit, not evidence that soil, terrain or rainfall do not drive yield.",
        }
    if rho * expected_sign[best] > 0:
        labels = {
            "soil": ("soil-limited", "Fields with higher soil health scores carry higher vigour."),
            "rainfall": ("water-limited", "Fields with more season rainfall carry higher vigour."),
            "dry_spells": ("water-limited (dry)", "Fields with more dry-spell days carry lower vigour."),
        }
        label, detail = labels[best]
    else:
        detail = {
            "soil": "Vigour is higher where the soil score is lower, so the score is not capturing what limits these fields.",
            "rainfall": "Vigour is higher where season rainfall is lower, which points away from water as the limit.",
            "dry_spells": "Vigour is higher on fields with more dry-spell days, which does not fit a water limit.",
        }[best]
        label = f"inverse to {best.replace('_', ' ')}"
    return {**payload, "label": label, "detail": detail}


def ndvi_stats(array: np.ndarray, inside: np.ndarray) -> dict:
    """Summarise a masked NDVI composite inside one field polygon."""
    values = np.asarray(array, dtype="float64").copy()
    values[~np.isfinite(values)] = np.nan
    values[~inside] = np.nan
    flat = values[np.isfinite(values)]
    if flat.size == 0:
        return {"ndvi_mean": None, "ndvi_p95": None, "ndvi_cv": None, "ndvi_valid_px": 0}
    mean = float(flat.mean())
    return {
        "ndvi_mean": round(mean, 4),
        "ndvi_p95": round(float(np.percentile(flat, 95)), 4),
        "ndvi_cv": round(float(flat.std() / mean), 4) if mean else None,
        "ndvi_valid_px": int(flat.size),
    }
