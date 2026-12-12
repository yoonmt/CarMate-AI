"""Filter existing automatic proposals by geometry, leaving ROI processing unchanged."""
from detector_2d import connected_regions


def compact_regions(image):
    kept = []
    for box in connected_regions(image):
        x, y, right, bottom = box
        width, height = right-x, bottom-y
        if not .5 <= width/height <= 2.6:
            continue
        if any(_iou(box, prior) >= .45 for prior in kept):
            continue
        kept.append(box)
    return kept


def _iou(a, b):
    overlap = max(0, min(a[2],b[2])-max(a[0],b[0])) * max(0,min(a[3],b[3])-max(a[1],b[1]))
    area_a = (a[2]-a[0])*(a[3]-a[1])
    area_b = (b[2]-b[0])*(b[3]-b[1])
    return overlap/(area_a+area_b-overlap)
