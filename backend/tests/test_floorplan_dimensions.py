import numpy as np
import cv2

from roomwise.floorplan_dimensions import dimension_evidence, estimate_calibration


def test_dimension_lines_are_matched_and_bad_scales_are_excluded():
    image = np.full((240, 400, 3), 255, np.uint8)
    cv2.line(image, (40, 25), (340, 25), (0, 0, 0), 1)
    cv2.line(image, (40, 205), (340, 205), (0, 0, 0), 1)
    observations = [
        ([[175, 5], [205, 5], [205, 19], [175, 19]], "6000", .95),
        ([[175, 185], [205, 185], [205, 199], [175, 199]], "6000", .9),
        ([[100, 5], [130, 5], [130, 19], [100, 19]], "2000", .9),
    ]
    result = estimate_calibration(dimension_evidence(image, observations))
    assert abs(result["x"]["metersPerPixel"] - .02) < .001
    assert [e["text"] for e in result["x"]["evidence"]] == ["6000", "6000"]
    assert "y" not in result


def test_single_dimension_does_not_claim_calibration():
    evidence = [{"axis": "x", "metersPerPixel": .02, "confidence": .9}]
    assert estimate_calibration(evidence) == {}
