"""Public subset of the original offline held-render evaluation."""
import argparse
from collections import Counter
import csv
import importlib.util
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

from PIL import Image, ImageEnhance, ImageFilter

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/"source"))
from warning_checks import NonTargetManual, scan, scan_single, visual_support
from warning_glyphs import LABELS, NEGATIVES, glyph
from warning_shape import ShapeMatcher
from warning_vlm import analyze, read_image


def write_csv(out, name, records):
    if records:
        with (out/name).open("w",newline="",encoding="utf-8") as handle:
            writer=csv.DictWriter(handle,records[0].keys())
            writer.writeheader()
            writer.writerows(records)


def fixture(label, i):
    """Held render settings vary scale, tilt, contrast and focus, not the source artwork."""
    image=glyph(label,6+i)
    angle=(-11,9,-5,3,6,-7,0,13,-13,2)[i]
    image=image.rotate(angle,resample=Image.Resampling.BICUBIC,fillcolor=(12,12,12))
    image=ImageEnhance.Brightness(image).enhance(.66+i*.052)
    image=image.resize((48+5*i,48+5*i),Image.Resampling.LANCZOS)
    image=image.filter(ImageFilter.GaussianBlur(.65 if i%3==0 else .25))
    return image


def single(model, path, *, prior=False):
    image=read_image(path)
    start=perf_counter()
    raw=[key for key,_ in model.rank(image)[:3]]
    result=visual_support(analyze(path,model,NonTargetManual(),detector=lambda im:[(0,0,*im.size)],
                                  color_reader=model.prior_detector.color_with_neutral)
                          if prior else scan_single(path,model))
    return raw,(result[0] if result else "HOLD"),round((perf_counter()-start)*1000,2)


def dashboard(model,path,*,prior=False):
    start=perf_counter()
    result=visual_support(analyze(path,model,NonTargetManual(),detector=model.prior_detector.connected_regions,
                                  color_reader=model.prior_detector.color_with_neutral,guard_clipped=True)
                          if prior else scan(path,model))
    return result,round((perf_counter()-start)*1000,2)


def single_row(dataset,key,label,path,old,new):
    prior,prior_out,_=single(old,path,prior=True)
    raw,accepted,ms=single(new,path)
    return dict(dataset=dataset,id=key,expected=label,old_top1=prior[0] if prior else "HOLD",
                old_output=prior_out,top1=raw[0] if raw else "HOLD",top3="|".join(raw),
                output=accepted,elapsed_ms=ms)


def report(rows):
    def counts(group):
        support=[r for r in group if r["expected"] in LABELS]
        others=[r for r in group if r["expected"] not in LABELS]
        return dict(n=len(support),baseline_accepted=sum(r["old_output"]==r["expected"] for r in support),
                    top1=sum(r["top1"]==r["expected"] for r in support),
                    top3=sum(r["expected"] in r["top3"].split("|") for r in support),
                    correct_accept=sum(r["output"]==r["expected"] for r in support),
                    wrong_accept=sum(r["output"] not in (r["expected"],"HOLD") for r in support),
                    hold=sum(r["output"]=="HOLD" for r in support),
                    unsupported=len(others),false_accept=sum(r["output"]!="HOLD" for r in others),
                    median_ms=round(median(float(r["elapsed_ms"]) for r in group),2))
    return {name:counts(group) | {"by_class":{label:counts([r for r in group if r["expected"]==label])
                                              for label in LABELS if any(r["expected"]==label for r in group)}}
            for name in sorted({r["dataset"] for r in rows}) if (group:=[r for r in rows if r["dataset"]==name])}


def load_old():
    prior=HERE/"baseline"
    spec=importlib.util.spec_from_file_location("prior_shape",prior/"warning_shape.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    model=mod.ShapeMatcher(data=ROOT/"source/data")
    detector_spec=importlib.util.spec_from_file_location("prior_detector",prior/"detector_2d.py")
    model.prior_detector=importlib.util.module_from_spec(detector_spec)
    detector_spec.loader.exec_module(model.prior_detector)
    return model


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--use-existing",action="store_true")
    args=parser.parse_args()
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    dataset=HERE/"synthetic"
    old,new=load_old(),ShapeMatcher()
    rows,frames=[],[]
    records=[]
    dataset.mkdir(exist_ok=args.use_existing)
    if not args.use_existing:
        (dataset/"singles").mkdir()
        (dataset/"dashboards").mkdir()
    for label in (*LABELS,*NEGATIVES):
        for i in range(10):
            image=Image.new("RGB",(164,144),(15+i,14+i,15+i))
            image.paste(fixture(label,i),(36-i,25))
            key=f"{label}-{i}"
            path=dataset/"singles"/f"{key}.png"
            if not args.use_existing:
                image.save(path)
            records.append(dict(path=f"singles/{key}.png",expected=label))
            rows.append(single_row("held_synthetic",f"{label}-{i}",label,path,old,new))
    for i,label in enumerate(LABELS):
        second=LABELS[(i+4)%len(LABELS)]
        image=Image.new("RGB",(380,156),(12,12,12))
        image.paste(fixture(label,i%10),(37,36))
        image.paste(fixture(second,(i+3)%10),(244,35))
        path=dataset/"dashboards"/f"pair-{i}.png"
        if not args.use_existing:
            image.save(path)
        records.append(dict(path=f"dashboards/pair-{i}.png",expected=f"{label}|{second}"))
        before,_=dashboard(old,path,prior=True)
        after,ms=dashboard(new,path)
        frames.append(dict(id=f"pair-{i}",expected=f"{label}|{second}",old="|".join(before),
                           new="|".join(after),elapsed_ms=ms))
    if not args.use_existing:
        write_csv(dataset,"LABELS.csv",records)
    write_csv(output,"PER_IMAGE.csv",rows)
    write_csv(output,"DASHBOARD.csv",frames)
    confusion=Counter((r["dataset"],r["expected"],r[column],column) for r in rows for column in ("top1","output"))
    write_csv(output,"CONFUSION.csv",[dict(dataset=d,expected=e,predicted=p,mode=m,count=n)
                              for (d,e,p,m),n in sorted(confusion.items())])
    summary=report(rows)
    targets=sum(len(r["expected"].split("|")) for r in frames)
    summary["dashboard"]={"photos":len(frames),"target_instances":targets,
                          "old_correct":sum(len(set(r["expected"].split("|")) & set(r["old"].split("|"))) for r in frames),
                          "correct":sum(len(set(r["expected"].split("|")) & set(r["new"].split("|"))) for r in frames),
                          "wrong":sum(len(set(filter(None,r["new"].split("|"))) - set(r["expected"].split("|"))) for r in frames),
                          "median_ms":round(median(r["elapsed_ms"] for r in frames),2)}
    (output/"METRICS.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    print({k:{x:y for x,y in v.items() if x!="by_class"} for k,v in summary.items()})

