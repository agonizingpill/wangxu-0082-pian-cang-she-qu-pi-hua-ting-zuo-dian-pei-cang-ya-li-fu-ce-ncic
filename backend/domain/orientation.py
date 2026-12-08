"""Orientation-invariant adjudication for the 180-degree paired bench retest.

The six fixed bench probes are ordered row by row (front row to back row,
left to right).  Rotating the cushion a full 180 degrees on the same bench
moves every probe position ``i`` to the antipodal position ``5 - i``, so the
recorded six-vector is reversed::

    ROTATE_180_PERM = (5, 4, 3, 2, 1, 0)

The two shifts submit the same physical pad in the two orientations
(``A`` = 0 degree original framing, ``B`` = 180 degree side-swapped framing).
Every B map is canonicalised back into the A frame before the pair is judged,
so the final sign-loan conclusion is a pure function of the unordered pair:
submission order, arrival order and which shift submitted which side cannot
change it.
"""
from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Mapping, Sequence

import numpy as np

ORIENTATION_A = "A"
ORIENTATION_B = "B"
ORIENTATIONS = (ORIENTATION_A, ORIENTATION_B)
LOAD_STATES = ("empty", "loaded")

#: Index permutation for a 180 degree rotation of the six-probe layout.
ROTATE_180_PERM: tuple[int, ...] = (5, 4, 3, 2, 1, 0)

#: Three left/right probe pairs in the row-major ordering (even = left).
LEFT_INDICES = (0, 2, 4)
RIGHT_INDICES = (1, 3, 5)
#: Alternate column grouping for the 2 x 3 reading of the same layout.
LEFT_COL_INDICES = (0, 3)
RIGHT_COL_INDICES = (2, 5)

_ORIENTATION_ALIASES: dict[str, str] = {
    "A": ORIENTATION_A, "0": ORIENTATION_A, "00": ORIENTATION_A,
    "0DEG": ORIENTATION_A, "0DEGREES": ORIENTATION_A,
    "0°": ORIENTATION_A, "0度": ORIENTATION_A, "零度": ORIENTATION_A,
    "ORIGINAL": ORIENTATION_A, "UNROTATED": ORIENTATION_A,
    "INITIAL": ORIENTATION_A, "SAME": ORIENTATION_A, "FRONT": ORIENTATION_A,
    "LEFT": ORIENTATION_A, "L": ORIENTATION_A, "左": ORIENTATION_A, "左侧": ORIENTATION_A,
    "原位": ORIENTATION_A, "原朝向": ORIENTATION_A, "正向": ORIENTATION_A,
    "B": ORIENTATION_B, "180": ORIENTATION_B, "180DEG": ORIENTATION_B,
    "180DEGREES": ORIENTATION_B, "180°": ORIENTATION_B, "180度": ORIENTATION_B,
    "一百八十度": ORIENTATION_B, "ROTATED": ORIENTATION_B,
    "SWAP": ORIENTATION_B, "SWAPPED": ORIENTATION_B, "EXCHANGE": ORIENTATION_B,
    "EXCHANGED": ORIENTATION_B, "RIGHT": ORIENTATION_B, "R": ORIENTATION_B,
    "BACK": ORIENTATION_B, "REVERSED": ORIENTATION_B, "MIRRORED": ORIENTATION_B,
    "右": ORIENTATION_B, "右侧": ORIENTATION_B, "换边": ORIENTATION_B,
    "对调": ORIENTATION_B, "换边对调": ORIENTATION_B, "旋转": ORIENTATION_B,
    "反向": ORIENTATION_B, "调转": ORIENTATION_B,
}


def normalize_orientation(value: Any = None, rotation_deg: Any = None,
                          side: Any = None) -> str:
    """Resolve any client orientation spelling to the canonical ``A``/``B``."""
    if rotation_deg is not None:
        try:
            degrees = int(rotation_deg)
        except (TypeError, ValueError):
            raise ValueError("rotation_deg must be 0 or 180") from None
        if degrees == 0:
            return ORIENTATION_A
        if degrees == 180:
            return ORIENTATION_B
        raise ValueError("rotation_deg must be 0 or 180")
    for candidate in (value, side):
        if candidate is None:
            continue
        text = str(candidate).strip().upper().replace(" ", "")
        if not text:
            continue
        if text in _ORIENTATION_ALIASES:
            return _ORIENTATION_ALIASES[text]
        if "180" in text or "换边" in text or "对调" in text or text.endswith("B"):
            return ORIENTATION_B
        if text.endswith("A") or "原位" in text:
            return ORIENTATION_A
        raise ValueError(f"Unknown orientation: {candidate!r}")
    return ORIENTATION_A


