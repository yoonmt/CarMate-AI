"""Session-scoped approved PDF processing and evidence filtering."""
from dataclasses import dataclass,field
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import monotonic,perf_counter
import json,os,re,subprocess,sys,threading
import uuid
import psutil

from search import Searcher
from pipeline import split_chunks, VERSION
from pdf_worker import MAX_BYTES,MAX_PAGES,MAX_TEXT
from user_vehicle import UserVehicle,binding,grant_revision,key,MAX_REVIEWED_PAGES
from grounding import words
from dialogue import premise

ROOT=Path(__file__).resolve().parent
TTL=600
MEMORY_LIMIT=256*1024**2
TIME_LIMIT=15
INDEX_VERSION="session-manual-v1/"+VERSION
TOKENS=re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|km|psi|kpa|bar|n·m|nm|초|분|시간|회|번)",re.I)
MODE=re.compile(r"자동|수동|고정|항상|없이|않|아니|불가|없")
CONDITION=re.compile(r"(?P<term>[가-힣]{2,})\s*모드(?:에서|일 때|에)?")
GENERIC={"설정","되나요","되나","인가요","가능","가능한가요","인가","사용","자동","수동","고정","방법","얼마","선택","동안"}
FOREIGN=re.compile(r"(?<!\d)(20\d\d)\s*년\s*(?:형|식)")

def file_guard(name,data):
    if (not name.lower().endswith(".pdf") or any(c in name for c in "/\\:\x00")
            or not 0<len(data)<=MAX_BYTES or not re.match(rb"%PDF-[12]\.\d\b",data)):
        raise ValueError("경로 문자가 없는 12 MiB 이하의 PDF 파일을 선택해 주세요.")

def run_parser(data,first,last,container_limit=MAX_PAGES,timeout=None):
    t=perf_counter()
    env={**os.environ,"PYTHONIOENCODING":"utf8"}
    flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
    with subprocess.Popen([sys.executable,str(ROOT/"pdf_worker.py"),str(first),str(last),str(container_limit)],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          env=env,creationflags=flags) as proc:
        stop=threading.Event()
        violation=[]
        peak=[0]
        def observe():
            p=psutil.Process(proc.pid)
            while not stop.wait(.02):
                try:peak[0]=max(peak[0],p.memory_info().rss)
                except psutil.Error:return
                if peak[0]>MEMORY_LIMIT:
                    violation.append("PDF 메모리 한도를 초과했습니다.")
                    proc.kill()
                    return
        thread=threading.Thread(target=observe,daemon=True)
        thread.start()
        try:raw,_=proc.communicate(data,timeout=TIME_LIMIT if timeout is None else min(timeout,TIME_LIMIT))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise ValueError("PDF 처리 시간 한도를 초과했습니다.")
        finally:
            stop.set()
            thread.join()
        if violation:raise ValueError(violation[0])
        if proc.returncode or len(raw)>2*1024**2:
            raise ValueError("PDF 처리가 중단됐습니다.")
    try:result=json.loads(raw)
    except (ValueError,TypeError) as exc:raise ValueError("PDF 파싱 결과를 읽을 수 없습니다.") from exc
    if "error" in result:raise ValueError(result["error"])
    return dict(result,worker_peak_bytes=peak[0],worker_wall_s=perf_counter()-t)

def extract_scope(data,first,last,extended):
    if not extended:
        return run_parser(data,first,last)
    deadline=monotonic()+30
    parts=[]
    total=0
    for begin in range(first,last+1,40):
        remaining=deadline-monotonic()
        if remaining<=0:
            raise ValueError("문서 처리 시간이 초과됐습니다.")
        part=run_parser(data,begin,min(begin+39,last),MAX_REVIEWED_PAGES,remaining)
        parts.append(part)
        total+=part["raw_chars"]
        if total>MAX_TEXT:
            raise ValueError("선택 범위의 추출 텍스트가 처리 한도를 초과했습니다.")
    return dict(page_count=parts[0]["page_count"],pages=[page for part in parts for page in part["pages"]],
                worker_wall_s=sum(part["worker_wall_s"] for part in parts),raw_chars=total,batches=len(parts),
                worker_peak_bytes=max(part["worker_peak_bytes"] for part in parts))


