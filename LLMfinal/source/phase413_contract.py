"""Strict visual-only proposal contract. No diagnosis or manual lookup."""
import json
from PIL import ImageOps

IDS=("OIL","CHARGE","ENGINE","TPMS","BRAKE","ABS","FUEL","MASTER","OTHER")
SCHEMA={"type":"object","additionalProperties":False,"properties":{
    "warning_id_candidates":{"type":"array","items":{"enum":list(IDS)},"maxItems":8},
    "observed_color":{"enum":["red","amber","green","white","mixed","unknown"]},
    "observed_shape":{"type":"string","maxLength":80},
    "observed_text":{"type":"string","maxLength":50},
    "image_quality":{"enum":["clear","blurred","small","unclear"]},
    "uncertainty":{"type":"boolean"},
    "abstain_reason":{"enum":["none","unclear","unsupported","no_visible_warning"]}}}
SCHEMA["required"]=list(SCHEMA["properties"])

def image_input(source,mode,box=None):
    image=ImageOps.exif_transpose(source).convert("RGB")
    if mode not in ("full","roi","crop"):
        raise ValueError("Unknown mode")
    if mode!="full":
        if box is None or len(box)!=4 or any(type(x) is not int for x in box):
            raise ValueError("Expected integer pixel xyxy")
        x,y,X,Y=box
        w,h=image.size
        if not (0<=x<X<=w and 0<=y<Y<=h and min(X-x,Y-y)>=8):
            raise ValueError("Out of bounds or too small")
        if mode=="roi":
            image.thumbnail((1050,1050))
            a,b=image.size
            box=(round(x*a/w),round(y*b/h),round(X*a/w),round(Y*b/h))
        if min(box[2]-box[0],box[3]-box[1])<2:
            raise ValueError("Selection lost after scaling")
        image=image.crop(box)
    image.thumbnail((1050,1050))
    return image

def parse(raw,status,timed_out=False):
    if timed_out or status!=0:
        return None,"timeout" if timed_out else "model_error"
    try:
        row=json.loads(raw)
    except (TypeError,ValueError):
        return None,"invalid_json"
    if not isinstance(row,dict) or set(row)!=set(SCHEMA["required"]):
        return None,"invalid_schema"
    for key, rule in SCHEMA["properties"].items():
        value=row[key]
        if "enum" in rule and value not in rule["enum"]:
            return None,"invalid_schema"
        if rule.get("type")=="string" and (not isinstance(value,str) or len(value)>rule["maxLength"]):
            return None,"invalid_schema"
        if rule.get("type")=="boolean" and type(value) is not bool:
            return None,"invalid_schema"
        if rule.get("type")=="array" and (not isinstance(value,list) or len(value)>8
                or any(not isinstance(item,str) or item not in IDS for item in value)):
            return None,"invalid_schema"
    if row["uncertainty"] or row["image_quality"]!="clear" or row["abstain_reason"]!="none":
        return row,"reported_uncertainty"
    if not row["warning_id_candidates"] or "OTHER" in row["warning_id_candidates"]:
        return row,"unsupported_or_ambiguous"
    return row,"unvalidated_research_candidate"

def eligibility(reason,verified_manual_id=None,target_manual_id=None):
    if not verified_manual_id or verified_manual_id!=target_manual_id:
        return "vehicle_unverified_or_mismatch"
    # Experimental predictions remain held even for the correct manual identity.
    return reason

PROMPT=("Inspect this vehicle dashboard image. Describe visible warning lamps only, not the fault. "
        "Codes OIL=oil can, CHARGE=battery, ENGINE=engine outline, TPMS=tire cross-section, "
        "BRAKE=circled exclamation, ABS=letters ABS, FUEL=low fuel pump, MASTER=triangle exclamation. "
        "Use OTHER for unsupported warning (e.g. door open); empty list if no warning visible. "
        "Do not copy the list. Return a JSON object with warning_id_candidates, observed_color, "
        "observed_shape, observed_text, image_quality, uncertainty, abstain_reason. "
        "Use unknown color; use empty strings for unreadable observations. "
        "Do not diagnose. If too small or ambiguous report uncertainty.")
