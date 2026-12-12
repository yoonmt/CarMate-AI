"""CarMate warning module. Keep observation objects in server-side session state."""
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from detector_2d import connected_regions
from warning_checks import INDEX_SHA, sha
from phase413_contract import image_input
from warning_checks import LEGACY_SUPPORTED, safe_observe, scan, scan_single, visual_support, supported_candidates
from safety_rag import SafetyManualSearch
from warning_vlm import WEIGHTS_SHA, TinyCLIP, labels


@dataclass(frozen=True)
class VehicleSpec:
    market: str
    model: str
    year: int
    engine: str


@dataclass(frozen=True)
class ManualProfile:
    manual_id: str
    policy_id: str


SUPPORTED_VEHICLES = {
    VehicleSpec("KR", "CN7", 2025, "Smartstream G1.6"):
        ManualProfile("CN7_2025_ko_KR", "phase4_cn7_safety_v1")
}
SCOPE_NOTE = "사용자가 선택한 경고등에 대한 해당 차량의 일반 매뉴얼 안내입니다. 사진의 정답이나 차량 상태는 확인되지 않았습니다."


@dataclass(frozen=True)
class Observation:
    mode: str
    status: str
    candidates: tuple[str, ...] = ()
    visual_eligible: tuple[str, ...] = ()
    comparison: str | None = None
    reason: str | None = None


class LocalRuntime:
    """Caches model and a pinned manual per local service process."""
    def __init__(self, model_path, index, *, shape_only=False):
        self.model_path = Path(model_path)
        self.index = Path(index)
        self._model = None
        self._manual = None
        self.shape_only = shape_only

    def observe(self, path, box=None, *, single=False):
        if self._model is None:
            if self.shape_only:
                from warning_shape import ShapeMatcher
                self._model = ShapeMatcher()
            else:
                if sha(self.model_path/"model_quantized.onnx") != WEIGHTS_SHA:
                    raise ValueError("Unexpected TinyCLIP model")
                self._model = TinyCLIP(self.model_path)
        observed = scan_single(Path(path),self._model) if single else scan(Path(path), self._model, box)
        if self.shape_only:
            # Suppress ranked guesses that failed image quality or colour checks.
            observed["candidates"] = [
                candidate for candidate in observed["candidates"]
                if candidate.get("evidence_status", candidate.get("evidence",{}).get("status")) == "non_target_vehicle"
            ]
        return observed

    def lookup(self, profile, warning_id):
        if profile not in SUPPORTED_VEHICLES.values():
            raise ValueError("Unknown manual profile")
        if self._manual is None:
            if sha(self.index) != INDEX_SHA:
                raise ValueError("Unexpected search index")
            self._manual = SafetyManualSearch(self.index)
        return self._manual.retrieve(labels()[warning_id])


def _tiny_observation(mode, operation):
    raw = safe_observe(operation)
    offered = supported_candidates(c["id"] for c in raw["candidates"])
    return Observation(mode, raw["status"], tuple(offered), tuple(visual_support(raw)), reason=raw.get("reason"))


def analyze_dashboard(path, runtime):
    """Automatic full-frame observation. No manual access during visual scanning."""
    return _tiny_observation("dashboard", lambda:runtime.observe(path))

def analyze_single(path, runtime):
    return _tiny_observation("single", lambda:runtime.observe(path,single=True))


def analyze_warning_region(path, box, runtime, *, single_warning, compare=None):
    """Analyze EXIF-upright xyxy ROI. Gate on scope declaration and visible region proposals."""
    if single_warning is not True:
        return Observation("roi", "hold", reason="select_one_warning")
    try:
        with Image.open(path) as photo:
            if photo.width*photo.height > 32_000_000:
                raise ValueError("Input too large")
            crop = image_input(photo, "crop", box)
        if len(connected_regions(crop)) > 1:
            return Observation("roi", "hold", reason="possible_multiple_warnings")
    except (ValueError, OSError, MemoryError):
        return Observation("roi", "hold", reason="invalid_region")
    observed = _tiny_observation("roi", lambda:runtime.observe(path,box))
    if compare is None:
        return observed
    try:
        comparison = compare(crop)
        if not isinstance(comparison,str) or comparison not in (SUPPORTED | {"UNKNOWN","OTHER"}):
            comparison = "UNKNOWN"
    except (ValueError, OSError, RuntimeError, MemoryError, TimeoutError):
        comparison = "UNKNOWN"
    return Observation(observed.mode, observed.status, observed.candidates, observed.visual_eligible,
                       comparison, observed.reason)


def _hold(path, reason):
    return {"status":"hold","source":path,"reason":reason,
            "ai_recognition_success":False,"visual_correctness":"unverified"}


def _guidance(source, warning_id, vehicle, verified, runtime):
    profile = SUPPORTED_VEHICLES.get(vehicle)
    if verified is not True or profile is None:
        return _hold(source,"verify_vehicle_specification")
    try:
        evidence = runtime.lookup(profile,warning_id)
    except (ValueError, OSError, RuntimeError, KeyError, MemoryError):
        return _hold(source,"safety_search_error")
    def complete(section):
        groups=section.get("safety_groups")
        return (bool(section.get("pdf_page") and section.get("printed_page") and groups)
                and all(group is True for group in groups))
    extra=evidence.get("supplementary_evidence",[])
    if (evidence.get("status")!="matched" or not complete(evidence)
            or (warning_id=="TPMS" and (not extra or not all(map(complete,extra))))):
        return _hold(source,"safety_evidence_missing")
    return {"status":"manual_guidance","source":source,"warning_id":warning_id,
            "manual_id":profile.manual_id,"policy_id":profile.policy_id,
            "ai_recognition_success":False,"visual_correctness":"unverified",
            "notice":SCOPE_NOTE if source=="manual_selection" else
                     "사용자가 AI 후보를 선택했습니다. 안내는 해당 매뉴얼에 근거하며 시각 정답과 차량 상태는 확인되지 않았습니다.",
            "evidence":evidence}


def confirm_warning_candidate(observation, selection, vehicle, verified, runtime):
    """Only server-held TinyCLIP candidates passing the existing visual gate are eligible."""
    source="user_confirmed_ai_candidate"
    if observation.mode not in {"dashboard","roi","single"} or selection not in observation.candidates:
        return _hold(source,"choice_not_in_supported_candidates")
    if selection not in observation.visual_eligible:
        return _hold(source,"request_clearer_photo_or_manual_selection")
    return _guidance(source,selection,vehicle,verified,runtime)


def search_warning_manual(selection, vehicle, verified, runtime):
    """Explicit manual-only path. It never calls the image or Qwen model."""
    source="manual_selection"
    if selection not in LEGACY_SUPPORTED:
        return _hold(source,"unsupported_warning")
    return _guidance(source,selection,vehicle,verified,runtime)

