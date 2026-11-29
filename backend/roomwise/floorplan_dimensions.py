"""Associate dimension annotations with their drawing lines in image coordinates."""
from __future__ import annotations

import re

import cv2
import numpy as np


def dimension_evidence(image: np.ndarray, ocr_results: list) -> list[dict]:
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    edges = cv2.Canny(gray, 40, 120)
    found = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=max(20, min(width, height) // 25),
                            minLineLength=max(30, min(width, height) // 15), maxLineGap=4)
    lines = []
    for candidate in found if found is not None else []:
        x1, y1, x2, y2 = map(float, candidate.ravel())
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx >= 10 * max(dy, 1):
            lines.append(("x", min(x1, x2), max(x1, x2), (y1 + y2) / 2))
        elif dy >= 10 * max(dx, 1):
            lines.append(("y", min(y1, y2), max(y1, y2), (x1 + x2) / 2))

    evidence = []
    for box, text, confidence in ocr_results or []:
        text = str(text).strip()
        if not re.fullmatch(r"\d{3,5}", text) or float(confidence) < .65:
            continue
        value = int(text) / 1000
        if not .1 <= value <= 100:
            continue
        pts = np.asarray(box, dtype=float)
        center = pts.mean(axis=0)
        size = np.ptp(pts, axis=0)
        axis = "x" if size[0] > size[1] else "y"
        along, across = center if axis == "x" else center[::-1]
        nearby = [line for line in lines if line[0] == axis and line[1] <= along <= line[2]
                  and abs(line[3] - across) <= max(12, size.max() * 1.5)]
        if not nearby:
            continue
        # Dimension lines usually pass just below or beside their text.
        line = min(nearby, key=lambda item: (abs(item[3] - across), -(item[2] - item[1])))
        start, end = line[1], line[2]
        pixel_length = end - start
        if pixel_length <= 0:
            continue
        evidence.append({"axis": axis, "value": value, "text": text, "confidence": float(confidence),
                         "textCenter": center.tolist(), "line": [start, end, line[3]],
                         "pixelLength": pixel_length, "metersPerPixel": value / pixel_length})
    return evidence


def estimate_calibration(evidence: list[dict], tolerance: float = .06) -> dict:
    """Find a scale supported by multiple independent dimension labels."""
    result = {}
    for axis in ("x", "y"):
        samples = [e for e in evidence if e["axis"] == axis]
        if len(samples) < 2:
            continue
        groups = []
        for sample in samples:
            scale = sample["metersPerPixel"]
            group = [e for e in samples if abs(e["metersPerPixel"] / scale - 1) <= tolerance]
            groups.append(group)
        group = max(groups, key=lambda entries: (len(entries), sum(e["confidence"] for e in entries)))
        if len(group) < 2:
            continue
        scale = float(np.median([entry["metersPerPixel"] for entry in group]))
        result[axis] = {"metersPerPixel": scale, "evidence": group,
                        "maxRelativeError": max(abs(entry["metersPerPixel"] / scale - 1) for entry in group)}
    return result
