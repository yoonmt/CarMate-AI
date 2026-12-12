"""Offline TinyCLIP warning-light candidate selection and Phase 3 evidence linking."""
import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
MODEL = "onnx-community/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M-ONNX"
REVISION = "9463a9c508a344c837ffefe9d724f3827bf2dc79"
WEIGHTS_SHA = "10921310ddef06557ec1598d1260470a0a4db53f70ffe0deb60b946dcad6d27a"
NOTICE = "사진은 경고등 후보를 찾는 데 사용합니다. 고장 원인과 주행 안전성은 별도 확인이 필요합니다."
MEANING_TERMS = {"OIL":"유압", "CHARGE":"충전 장치", "ENGINE":"엔진 제어장치",
                 "TPMS":"공기압", "BRAKE":"브레이크액", "ABS":"ABS 장치",
                 "FUEL":"연료", "MASTER":"경고가 필요한 상황"}


def load_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def labels():
    return {x["id"]:x for x in load_json(ROOT/"data/warning_labels.json")["labels"]}


@dataclass
class Calls:
    model_runs: int = 0
    image_embeddings: int = 0
    api_attempts: int = 0
    api_cost_usd: float = 0.0


class TinyCLIP:
    """Image/text cosine scorer with optional separately generated image references."""
    def __init__(self, path, use_support=True):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        model = path/"model_quantized.onnx"
        with model.open("rb") as handle:
            if hashlib.file_digest(handle,"sha256").hexdigest()!=WEIGHTS_SHA:
                raise ValueError("Pinned TinyCLIP weights do not match")
        config=load_json(path/"preprocessor_config.json")
        self.mean=np.array(config["image_mean"],dtype=np.float32)
        self.std=np.array(config["image_std"],dtype=np.float32)
        tokenizer=Tokenizer.from_file(str(path/"tokenizer.json"))
        tokenizer.enable_padding(length=32,pad_id=49407,pad_token="<|endoftext|>")
        tokenizer.enable_truncation(max_length=32)
        self.ids=[r["id"] for r in labels().values() if r["model_enabled"]]+["OTHER"]
        prompts=["a photo of a glowing vehicle dashboard warning symbol shaped like "+labels()[key]["prompt"]
                 if key!="OTHER" else "random unrelated symbol on a black background, not a dashboard indicator"
                 for key in self.ids]
        tokens=tokenizer.encode_batch(prompts)
        self.inputs={"input_ids":np.array([t.ids for t in tokens],dtype=np.int64),
                     "attention_mask":np.array([t.attention_mask for t in tokens],dtype=np.int64)}
        options=ort.SessionOptions()
        options.intra_op_num_threads=4
        self.session=ort.InferenceSession(str(model),sess_options=options,providers=["CPUExecutionProvider"])
        self.calls=Calls()
        self.references={}
        if use_support:
            entries=[row for row in load_json(ROOT/"data/image_manifest.json")["images"]
                     if row["split"]=="support"]
            refs=[]
            for entry in entries:
                image=read_image(ROOT/"data"/entry["file"])
                parts=regions(image)
                if len(parts)!=1:
                    raise ValueError("Expected one support region")
                refs.append(crop_region(image,parts[0]))
            image_vectors,_=self.encode(refs)
            self.references={row["labels"][0]["id"]: vector for row,vector in zip(entries,image_vectors)}

    def encode(self, images):
        inputs=[]
        for image in images:
            resized=ImageOps.pad(image,(224,224),Image.Resampling.BICUBIC,color=(14,14,14))
            rgb=np.asarray(resized,dtype=np.float32)/255
            inputs.append(((rgb-self.mean)/self.std).transpose(2,0,1))
        self.calls.model_runs+=1
        self.calls.image_embeddings+=len(inputs)
        vision,text=self.session.run(["image_embeds","text_embeds"],
                                     {**self.inputs,"pixel_values":np.stack(inputs)})
        def normalize(x):
            return x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-8)
        return normalize(vision),normalize(text)

    def classify(self, images):
        vision,text=self.encode(images)
        text_scores=vision @ text.T
        if self.references:
            reference=np.stack([self.references[key] for key in self.ids[:-1]])
            ref_scores=vision @ reference.T
            # Scores stay in separate scales; decision margins are heuristics, not probabilities.
            combined=0.25*text_scores[:,:-1]+0.75*ref_scores
            return [dict(ranking=[(self.ids[int(i)],float(row[i])) for i in np.argsort(-row)[:3]],
                         similarity_kind="image_text_and_reference_cosine",
                         reference_peak=float(ref_scores[k].max())) for k,row in enumerate(combined)]
        return [dict(ranking=[(self.ids[int(i)],float(row[i])) for i in np.argsort(-row)[:3]],
                     similarity_kind="image_text_cosine",reference_peak=None) for row in text_scores]


