"""First-party visual routing helpers formerly shared with evaluation scripts."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps
from detector_2d import connected_regions, color_with_neutral
from warning_vlm import analyze
from warning_glyphs import LABELS

INDEX_SHA="aa38ac6e49ae5df1f40468d7714f2b1b8d8cfc4e07a516aa61ce42a479b9ca9e"
LEGACY_SUPPORTED={"OIL","CHARGE","ENGINE","TPMS","BRAKE","ABS","FUEL","MASTER"}
SUPPORTED=LEGACY_SUPPORTED | set(LABELS)
def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

class NonTargetManual:
    def retrieve(self,label):
        return {"status":"non_target_vehicle","pdf_page":None,"printed_page":None,
                "excerpt":None,"meaning_summary":None}

def scale_box(box, from_size, to_size):
    return [round(value*to_size[k%2]/from_size[k%2]) for k,value in enumerate(box)]

def summarize(candidate):
    evidence=candidate["evidence"]
    return {"id":candidate["id"],"box":list(candidate["box"]),"color":candidate["observed_color"],
            "alternatives":candidate.get("alternatives",[]),"held":candidate["additional_confirmation"],
            "ranking_margin":candidate.get("ranking_margin"),
            "evidence_status":evidence["status"],"pdf_page":evidence.get("pdf_page"),
            "printed_page":evidence.get("printed_page"),"chunk_ids":evidence.get("chunk_ids",[]),
            "safety_groups":evidence.get("safety_groups"),
            "supplementary":[{k:item[k] for k in ("pdf_page","printed_page","chunk_ids","safety_groups")}
                             for item in evidence.get("supplementary_evidence",[])],
            "scope_limited":bool(evidence.get("scope_note"))}

def inspect_input(path, mode, box, model, manual):
    with Image.open(path) as source:
        if source.width*source.height>32_000_000:
            raise ValueError("Image exceeds 32 MP experiment input limit")
        image=ImageOps.exif_transpose(source).convert("RGB")
    size=image.size
    if mode=="crop" and box is None:
        box=(0,0,*size)
    x,y,X,Y=box
    if not (0<=x<X<=size[0] and 0<=y<Y<=size[1] and min(X-x,Y-y)>=8):
        raise ValueError("Invalid or too small selection")
    if mode=="crop":
        px,py=max(8,round((X-x)*.15)),max(8,round((Y-y)*.15))
        bounds=(max(0,x-px),max(0,y-py),min(size[0],X+px),min(size[1],Y+py))
        image=image.crop(bounds)
        box=(x-bounds[0],y-bounds[1],X-bounds[0],Y-bounds[1])
    image.thumbnail((1050,1050))
    if mode=="roi":
        box=scale_box(box,size,image.size)
    elif image.width!=bounds[2]-bounds[0] or image.height!=bounds[3]-bounds[1]:
        box=scale_box(box,(bounds[2]-bounds[0],bounds[3]-bounds[1]),image.size)
    if min(image.size)<64:
        # Preserve original pixels and add neutral dark context so the file passes size validation.
        w,h=image.size
        canvas=Image.new("RGB",(max(w,64),max(h,64)))
        dx,dy=(canvas.width-w)//2,(canvas.height-h)//2
        canvas.paste(image,(dx,dy))
        image=canvas
        box=(box[0]+dx,box[1]+dy,box[2]+dx,box[3]+dy)
    with TemporaryDirectory() as tmp:
        prepared=Path(tmp)/"input.png"
        image.save(prepared)
        result=analyze(prepared,model,manual,detector=lambda _:[tuple(box)],
                       color_reader=color_with_neutral,guard_clipped=True)
    return {"status":result["status"],"selection":list(box),
            "candidates":[summarize(c) for c in result["candidates"]]}

def run_image(path, model, manual):
    """Run the same production pipeline for CLI inputs and measured evaluation."""
    return analyze(path,model,manual,detector=connected_regions,
                   color_reader=color_with_neutral,guard_clipped=True)

def scan_single(path,model):
    # Use the complete single-icon image and skip the dashboard proposal stage.
    return analyze(path,model,NonTargetManual(),detector=lambda image:[(0,0,*image.size)],
                   color_reader=color_with_neutral)

def supported_candidates(values):
    return list(dict.fromkeys(x for x in values if x in SUPPORTED))

def safe_observe(operation):
    try:
        return operation()
    except MemoryError:
        return {"status":"hold","reason":"insufficient_memory","candidates":[]}
    except (OSError,ValueError,RuntimeError):
        return {"status":"hold","reason":"model_or_input_error","candidates":[]}

def visual_support(observation):
    return supported_candidates([c["id"] for c in observation["candidates"]
        if c.get("evidence_status",c.get("evidence",{}).get("status"))=="non_target_vehicle"])

def scan(path,model,box=None):
    if box is not None:
        return inspect_input(path,"roi",box,model,NonTargetManual())
    return run_image(path,model,NonTargetManual())
