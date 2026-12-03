"""Use strong orthogonal drawing strokes to constrain a model's room mask.

This path is deliberately gated to clean, high-contrast architectural plans.
It never treats all white pixels as interior and never closes a free-standing
partition unless a collinear wall or a perpendicular junction supports a gap.
"""
import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon

from .plan_net.vectorize.geometry import FloorPlanGeometry, Opening, Room, Wall
from .plan_net.vectorize.vectorizer import _Seg, _close_junctions, _merge_collinear, orthogonalize


def _line(segment):
    return LineString([(segment.x1, segment.y1), (segment.x2, segment.y2)])


def _window_lines(gray, segment):
    horizontal = segment.horizontal
    along = (segment.x1, segment.x2) if horizontal else (segment.y1, segment.y2)
    center = segment.y1 if horizontal else segment.x1
    lo, hi = int(along[0]+3), int(along[1]-3)
    a, b = max(0, int(center-segment.t/2)-1), int(center+segment.t/2)+2
    band = gray[a:b, lo:hi] if horizontal else gray[lo:hi, a:b].T
    if not band.size or band.shape[1] < 10:
        return False
    rows = np.mean(band < 170, axis=1) > .65
    runs = np.flatnonzero(rows & ~np.r_[False, rows[:-1]])
    return len(runs) >= 2 and runs[-1]-runs[0] >= max(3, segment.t*.25)


def _door_symbol(gray, segment, origin):
    """Thin swing arcs off the wall distinguish a door from an open passage."""
    ox, oy = origin
    lo, hi = (segment.x1+ox, segment.x2+ox) if segment.horizontal else (segment.y1+oy, segment.y2+oy)
    center = segment.y1+oy if segment.horizontal else segment.x1+ox
    along_lo, along_hi = int(lo+(hi-lo)*.2), int(hi-(hi-lo)*.2)
    for sign in (-1, 1):
        across = sorted([center+sign*(segment.t/2+5), center+sign*(hi-lo)*1.15])
        a, b = max(0, int(across[0])), min(gray.shape[0 if segment.horizontal else 1], int(across[1]))
        band = gray[a:b, along_lo:along_hi] if segment.horizontal else gray[along_lo:along_hi, a:b].T
        if band.size < 30:
            continue
        dark = (band < 170).astype(np.uint8)
        # Opening symbols are thin curved/straight strokes, rather than a
        # neighboring thick wall or a filled furniture symbol.
        thick = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        thin = dark & (1-cv2.dilate(thick, np.ones((3, 3), np.uint8)))
        if thin.mean() > .006 and np.count_nonzero(np.any(thin, axis=0)) >= (along_hi-along_lo)*.45:
            return True
    return False


