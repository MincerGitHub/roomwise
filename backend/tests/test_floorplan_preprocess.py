import numpy as np
import cv2

from roomwise.floorplan_preprocess import drawing_bounds


def test_drawing_bounds_ignores_dimension_lines():
    image = np.full((300, 400, 3), 255, np.uint8)
    cv2.rectangle(image, (80, 70), (320, 250), (0, 0, 0), 8)
    cv2.line(image, (20, 20), (380, 20), (0, 0, 0), 1)
    x0, y0, x1, y1 = drawing_bounds(image)
    assert x0 <= 80 and y0 <= 70 and x1 >= 320 and y1 >= 250
    assert y0 > 0
