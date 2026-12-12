"""Bounded upload decoding and half-open pixel-edge coordinates."""
from dataclasses import dataclass
from io import BytesIO
from math import ceil, floor, isfinite
from time import perf_counter
import warnings

from PIL import Image, ImageOps

MAX_BYTES = 20 * 1024**2
MAX_PIXELS = 32_000_000
LEGACY_PIXELS = 16_000_000
MAX_SIDE = 8192
ANALYSIS_EDGE = 2560
FORMATS = {"JPEG", "PNG", "WEBP", "MPO"}


@dataclass(frozen=True)
class Prepared:
    image: Image.Image
    format: str
    frames: int
    orientation: int
    raw_size: tuple
    upright_size: tuple
    timings: dict

    def raw_box(self, box, *, inverse=False):
        w, h = self.raw_size
        size = self.image.size
        u, v = self.upright_size
        o = self.orientation
        points = [(box[0], box[1]), (box[2], box[3])]
        if inverse:
            o = {6: 8, 8: 6}.get(o, o)
            w, h = u, v
            points = [(x*u/size[0], y*v/size[1]) for x, y in points]
        def orient(x, y):
            return {1:(x,y), 2:(w-x,y), 3:(w-x,h-y), 4:(x,h-y),
                    5:(y,x), 6:(h-y,x), 7:(h-y,w-x), 8:(y,w-x)}[o]
        points = [orient(*p) for p in points]
        if not inverse:
            points = [(x*size[0]/u, y*size[1]/v) for x, y in points]
        x, y = zip(*points)
        return min(x), min(y), max(x), max(y)

    def roi(self, box):
        if box is None:
            return None
        if not isinstance(box, (tuple, list)) or len(box) != 4 or any(
            type(x) not in (int, float) or not isfinite(x) for x in box
        ):
            raise ValueError("영역 좌표가 올바르지 않습니다.")
        x, y, right, bottom = box
        if not (0 <= x < right <= self.image.width and 0 <= y < bottom <= self.image.height):
            raise ValueError("이미지 안에서 분석할 영역을 선택해 주세요.")
        return floor(x), floor(y), ceil(right), ceil(bottom)


def original_region(data, prepared, box):
    """Recover the upright original pixels for the preview, without altering model coordinates."""
    x, y, right, bottom = prepared.roi(box)
    scale_x = prepared.upright_size[0] / prepared.image.width
    scale_y = prepared.upright_size[1] / prepared.image.height
    original_box = (floor(x * scale_x), floor(y * scale_y),
                    min(prepared.upright_size[0], ceil(right * scale_x)),
                    min(prepared.upright_size[1], ceil(bottom * scale_y)))
    with Image.open(BytesIO(data)) as source:
        return ImageOps.exif_transpose(source).crop(original_box).convert("RGB")

def detector_size(size):
    # Pillow thumbnail computes aspect-preserving rounding. The dimensions
    # here mirror the existing engine without touching detector parameters.
    w, h = size
    if max(size) <= 1050:
        return size
    aspect = w / h
    if w >= h:
        return 1050, max(1, min(floor(1050/aspect), ceil(1050/aspect), key=lambda z: abs(aspect-1050/max(z,1))))
    return max(1, min(floor(1050*aspect), ceil(1050*aspect), key=lambda z: abs(aspect-z/1050))), 1050


def prepare(data, *, pixel_limit=MAX_PIXELS, edge=ANALYSIS_EDGE, orient=True):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("이미지 파일은 1바이트 이상, 20 MiB 이하여야 합니다.")
    start = perf_counter()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                fmt, raw = image.format, image.size
                if fmt not in FORMATS:
                    raise ValueError("JPEG, PNG, MPO 또는 WebP 이미지를 선택해 주세요.")
                if max(raw) > MAX_SIDE or raw[0]*raw[1] > pixel_limit:
                    raise ValueError("원본 해상도가 허용 범위를 넘었습니다.")
                frames = getattr(image, "n_frames", 1)
                if frames > 1 and fmt != "MPO":
                    raise ValueError("애니메이션 이미지는 지원하지 않습니다.")
                image.seek(0)
                if image.size != raw:
                    raise ValueError("첫 번째 프레임의 크기가 올바르지 않습니다.")
                orientation = image.getexif().get(274, 1) if orient else 1
                if orientation not in range(1, 9):
                    orientation = 1
                image.load()
                decoded = perf_counter()
                upright = ImageOps.exif_transpose(image) if orient else image
                upright_size = upright.size
                if "A" in upright.getbands() or "transparency" in upright.info:
                    rgba = upright.convert("RGBA")
                    rgb = Image.new("RGB", rgba.size)
                    rgb.paste(rgba, mask=rgba.getchannel("A"))
                else:
                    rgb = upright.convert("RGB")
                rgb.info.clear()
                converted = perf_counter()
                if raw[0]*raw[1] > LEGACY_PIXELS:
                    rgb.thumbnail((edge, edge), Image.Resampling.LANCZOS)
                return Prepared(rgb, fmt, frames, orientation, raw, upright_size,
                                {"decode_s": decoded-start, "rgb_exif_s": converted-decoded,
                                 "resize_s": perf_counter()-converted})
    except (OSError, SyntaxError, IndexError, OverflowError, MemoryError,
            Image.DecompressionBombWarning, Image.DecompressionBombError) as error:
        raise ValueError("이미지를 안전하게 읽을 수 없습니다. 다른 이미지 파일을 선택해 주세요.") from error

