"""Find the architectural drawing in a raster floor plan."""
from __future__ import annotations

import cv2
import numpy as np


def drawing_bounds(image: np.ndarray) -> tuple[int, int, int, int]:
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    dark = (gray < 70).astype(np.uint8)
    # Thick strokes are more likely to be walls than dimension lines or text.
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4))
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, kernel)
    count, _, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    min_extent = min(image.shape[:2]) * .12
    candidates = [s for s in stats[1:count] if max(s[2], s[3]) >= min_extent and s[4] >= 4000]
    if not candidates:
        return (0, 0, image.shape[1], image.shape[0])
    x0 = min(s[0] for s in candidates)
    y0 = min(s[1] for s in candidates)
    x1 = max(s[0] + s[2] for s in candidates)
    y1 = max(s[1] + s[3] for s in candidates)
    margin = max(4, int(min(image.shape[:2]) * .01))
    return (max(0, int(x0) - margin), max(0, int(y0) - margin),
            min(image.shape[1], int(x1) + margin), min(image.shape[0], int(y1) + margin))