def grant_for(registry,digest,official_hashes,date_on,mode):
    item=registry.get(digest,{})
    if (digest in official_hashes or mode!="local_research" or item.get("origin") not in {"synthetic","licensed_user"}
        or (item.get("mode"),item.get("purpose"),item.get("audience"))!=(mode,"session_rag","session_user")
        or not item.get("source") or not item.get("evidence")
        or item.get("basis") not in ({"self_authored"} if item.get("origin")=="synthetic" else {"rights_holder","reviewed_exception"})
        or not {"user_upload","text_extraction","indexing"}<=set(item.get("actions",[]))):
        raise PermissionError("해당 파일은 로컬 검색 이용 범위가 확인되지 않았습니다.")
    try:
        start=date.fromisoformat(item["valid_from"])
        stop=date.fromisoformat(item["valid_until"])
    except (KeyError,TypeError,ValueError) as error:
        raise PermissionError("문서의 이용 기간 기록이 올바르지 않습니다.") from error
    if not start<=date_on<=stop:
        raise PermissionError("문서 이용 기간을 확인해 주세요.")
    return item

@dataclass
class SessionManual:
    session_id:str=field(default_factory=lambda:uuid.uuid4().hex)
    current:object=None
    deadline:float=0
    generation:int=0
    vehicle:UserVehicle|None=None

    def register_vehicle(self,values):
        vehicle=UserVehicle.create(self.session_id,values)
        self.remove()
        self.vehicle=vehicle
        return vehicle

    def clear_vehicle(self):
        self.remove()
        self.vehicle=None

    def remove(self):
        self.current=None
        self.deadline=0
        self.generation+=1

    def get(self,now=None):
        clock=monotonic() if now is None else now
        if self.current and clock>=self.deadline:
            self.remove()
            self.vehicle=None
        return self.current

    def add(self,name,data,declared,first,last,*,consent,registry,official_hashes,mode,on=None):
        t=perf_counter()
        file_guard(name,data)
        if consent is not True:
            raise PermissionError("자료 이용 범위와 세션 보관 조건을 확인해 주세요.")
        h=sha256(data).hexdigest()
        grant=grant_for(registry,h,official_hashes,on or date.today(),mode)
        scope=grant.get("scope",[])
        if (not isinstance(scope,list) or len(scope)!=2 or not all(type(x) is int for x in scope)
                or type(first) is not int or type(last) is not int or not 1<=scope[0]<=first<=last<=scope[1]):
            raise PermissionError("검토된 처리 쪽 범위를 벗어났습니다.")
        if last-first+1>MAX_PAGES:
            raise ValueError("한 번에 선택할 수 있는 범위는 120쪽까지입니다.")
        current=self.get()
        verified,vehicle_id=binding(grant,self.vehicle,self.session_id,first,last)
        if vehicle_id and any(declared.get(k) and key(declared[k])!=key(verified.get(k))
                              for k in ("manufacturer","model","year","market","spec")):
            raise PermissionError("신고한 문서 사양과 검토된 차량 범위가 다릅니다.")
        revision=grant_revision(grant)
        if any(len(str(v))>160 for v in declared.values()):
            raise ValueError("문서 정보 항목은 160자 이하여야 합니다.")
        if current and (current["sha256"],current["scope"],current["declared"],current["grant_revision"])==(h,[first,last],declared,revision):
            return current,True
        self.remove()
        proof_time=perf_counter()-t
        parsed=extract_scope(data,first,last,vehicle_id is not None)
        if not any(p["status"]=="text" for p in parsed["pages"]):
            raise ValueError("검색할 수 있는 텍스트가 없습니다. 스캔 PDF의 OCR은 지원하지 않습니다.")
        doc_id=uuid.uuid4().hex
        labels=grant.get("printed",{})
        chunks=[]
        pages=[]
        t=perf_counter()
        for item in parsed["pages"]:
            idx=item["pdf_page"]
            reviewed=labels.get(str(idx),{})
            printed=reviewed.get("label") if reviewed.get("verified") is True and reviewed.get("evidence") else None
            lines=item["text"].splitlines()
            title=lines[0][:120] if lines else "문서"
            page=dict(manual_id=doc_id,manual_sha256=h,pdf_page=idx,printed_page=printed,title=title,
                      section=title,chapter="사용자 자체 자료",kind="manual_text",origin="user_upload",processing_version=VERSION,
                      extraction_quality={"usable":item["status"]=="text"})
            body="\n".join(line for line in lines[1:] if line.strip()!=printed).strip() if len(lines)>1 else item["text"]
            parts=split_chunks(body or item["text"],page)
            for c in parts:
                c.update(document_id=doc_id,document_sha256=h,vehicle_scope=verified,title=title,kind="manual_text",origin="user_upload")
            chunks.extend(parts)
            pages.append(dict(pdf_page=idx,printed_page=printed,status=item["status"],removed_lines=item["removed_lines"],
                              seconds=item["seconds"],chunks=len(parts)))
        chunk_time=perf_counter()-t
        t=perf_counter()
        index=Searcher({"source_file":"session_document","chunks":chunks})
        index_time=perf_counter()-t
        self.current=dict(session_id=self.session_id,document_id=doc_id,sha256=h,
            name=declared.get("title") or grant.get("document_name") or name,declared=dict(declared),verified_vehicle=verified,
            vehicle_id=vehicle_id,grant_revision=revision,origin=grant["origin"],
            source=grant["source"],allowed_actions=grant["actions"],scope=[first,last],
            index_version=INDEX_VERSION,uploaded_at=datetime.now(timezone.utc).isoformat(),pages=pages,
            page_count=parsed["page_count"],index=index,bytes=len(data),chunks=len(chunks),
            metrics={k:v for k,v in parsed.items() if k!="pages"}|dict(file_and_rights_s=proof_time,chunk_s=chunk_time,index_s=index_time))
        self.deadline=monotonic()+TTL
        return self.current,False