def stroke_geometry(image, room_mask, *, full_image=None, crop_origin=(0, 0)):
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    minimum = min(height, width)
    binary = (gray < 100).astype(np.uint8)
    context = cv2.cvtColor(full_image, cv2.COLOR_RGB2GRAY) if full_image is not None else gray
    length = max(25, int(minimum*.07))
    thickness = max(2, round(minimum*.004))
    segments, strong = [], np.zeros_like(binary)
    for horizontal in (True, False):
        kernel = (length, thickness) if horizontal else (thickness, length)
        opened = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, kernel))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(opened, 8)
        for index, (x, y, w, h, area) in enumerate(stats[1:], 1):
            along, across = (w, h) if horizontal else (h, w)
            if along < across*1.8 or across > minimum*.10 or area < length*thickness:
                continue
            strong[labels == index] = 1
            segments.append(_Seg(float(x), float(y+(h-1)/2), float(x+w-1), float(y+(h-1)/2), float(h))
                            if horizontal else _Seg(float(x+(w-1)/2), float(y), float(x+(w-1)/2), float(y+h-1), float(w)))
    if len(segments) < 4 or strong.mean() < .025:
        return None
    # Strong strokes must largely agree with the network's structural region.
    network = cv2.dilate((room_mask == 1).astype(np.uint8), np.ones((7, 7), np.uint8))
    agreement = float(np.count_nonzero(strong & network)/max(1, strong.sum()))
    if agreement < .50:
        return None
    median = float(np.median([segment.t for segment in segments]))
    segments = _close_junctions(segments, max(6., median*1.2))
    gaps = []
    for horizontal in (True, False):
        parallel = [s for s in segments if s.horizontal == horizontal]
        perpendicular = [s for s in segments if s.horizontal != horizontal]
        for segment in parallel:
            fixed = segment.y1 if horizontal else segment.x1
            start, end = (segment.x1, segment.x2) if horizontal else (segment.y1, segment.y2)
            spans = []
            for other in parallel:
                other_fixed = other.y1 if horizontal else other.x1
                a, b = (other.x1, other.x2) if horizontal else (other.y1, other.y2)
                if other is not segment and abs(fixed-other_fixed) <= max(3., min(segment.t, other.t)*.35):
                    if a > end:
                        spans.append((end, a, False))
            # A door can start directly at a perpendicular wall junction.
            for other in perpendicular:
                crossing = other.x1 if horizontal else other.y1
                lo, hi = (other.y1, other.y2) if horizontal else (other.x1, other.x2)
                if lo-3 <= fixed <= hi+3:
                    if crossing < start:
                        spans.append((crossing, start, True))
                    elif crossing > end:
                        spans.append((end, crossing, True))
            for a, b, junction in spans:
                gap = b-a
                if not max(8., median*.45) <= gap <= minimum*(.18 if junction else .30):
                    continue
                candidate = _Seg(a, fixed, b, fixed, segment.t) if horizontal else _Seg(fixed, a, fixed, b, segment.t)
                if not (_door_symbol(context, candidate, crop_origin) or _window_lines(gray, candidate)):
                    continue
                # Do not bridge over another existing piece of the same wall.
                if any(_line(candidate).intersection(_line(other)).length > 2 for other in parallel):
                    continue
                if any(_line(candidate).hausdorff_distance(_line(other)) < 4 for other in gaps):
                    continue
                gaps.append(candidate)
    # Rasterize supported wall axes and their actual opening spans to separate
    # interior from the exterior flood fill, preserving the plan's silhouette.
    barrier = np.zeros_like(binary)
    for segment in [*segments, *gaps]:
        cv2.line(barrier, (round(segment.x1), round(segment.y1)), (round(segment.x2), round(segment.y2)), 1, max(2, round(segment.t)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(1-barrier, 4)
    regions = []
    for index, (x, y, w, h, area) in enumerate(stats[1:], 1):
        if x == 0 or y == 0 or x+w >= width or y+h >= height or area < max(300, height*width*.004):
            continue
        pixels = labels == index
        supported = float(np.mean(room_mask[pixels] == 2))
        if supported < .55:
            continue
        contours, _ = cv2.findContours(pixels.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contour = max(contours, key=cv2.contourArea)
        poly = cv2.approxPolyDP(contour, max(1., median*.12), True).reshape(-1, 2)
        poly = orthogonalize(poly, 12)
        shape = Polygon(poly)
        if len(poly) >= 4 and shape.is_valid:
            regions.append((pixels, shape, float(area)))
    if not regions or sum(area for _, _, area in regions) < height*width*.12:
        return None
    rooms = [Room(index, "room", list(poly.exterior.coords[:-1]), [], area, None,
                  (float(poly.centroid.x), float(poly.centroid.y))) for index, (_, poly, area) in enumerate(regions)]
    # Only keep strokes which form the boundary of an actual interior region;
    # text and sanitary symbols cannot become floating walls in the room.
    all_segments = _merge_collinear([*segments, *gaps], max(2., median*.15), 2.)
    all_segments = _close_junctions(all_segments, max(6., median*1.2))
    kept = [s for s in all_segments if any(_line(s).intersection(poly.boundary.buffer(s.t*.65+3)).length >= min(s.length*.35, length)
                                         for _, poly, _ in regions)]
    walls = [Wall(index, (s.x1, s.y1), (s.x2, s.y2), s.t) for index, s in enumerate(kept)]
    openings = []
    for gap in gaps:
        line = _line(gap)
        host = min((wall for wall in walls if abs((wall.p2[0]-wall.p1[0])*(gap.y2-gap.y1)-(wall.p2[1]-wall.p1[1])*(gap.x2-gap.x1)) < 1e-3),
                   key=lambda wall: LineString([wall.p1, wall.p2]).distance(line.centroid), default=None)
        if host is None or LineString([host.p1, host.p2]).distance(line.centroid) > 4:
            continue
        cx, cy = line.centroid.x, line.centroid.y
        nx, ny = (0., 1.) if gap.horizontal else (1., 0.)
        sides = sum(any(poly.buffer(1).covers(Point(cx+sign*nx*(gap.t/2+5), cy+sign*ny*(gap.t/2+5))) for _, poly, _ in regions) for sign in (-1, 1))
        if not sides:
            continue
        kind = "window" if sides == 1 and _window_lines(gray, gap) and not _door_symbol(context, gap, crop_origin) else "door"
        polygon = list(line.buffer(gap.t/2, cap_style=2).exterior.coords[:-1])
        openings.append(Opening(len(openings), kind, polygon, (cx, cy), gap.length, gap.t,
                                0. if gap.horizontal else 90., host.id))
    return FloorPlanGeometry(width=width, height=height, rooms=rooms, walls=walls, openings=openings,
                             meta={"wall_thickness_px": median, "strokeAgreement": round(agreement, 3),
                                   "geometryRefinement": "source_supported_orthogonal_strokes"})
