"""Local, versioned extraction. Derived text must remain in the private run directory."""
from contextlib import ExitStack
from datetime import date
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re

from pypdf import PdfReader
import pdfplumber

from structures import labelled_tables, enrich_rules, enrich_warnings
VERSION="6d.2-public-pypdf1"
RAG_FIELDS=("manual_id","manual_sha256","chapter","section","pdf_page","printed_page","processing_version")

def digest(path):
    with Path(path).open("rb") as f:
        return file_digest(f,"sha256").hexdigest()

def read(path):
    return json.loads(Path(path).read_text("utf-8-sig"))

def checkpoint(path):
    try:
        return read(path)
    except (OSError,ValueError):
        return None

def save(path, value):
    path=Path(path)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    tmp.replace(path)

def grant_ok(grant,mid,source_hash,operation,scope):
    if scope not in {"private_research","public_service"} or not grant or grant.get("approved") is not True or grant.get("scope")!=scope:
        return False
    try:
        date.fromisoformat(grant["reviewed_on"])
    except (KeyError,ValueError,TypeError):
        return False
    return (grant.get("manual_id")==mid and grant.get("manual_sha256")==source_hash
            and operation in grant.get("operations",[]) and bool(grant.get("evidence","").strip()))

def metrics(text):
    n=sum(not c.isspace() for c in text)
    ko=len(re.findall("[가-힣]",text))
    bad=len(re.findall(r"[\uFFFD\uE000-\uF8FF]|\(cid:\d+\)",text))
    return dict(nonspace=n,hangul=ko,anomalous=bad,usable=n>=20 and ko>=5 and bad/max(n,1)<.02)

def page_labels(page_count, reviewed):
    # Explicit review only; PDF /PageLabels may describe viewer numbering, not printing.
    found={}
    for key,value in reviewed.items():
        if not str(key).isascii() or not str(key).isdigit() or not 1<=int(key)<=page_count:
            raise ValueError("Printed-page physical index out of range")
        if (not isinstance(value,dict) or not isinstance(value.get("label"),str)
            or not re.fullmatch(r"(?:[A-Za-z가-힣]*-?)?\d+(?:[-–]\d+)?|[ivxlcdm]+",value["label"],re.I)
            or not value.get("evidence") or value.get("verified") is not True):
            raise ValueError("Printed-page label lacks verification")
        i=int(key)
        if i in found:
            raise ValueError("Duplicate physical page mapping")
        found[i]=value["label"]
    return found

def split_chunks(text, page):
    if not page["extraction_quality"]["usable"]:
        return []
    parts=[]
    start=0
    while start<len(text):
        end=min(start+1000,len(text))
        if end<len(text):
            boundary=max(text.rfind("\n",start+600,end),text.rfind(" ",start+600,end))
            if boundary>start:
                end=boundary+1
        snippet=text[start:end].strip()
        if snippet:
            prefix={k:page[k] for k in RAG_FIELDS}
            tag=f'{page["manual_sha256"]}:{page["manual_id"]}:{VERSION}:{page["pdf_page"]}:{start}'
            parts.append(dict(prefix,chunk_id=sha256(tag.encode()).hexdigest()[:24],text=snippet))
        start=end
    return parts

def warning_rows(page, manufacturer, powertrain):
    if not page["extraction_quality"]["usable"]:
        return []
    result=[]
    lines=page["extracted_text"].splitlines()
    for i,line in enumerate(lines):
        s=line.strip()
        if not re.fullmatch(r"[\w가-힣/· +()%-]{2,65}(?:경고\s*등|표시\s*등)",s):
            continue
        namespace=f'{manufacturer}:{page["manual_id"]}:{page["pdf_page"]}:{i}'
        result.append(dict(warning_id=sha256(namespace.encode()).hexdigest()[:24],manufacturer_id=manufacturer,
            manual_id=page["manual_id"],manual_sha256=page["manual_sha256"],warning_name_ko=s,warning_name_en=None,
            warning_color=None,warning_symbol_reference=None,image_rights="unverified",
            kind="warning" if re.search(r"경고\s*등$",s) else "indicator",powertrain=powertrain,
            meaning=None,activation_condition=None,blinking_condition=None,recommended_action=None,safety_level=None,
            excerpt="\n".join(lines[i+1:i+4]),pdf_page=page["pdf_page"],printed_page=page["printed_page"],
            processing_version=VERSION,verification_status="candidate_review_required"))
    return result