def rotate_180(points: Sequence[float]) -> list[float]:
    """Apply the bench 180 degree permutation to a six-point reading."""
    values = [float(x) for x in points]
    if len(values) != 6:
        raise ValueError("Exactly six meter points are required")
    return [values[i] for i in ROTATE_180_PERM]


def canonicalize(points: Sequence[float], orientation: str) -> list[float]:
    """Bring an orientation reading back into the canonical A frame."""
    if orientation == ORIENTATION_A:
        return [float(x) for x in points]
    if orientation == ORIENTATION_B:
        return rotate_180(points)
    raise ValueError(f"Unknown orientation {orientation!r}")


def side_bias(points: Sequence[float]) -> float:
    """Left-minus-right pressure index from the three probe pairs."""
    values = [float(x) for x in points]
    left = sum(values[i] for i in LEFT_INDICES) / len(LEFT_INDICES)
    right = sum(values[i] for i in RIGHT_INDICES) / len(RIGHT_INDICES)
    return round(left - right, 6)


def column_bias(points: Sequence[float]) -> float:
    """Alternate two-column left-minus-right index (2 x 3 layout)."""
    values = [float(x) for x in points]
    left = sum(values[i] for i in LEFT_COL_INDICES) / len(LEFT_COL_INDICES)
    right = sum(values[i] for i in RIGHT_COL_INDICES) / len(RIGHT_COL_INDICES)
    return round(left - right, 6)


def digest(payload: Mapping[str, Any]) -> str:
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                              default=str).encode()).hexdigest()


def _check(code: str, passed: bool, *, value: Any = None, limit: Any = None,
           message: str = "", blocking: bool = True) -> dict[str, Any]:
    return {"code": code, "passed": bool(passed), "blocking": blocking,
            "value": value, "limit": limit, "message": message}


def reference_bias_limits(reference_bias: Mapping[str, Sequence[float]]) -> dict[str, float]:
    """Derive orientation-invariant bias limits from calibration maps.

    The limit hugs the widest calibration side-bias with a safety margin so
    in-distribution maps (including the noisiest calibration probes) pass,
    while a genuine one-sided defect is still rejected.
    """
    limits: dict[str, float] = {}
    for state in LOAD_STATES:
        samples = np.abs(np.asarray(reference_bias.get(state, ()), dtype=float))
        if samples.size == 0:
            limits[state] = 8.0
            continue
        widest = float(samples.max())
        limits[state] = round(max(2.0, widest * 1.2 + 1.0), 3)
    return limits