class ScopedSearch:
    def __init__(self,store,document_id):
        self.store=store
        self.document_id=document_id
    def search(self,q,method="hybrid"):
        doc=self.store.get()
        if not doc or doc["document_id"]!=self.document_id or doc["session_id"]!=self.store.session_id:
            raise PermissionError("문서의 세션 범위가 만료되거나 바뀌었습니다.")
        hits=doc["index"].search(q,{"bm25":"keyword","character_tfidf":"vector"}.get(method,method))
        return [r for r in hits if r["document_id"]==doc["document_id"]]

def same_relation(q,hits):
    """Filter marked claims to source sentences sharing subject, unit, mode and condition."""
    mentions=list(TOKENS.finditer(q))
    modes=set(MODE.findall(q))
    conditions={m["term"] for m in CONDITION.finditer(q)}
    transition=re.compile(r"(?P<condition>[^;.!?]+?)\s*(?:일 때|을 때|질 때|릴 때|될 때|할 때|질 경우|되면|하면)")
    required=transition.search(q)
    if not (mentions or modes or conditions or required):return hits,None
    normalize=lambda t:re.sub(r"[\s,]","",t).casefold()
    expected={normalize(x[0]) for x in mentions}
    subject_text=CONDITION.sub("", re.sub(MODE.pattern+r"(?:으로는|으로)?","",TOKENS.sub("",q)))
    keys={t for t in words(subject_text,True) if t not in GENERIC and not t.endswith(("나요","까요","해요","나요","돼요"))}
    accepted=[]
    for h in hits:
        lines=re.split(r"(?<=[.!?。])\s+|\n|;|(?<!\d),|\s+(?:하지만|반면|그리고|다만)\s+",h["text"])
        matches=[]
        for sentence in lines:
            actual={normalize(x[0]) for x in TOKENS.finditer(sentence)}
            if required:
                observed=transition.search(sentence)
                if not observed or words(required["condition"],True)!=words(observed["condition"],True):
                    continue
            if expected and actual != expected:
                continue
            # Numeric assertions with multiple independent clauses or mixed modes
            # need explicit attribution before a sentence can be cited as a whole.
            if expected and (len(actual)>1 or re.search(r"(?:이고|이며|이며서|하는데|하지만|으나)[\s,]|\b(?:vs|versus)\b",sentence,re.I)):
                continue
            negative=r"않|아니|불가|없"
            if len(re.findall(negative,sentence))>1 or len(re.findall(negative,q))>1:
                continue
            same_mode=modes==set(MODE.findall(sentence)) if modes else not re.search(negative,sentence)
            same_condition=conditions=={m["term"] for m in CONDITION.finditer(sentence)}
            if keys and keys<=words(sentence,True) and expected<=actual and same_mode and same_condition:
                matches.append(sentence)
        if matches:accepted.append(dict(h,text=" ".join(matches)))
    return accepted, None if accepted else "unverified_premise"

def matches_vehicle(query,doc,registry):
    verified=doc["verified_vehicle"]
    if any(m[1]!=str(verified.get("year")) for m in FOREIGN.finditer(query)):
        return False
    text=query.casefold()
    if doc["vehicle_id"]:
        for match in re.finditer(r"(?:모터|엔진|감속기|변속기)\s+[A-Za-z0-9][A-Za-z0-9._-]*",text):
            if key(match[0]) not in {key(verified.get("engine")),key(verified.get("transmission"))}:
                return False
    for grant in registry.values():
        records=[grant.get("verified_vehicle") or {},*grant.get("fitments",[])]
        for other in records:
            if any(other.get(k) and str(other[k]).casefold()!=str(verified.get(k)).casefold()
                   and str(other[k]).casefold() in text for k in ("model","spec","engine","transmission","generation")):
                return False
    declared=doc["declared"]
    for field_name in ("manufacturer","model","year","market","spec"):
        if declared.get(field_name) and verified.get(field_name) and key(declared[field_name])!=key(verified[field_name]):
            return False
    return True