def maintenance_rows(tables,page,powertrain):
    result=[]
    for table_index,table in enumerate(tables,1):
        if not table or len(table)<2 or not table[0]:
            continue
        header=" ".join(str(c or "") for c in table[0])
        if not re.search("점검|교환|교체|주기|거리|개월|조건",header):
            continue
        for row_index,cells in enumerate(table[1:],2):
            row=[str(c or "").strip() for c in cells]
            if not row or not row[0]:
                continue
            text=" ".join(row[1:])
            actions=set(re.findall(r"점검|교환|교체",text))
            action=("inspect" if actions=={"점검"} else "replace"
                    if actions and "점검" not in actions else None)
            km=re.findall(r"(?<![\d,.])(\d[\d,]*)\s*km\b",text,re.I)
            months=re.findall(r"(?<![\d.])(\d+)\s*개월",text)
            conditional="가혹" in text and "통상" in text
            ev_conflict=powertrain in {"EV","BEV"} and bool(re.search(r"엔진\s*오일",row[0]))
            item_id=sha256(row[0].encode()).hexdigest()[:16]
            result.append(dict(maintenance_rule_id=f'{page["manual_id"]}:{page["pdf_page"]}:{table_index}:{row_index}',
                manual_id=page["manual_id"],manual_sha256=page["manual_sha256"],vehicle_profile_id=None,
                item_id=item_id,item_name=row[0],maintenance_action=action,
                distance_km=int(km[0].replace(",","")) if len(km)==1 else None,
                interval_months=int(months[0]) if len(months)==1 else None,
                interval_logic=None,first_service="최초" in text,recurring_service="이후" in text or "반복" in text,
                normal_condition="통상" in text and not conditional,severe_condition="가혹" in text and not conditional,
                engine_type=None,powertrain=powertrain,source_pdf_page=page["pdf_page"],
                source_printed_page=page["printed_page"],source_table=dict(index=table_index,row=row_index),
                raw_cells=row,processing_version=VERSION,
                verification_status="blocked_powertrain_conflict" if ev_conflict else "candidate_review_required"))
    return result

def analyze_page(reader, plumber, i, scanned):
    page=plumber.pages[i]
    variants={}
    for name,extract in (("pypdf",lambda:reader.pages[i].extract_text() or ""),
                         ("pdfplumber",lambda:plumber.pages[i].extract_text() or "")):
        try:
            text=extract()
            variants[name]=(text,metrics(text))
        except Exception:
            variants[name]=("",dict(nonspace=0,hangul=0,anomalous=0,usable=False))
    name,(text,quality)=max(variants.items(),key=lambda pair:(
        pair[1][1]["usable"], -pair[1][1]["anomalous"], pair[1][1]["hangul"]))
    # Repeated wide mid-page gaps indicate possible parallel reading order.
    # Keep such pages out of automatic chunking pending layout review.
    try:
        words=page.extract_words()
        rows={}
        for word in words:
            rows.setdefault(round(word["top"]/4),[]).append(word)
        middle=(page.bbox[0]+page.bbox[2])/2
        split_rows=0
        for row in rows.values():
            row.sort(key=lambda word:word["x0"])
            if any(left["x1"]<=middle<=right["x0"]
                   and right["x0"]-left["x1"]>page.width*.12
                   for left,right in zip(row,row[1:])):
                split_rows+=1
        split_layout=split_rows>=2
        image_count=len(page.images)
    except Exception:
        split_layout=True
        image_count=None
    quality.update(layout_review_needed=split_layout or len({q["usable"] for _,q in variants.values()})>1,
                   image_count=image_count,ocr_review_needed=not quality["usable"] and bool(image_count),
                   verified=False)
    if split_layout:
        quality["usable"]=False
    tables=[]
    if scanned:
        try:
            tables=plumber.pages[i].extract_tables()
        except (ValueError,RuntimeError):
            quality["table_review_needed"]=True
    plumber.pages[i].close()
    return text,name,quality,{k:q for k,(_,q) in variants.items()},tables

