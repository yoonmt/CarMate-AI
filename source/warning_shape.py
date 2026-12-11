"""Local normalized-shape and gradient matching with explicit negative references."""
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from warning_vlm import load_json
from warning_glyphs import LABELS, NEGATIVES, glyph
from warning_meanings import SYMBOLS
from detector_2d import color_with_neutral

AUTO_LABELS = frozenset(LABELS)
SIZE = 40
RING_CENTRE = np.s_[13:28,10:30]


def foreground_shape(image):
    rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    peak = rgb.max(axis=2)
    cutoff = max(74, int(np.percentile(peak, 99) * .47))
    foreground = (peak >= cutoff) & ((peak - rgb.min(axis=2)) > 30)
    if foreground.sum() < 16:
        # Also handle high-contrast white letter/schematic variants.
        foreground = (peak > 155) & (rgb.min(axis=2) > 125) & (peak >= cutoff)
    components, _ = ndimage.label(foreground)
    sizes = np.bincount(components.ravel())
    sizes[0] = 0
    foreground &= sizes[components] >= max(3, sizes.max() * .025)
    ys, xs = np.nonzero(foreground)
    if len(xs) < 16:
        return None
    patch = Image.fromarray(foreground[ys.min():ys.max()+1, xs.min():xs.max()+1].astype("uint8") * 255)
    patch.thumbnail((SIZE-4, SIZE-4), Image.Resampling.LANCZOS)
    # thumbnail does not enlarge small symbols. Normalize their scale as well.
    if max(patch.size) < SIZE-4:
        scale = (SIZE-4) / max(patch.size)
        patch = patch.resize(tuple(max(1, round(n*scale)) for n in patch.size), Image.Resampling.BILINEAR)
    canvas = Image.new("L", (SIZE, SIZE))
    canvas.paste(patch, tuple((SIZE-n)//2 for n in patch.size))
    soft = ndimage.gaussian_filter(np.asarray(canvas, dtype=np.float32) / 255, .9)
    return soft / max(np.linalg.norm(soft), 1e-8)


def gradient_histogram(shape):
    """Small spatial HOG grid derived from the existing CarMate pilot."""
    dy, dx = np.gradient(shape)
    bins = ((np.arctan2(dy, dx) % np.pi) * (8/np.pi)).astype(int).clip(0,7)
    strength = np.hypot(dx, dy)
    cells = []
    for y in range(0,SIZE,10):
        for x in range(0,SIZE,10):
            cell = np.s_[y:y+10,x:x+10]
            cells.extend(np.bincount(bins[cell].ravel(), weights=strength[cell].ravel(), minlength=8))
    vector = np.array(cells, dtype=np.float32)
    return vector / max(np.linalg.norm(vector), 1e-8)


class ShapeMatcher:
    # These records are for vision only; resolving official evidence remains separate.
    visual_labels = {key: {"name":SYMBOLS[key][0], "manual_colors":[], "visual_features":"symbol shape"}
                     for key in ("AIRBAG","COOLANT","EPS","ESC","SEATBELT")}
    def __init__(self, data=None, threshold=.64, margin=.045):
        data = data or Path(__file__).with_name("data")
        self.threshold = threshold
        self.margin = margin
        self.templates = {}
        for label in (*LABELS,*NEGATIVES):
            self.templates[label] = [foreground_shape(glyph(label, variant)) for variant in range(6)]
        for label in ("ENGINE","OIL"):
            self.templates[label].extend(foreground_shape(glyph(label, variant)) for variant in range(16,22))
        for row in load_json(data/"image_manifest.json")["images"]:
            if row["split"] == "support":
                with Image.open(data/row["file"]) as image:
                    self.templates[row["labels"][0]["id"]].append(foreground_shape(image))
        self.templates = {
            key: (np.stack(shapes), np.stack([gradient_histogram(shape) for shape in shapes]))
            for key, shapes in self.templates.items()
        }

    def rank(self, image, shape=None):
        if shape is None:
            shape = foreground_shape(image)
        if shape is None:
            return []
        hog = gradient_histogram(shape)
        color = color_with_neutral(image,(0,0,*image.size))
        scores = []
        for key,(masks,gradients) in self.templates.items():
            pixel = np.einsum("ijk,jk->i",masks,shape)
            edge = gradients @ hog
            similarity = .82*pixel+.18*edge
            if key in {"BRAKE","ABS"}:
                # A common outer ring is weak evidence. Check the lettering or
                # exclamation mark separately when the whole shape agrees.
                centre = shape[RING_CENTRE]
                references = masks[:,RING_CENTRE[0],RING_CENTRE[1]]
                norm = np.linalg.norm(references,axis=(1,2))*np.linalg.norm(centre)
                interior = np.einsum("ijk,jk->i",references,centre)/np.maximum(norm,1e-8)
                similarity = np.where(similarity>=.76,.76*similarity+.24*interior,similarity)
            score=float(similarity.max())
            # Colour provides a tie-breaker for two similar silhouettes only.
            if key in {"ENGINE","OIL"} and color in {"red","amber"}:
                score += .022 if (key,color) in {("ENGINE","amber"),("OIL","red")} else -.022
            scores.append((key,score))
        return sorted(scores,key=lambda pair: -pair[1])

    def classify(self, images):
        result = []
        for image in images:
            shape = foreground_shape(image)
            ranking = self.rank(image,shape) if shape is not None else []
            accepted = (ranking and ranking[0][0] in AUTO_LABELS
                        and ranking[0][1] >= (max(self.threshold,.76) if ranking[0][0]=="ABS" else self.threshold)
                        and ranking[0][1] - ranking[1][1] >= self.margin)
            if accepted and ranking[0][0]=="COOLANT":
                # A narrow thermometer fragment cannot establish the bottom
                # coolant-wave geometry of this supported pictogram.
                ys,xs=np.nonzero(shape >= .40*shape.max())
                accepted=np.ptp(xs)+1 >= .63*(np.ptp(ys)+1)
            supported = [pair for pair in ranking if pair[0] in AUTO_LABELS]
            if not accepted:
                supported = [("OTHER", 1.0), *(supported or [("CHARGE", 0.0)])]
            result.append(dict(ranking=supported[:3], reference_peak=None, similarity_kind="shape_and_gradient"))
        return result