def read_image(path):
    with Image.open(path) as image:
        if image.format not in {"JPEG","PNG","WEBP"} or image.width*image.height>16_000_000:
            raise ValueError("Unsupported image format or size")
        return ImageOps.exif_transpose(image).convert("RGB")


def regions(image):
    rgb=np.asarray(image,dtype=np.int16)
    chroma=rgb.max(axis=2)-rgb.min(axis=2)
    bright=(rgb.max(axis=2)>115)&(chroma>48)
    active=np.flatnonzero(bright.sum(axis=0)>=2)
    if not len(active):
        return []
    gap=max(8,image.width//65)
    parts=np.split(active,np.flatnonzero(np.diff(active)>gap)+1)
    found=[]
    for part in parts:
        a,b=int(part[0]),int(part[-1])+1
        y,x=np.nonzero(bright[:,a:b])
        if len(y)<28 or b-a<9 or y.max()-y.min()<7:
            continue
        found.append((a,int(y.min()),b,int(y.max())+1))
    return found[:12]


def crop_region(image, box):
    x0,y0,x1,y1=box
    pad=int(max(x1-x0,y1-y0)*0.23)
    return image.crop((max(x0-pad,0),max(y0-pad,0),min(x1+pad,image.width),min(y1+pad,image.height)))


def observed_color(image, box):
    rgb=np.asarray(image.crop(box),dtype=np.int16)
    select=(rgb.max(axis=2)>115)&((rgb.max(axis=2)-rgb.min(axis=2))>48)
    if not select.any():
        return "unknown"
    r,g,b=np.median(rgb[select],axis=0)
    if r>1.2*g and r>1.4*b:
        return "red" if g/r<0.47 else "amber"
    if g>1.25*r and g>1.15*b:
        return "green"
    return "unknown"


def compact(text):
    return "".join(ch for ch in text.casefold() if ch.isalnum())


class ManualSearch:
    def __init__(self, index):
        from quality_search import QualitySearcher
        self.searcher=QualitySearcher(index)

    def retrieve(self, label):
        keyword=label["source"]["hint"]
        result=self.searcher.search(f"{label['name']} {keyword} 점등",limit=6)
        evidence=check_evidence(label,result)
        if evidence["status"]!="matched":
            targeted=self.searcher.search(f"{keyword} {MEANING_TERMS[label['id']]}",method="quality",limit=6)
            followup=check_evidence(label,targeted)
            if followup["status"]=="matched":
                return followup
        return evidence


def check_evidence(label, results):
    source=label["source"]
    hint=compact(source["hint"])
    term=compact(MEANING_TERMS[label["id"]])
    for hit in results:
        if (hit["pdf_page"],hit["printed_page"])!=(source["pdf_page"],source["printed_page"]):
            continue
        nearby=[hit,*hit.get("context",[])]
        eligible=[item for item in nearby if compact(item["text"])]
        eligible.sort(key=lambda item: int(item["chunk_id"].rsplit("-",1)[-1])
                      if item["chunk_id"].rsplit("-",1)[-1].isdigit() else 0)
        def relevant(parts):
            heading_and_body=compact(" ".join(item["title"]+" "+item["text"] for item in parts))
            body=compact(" ".join(item["text"] for item in parts))
            return hint in heading_and_body and term in body
        windows=([item] for item in eligible)
        selected=next((parts for parts in windows if relevant(parts)),None)
        if selected is None:
            selected=next((eligible[i:i+2] for i in range(len(eligible)-1)
                           if relevant(eligible[i:i+2])),None)
        if selected is None:
            continue
        return {"status":"matched","pdf_page":hit["pdf_page"],"printed_page":hit["printed_page"],
                "citation":hit["citation_url"],"chunk_ids":[item["chunk_id"] for item in selected],
                "excerpt":"\n".join(item["title"]+" — "+item["text"] for item in selected),
                "meaning_summary":label.get("meaning_summary")}
    return {"status":"mismatch" if results else "not_found","pdf_page":None,"printed_page":None,
            "excerpt":None,"meaning_summary":None}


def analyze(path, model, manual, *, detector=regions, color_reader=observed_color, guard_clipped=False):
    base={"candidates":[],"additional_confirmation":True,"notice":NOTICE}
    try:
        image=read_image(path)
    except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError):
        return {**base,"status":"invalid_image"}
    if min(image.size)<64:
        return {**base,"status":"needs_review","reason":"low_resolution"}
    image.thumbnail((1050,1050))
    boxes=detector(image)
    if not boxes:
        return {**base,"status":"no_visible_candidate","reason":"no_saturated_warning_region"}
    cropped=[crop_region(image,box) for box in boxes]
    try:
        predictions=model.classify(cropped)
        if not isinstance(predictions,list) or len(predictions)!=len(boxes):
            raise ValueError("wrong result count")
        known=labels() | getattr(model,"visual_labels",{})
        for prediction in predictions:
            ranking=prediction["ranking"]
            if (not isinstance(prediction.get("similarity_kind"),str)
                or (prediction.get("reference_peak") is not None and not np.isfinite(prediction["reference_peak"]))
                or len(ranking)<2 or any(key not in known and key!="OTHER" or not np.isfinite(score)
                                        for key,score in ranking)):
                raise ValueError("invalid model result")
    except (OSError,RuntimeError,TypeError,ValueError,KeyError,AttributeError) as exc:
        return {**base,"status":"model_error","reason":type(exc).__name__}
    for box,patch,prediction in zip(boxes,cropped,predictions):
        ranking=prediction["ranking"]
        key,score=ranking[0]
        color=color_reader(image,box)
        gray=np.asarray(patch.convert("L"),dtype=np.float32)
        sharp=max(float(np.abs(np.diff(gray,axis=i)).max(initial=0)) for i in (0,1))
        peak=prediction.get("reference_peak")
        uncertain=(key=="OTHER" or color=="unknown" or sharp<29 or score-ranking[1][1]<0.023
                   or (peak is not None and peak<0.77))
        if guard_clipped and (box[0]<=1 or box[1]<=1 or box[2]>=image.width-1 or box[3]>=image.height-1):
            uncertain=True
        if key=="OTHER":
            base["candidates"].append({"id":None,"observed_color":color,"box":box,
                                       "additional_confirmation":True,"evidence":{"status":"not_requested"}})
            continue
        label=known[key]
        if label["manual_colors"] and color not in label["manual_colors"]:
            uncertain=True
        try:
            evidence=manual.retrieve(label) if not uncertain else {"status":"not_requested"}
        except (OSError,ValueError,RuntimeError,KeyError):
            evidence={"status":"search_error"}
        base["candidates"].append({
            "id":key,"name":label["name"],"observed_color":color,"box":box,
            "shape_hypothesis":label["visual_features"],"alternatives":[k for k,_ in ranking[1:]],
            "model_basis":prediction["similarity_kind"],"ranking_margin":round(score-ranking[1][1],5),
            "additional_confirmation":uncertain or evidence["status"]!="matched","evidence":evidence,
        })
    base["additional_confirmation"]=any(c["additional_confirmation"] for c in base["candidates"])
    base["status"]="needs_review" if base["additional_confirmation"] else "candidates_with_evidence"
    return base