def process(path, manual, out, grant, *, scope="private_research", printed=None, stop_after=None, policy_enforced=False):
    path=Path(path)
    mid=manual["manual_id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",mid):
        raise ValueError("Unsafe manual ID")
    source_hash=digest(path)
    if source_hash!=manual["sha256"]:
        raise ValueError("Source SHA-256 mismatch")
    if not grant_ok(grant,mid,source_hash,"text_extraction",scope):
        raise PermissionError("Text extraction permission unverified")
    settings=sha256(json.dumps([scope,printed or {},grant,policy_enforced],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    run=Path(out)/mid/source_hash/VERSION/settings
    run.mkdir(parents=True,exist_ok=True)
    can_chunk=grant_ok(grant,mid,source_hash,"indexing",scope)
    with ExitStack() as stack:
        plumber=stack.enter_context(pdfplumber.open(path))
        reader=PdfReader(stack.enter_context(path.open("rb")),strict=True)
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF is unsupported")
        page_count=len(reader.pages)
        if not page_count or page_count!=len(plumber.pages):
            raise ValueError("PDF parser page count mismatch")
        labels=page_labels(page_count,printed or {})
        done=run/"complete.json"
        receipt=checkpoint(done)
        if receipt and isinstance(receipt.get("pages"),list):
            if (len(receipt["pages"])==page_count and all((run/f"{i:05d}.json").is_file()
                and digest(run/f"{i:05d}.json")==h for i,h in enumerate(receipt["pages"],1))):
                return dict(receipt,resumed=True)
            done.unlink()
        hashes=[]
        previous={}
        for i in range(page_count):
            n=i+1
            filename=run/f"{n:05d}.json"
            prior=checkpoint(filename)
            if receipt and isinstance(receipt.get("pages"),list) and (i>=len(receipt["pages"]) or not filename.exists() or digest(filename)!=receipt["pages"][i]):
                prior=None
            details=prior.get("page") if isinstance(prior,dict) else None
            if (not isinstance(details,dict) or details.get("pdf_page")!=n
                    or details.get("manual_sha256")!=source_hash or details.get("processing_version")!=VERSION
                    or not all(k in prior for k in ("chunks","warnings","maintenance_candidates","table_context"))):
                text,method,quality,comparison,tables=analyze_page(reader,plumber,i,True)
                title=next((s.strip() for s in text.splitlines()[:8] if 4<=len(s.strip())<=65),None)
                page=dict(manual_id=mid,manual_sha256=source_hash,document_kind=manual["document_kind"],
                          pdf_page=n,printed_page=labels.get(n),chapter=manual.get("chapter_number"),section=title,
                          extracted_text=text,extraction_method=method,extraction_quality=quality,
                          extraction_version=VERSION,processing_version=VERSION)
                can_structure=not policy_enforced or "factual_structuring" in grant["operations"]
                normalized,context=labelled_tables(tables,text,previous,n) if can_structure else ([],{})
                result=dict(page=page,parser_comparison=comparison,table_context=context,
                     chunks=split_chunks(text,page) if can_chunk else [],
                     warnings=enrich_warnings(text,warning_rows(page,manual.get("manufacturer_id"),manual.get("powertrain"))) if can_structure else [],
                     maintenance_candidates=enrich_rules(maintenance_rows(normalized,page,manual.get("powertrain")),text),
                     verified_maintenance_rules=[])
                save(filename,result)
                prior=result
            previous=prior["table_context"]
            hashes.append(digest(filename))
            if stop_after and n>=stop_after:
                return dict(complete=False,processed_pages=n)
        if digest(path)!=source_hash:
            raise ValueError("PDF changed during processing")
        receipt=dict(complete=True,manual_id=mid,manual_sha256=source_hash,processing_version=VERSION,
                     pages=hashes,indexing_granted=can_chunk)
        save(done,receipt)
        return receipt