def evaluate_pair(
    slots: Mapping[tuple[str, str], Mapping[str, Any]],
    reference_bias: Mapping[str, Sequence[float]] | None = None,
    model_scores: Mapping[str, Mapping[str, float]] | None = None,
) -> dict[str, Any]:
    """Adjudicate one complete A/B x empty/loaded pair.

    ``slots`` is keyed by ``(orientation, load_state)`` and each value must
    contain ``meter_points``, ``brackets_latched`` and ``level_delta_mm``.
    The result is order independent: it only reads the unordered slot set and
    always canonicalises B into the A frame before combining.
    """
    reference_bias = reference_bias or {}
    model_scores = model_scores or {}
    bias_limits = reference_bias_limits(reference_bias)
    checks: list[dict[str, Any]] = []
    two_readings: list[dict[str, Any]] = []
    slot_readings: list[dict[str, Any]] = []
    combined: dict[str, list[float]] = {}

    for orientation in ORIENTATIONS:
        orientation_entry: dict[str, Any] = {
            "orientation": orientation,
            "orientation_label": "0° 原位" if orientation == "A" else "180° 换边",
            "raw_bias_empty": None, "raw_bias_loaded": None,
            "canonical_bias_empty": None, "canonical_bias_loaded": None,
            "points_empty": None, "points_loaded": None,
        }
        for state in LOAD_STATES:
            slot = slots.get((orientation, state))
            if slot is None:
                continue
            points = [float(x) for x in slot["meter_points"]]
            canonical = canonicalize(points, orientation)
            raw_bias = side_bias(points)
            canon_bias = side_bias(canonical)
            orientation_entry[f"raw_bias_{state}"] = raw_bias
            orientation_entry[f"canonical_bias_{state}"] = canon_bias
            orientation_entry[f"points_{state}"] = points
            slot_readings.append({
                "orientation": orientation, "load_state": state,
                "meter_points": points, "canonical_points": canonical,
                "raw_bias": raw_bias, "canonical_bias": canon_bias,
                "column_bias": column_bias(points),
                "brackets_latched": bool(slot.get("brackets_latched")),
                "level_delta_mm": slot.get("level_delta_mm"),
                "tray_ref": slot.get("tray_ref"),
                "submitted_by": slot.get("submitted_by"),
                "submitted_at": slot.get("submitted_at"),
            })
            witness_ok = bool(slot.get("brackets_latched")) and \
                abs(int(slot.get("level_delta_mm", 999))) <= 3
            checks.append(_check(
                f"witness_{orientation}_{state}", witness_ok,
                value={"brackets_latched": bool(slot.get("brackets_latched")),
                       "level_delta_mm": slot.get("level_delta_mm")},
                limit={"brackets_latched": True, "max_abs_level_delta_mm": 3},
                message="扣合与台面偏移见证合格" if witness_ok
                else "扣件未扣合或台面偏移超过 ±3 mm"))
        two_readings.append(orientation_entry)

    for state in LOAD_STATES:
        a = slots.get((ORIENTATION_A, state))
        b = slots.get((ORIENTATION_B, state))
        if a is None or b is None:
            continue
        qa = canonicalize(a["meter_points"], ORIENTATION_A)
        qb = canonicalize(b["meter_points"], ORIENTATION_B)
        m = [(x + y) / 2.0 for x, y in zip(qa, qb, strict=True)]
        combined[state] = [round(x, 6) for x in m]

        rmse = float(np.sqrt(np.mean(np.square(np.asarray(qa) - np.asarray(qb)))))
        bias_gap = abs(side_bias(qa) - side_bias(qb))
        scale = float(np.mean(np.abs(m))) or 1.0
        rmse_limit = round(max(3.0 if state == "empty" else 4.0, 0.10 * scale), 3)
        aligned = rmse <= rmse_limit and bias_gap <= 1.5
        checks.append(_check(
            f"orientation_pair_{state}", aligned,
            value={"canonical_rmse": round(rmse, 4), "bias_gap": round(bias_gap, 4)},
            limit={"rmse_max": rmse_limit, "bias_gap_max": 1.5},
            message="两个朝向归一到同一台架坐标后读数一致" if aligned
            else "两个朝向归一后仍不一致，换边图可能未按 180° 记录"))

        bias_value = abs(side_bias(m))
        bias_limit = bias_limits[state]
        checks.append(_check(
            f"side_bias_{state}", bias_value <= bias_limit,
            value=round(bias_value, 4), limit=bias_limit,
            message="成对归一后的左右偏压在参考分布内" if bias_value <= bias_limit
            else "成对归一后仍存在超出参考分布的单侧偏压"))

        score = model_scores.get(state)
        if score is not None:
            residual = float(score["residual"])
            threshold = float(score["threshold"])
            # The KernelPCA projection is recorded as supporting evidence and
            # mirrored to pressure_fits for the legacy loan review; the paired
            # sign-loan verdict itself is decided by the orientation-invariant
            # deterministic gates so a non-invariant model cannot flip the
            # conclusion between the two bench orientations.
            checks.append(_check(
                f"kernel_reconstruction_{state}", residual <= threshold,
                value=round(residual, 6), limit=round(threshold, 6), blocking=False,
                message="核重建残差（留证，供原配案复核）" if residual <= threshold
                else "核重建残差偏高（留证；成对偏压门仍为签借依据）"))
        else:
            checks.append(_check(
                f"kernel_reconstruction_{state}", True,
                value=None, limit=None, blocking=False,
                message="同 profile 校准图不足 12 组，模型投影跳过，以偏压与见证门为准"))

    blocking_failed = [c for c in checks if c["blocking"] and c["passed"] is False]
    complete = all((o, s) in slots for o in ORIENTATIONS for s in LOAD_STATES)
    verdict = "pass" if complete and not blocking_failed else "fail"
    if not complete:
        verdict = "collecting"
    summary = {
        "pass": "两个朝向的空载与带载读数经 180° 归一后成对一致，"
                "见证、换边一致性与左右偏压门均通过，两个朝向结论相同，可签借",
        "fail": "成对复测存在未通过的见证、换边一致性或偏压门，两个朝向统一不予签借",
        "collecting": "两个朝向或空载/带载读数尚未齐套",
    }[verdict]
    return {
        "verdict": verdict,
        "summary": summary,
        "checks": checks,
        "two_readings": two_readings,
        "slot_readings": slot_readings,
        "combined_points": combined,
        "orientation_convention": {
            "A": "0deg", "B": "180deg",
            "rotation_permutation": list(ROTATE_180_PERM),
            "left_indices": list(LEFT_INDICES),
            "right_indices": list(RIGHT_INDICES),
        },
    }
