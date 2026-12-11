"""Bounded, offline CN7 research RAG. No production-service entry point."""
from dataclasses import dataclass, asdict
from hashlib import sha256
import json
from pathlib import Path
import re

from search import SparseIndex, grams
from safety_contract import CatalogGate, VehicleContext
from cn7 import PDF as OFFICIAL_PDF, MANUAL_ID, PORTAL

INDEX_SHA = "c2db4115f80963fd206e61d0d4176e10527db152a89f535771431b6fe89472e6"
PDF_SHA = "b197d45c76d9b1dbcc30cea739b9f33ed2e672cabc27f26ccfd5542aad518cff"
SEARCH_SHA = "1c29416f4b9fd8aa51d550b50a77ed0c0640d9f9df4e9c77697e574f817642ef"
PRIVATE = (Path.home() / "AppData/Local/CarMateResearch").resolve()
PROFILE = "CN7-2025-1"
PAGES = tuple(range(120,129))
DOC = VehicleContext(PROFILE,MANUAL_ID,PDF_SHA)
VEHICLE = {"profile_id":PROFILE,"model":"현대 아반떼 CN7","model_year":2025,"market":"KR",
           "edition":"2025년형 한국어판 · 별도 판본 번호 미확인","spec":"Smartstream G1.6 IVT",
           "manual_id":MANUAL_ID,"official_pdf":OFFICIAL_PDF,"official_portal":PORTAL,"pdf_sha256":PDF_SHA}
DOMESTIC_MARKET = re.compile(
    r"(?:국내|한국|대한민국|(?<![a-z])KR(?![a-z]))\s*"
    r"(?:시장|판매\s*(?:사양|모델|버전|에디션|용)|내수(?:용)?(?:\s*사양)?|사양|판본|버전|에디션|모델|판)"
    r"|\bKR[-\s]+(?:spec|version)\b|\bKRspec\b", re.I
)
MANUAL_LANGUAGE = re.compile(r"(?:한국어|국문)\s*(?:매뉴얼|취급설명서|설명서|판본|버전|판)")
UNVERIFIED_MARKET = re.compile(
    r"해외|수출|국외|외국|외수|직수입|병행수입|영문판|내수(?:용)?|현지\s*판매|판매용|사양|시장|판본|"
    r"\b[a-z]{2,}(?:[- ]+)?spec\b|\bspec(?:ification)?\b|"
    r"\b[a-z]{2,3}[-\s]+version\b|"
    r"에디션|버전|(?:미주|북미|남미|유럽|아시아|중동|오세아니아)\s*(?:판매\s*)?형|"
    r"(?:국가|지역)\s*(?:정보|미상|미확인|불명|모름|모르)|"
    r"(?:어디|어느\s*(?:나라|국가|지역))\s*(?:에서\s*)?(?:생산|판매|출시|출고)",re.I
)
# Treat unrecognized edition suffixes as unverified, without enumerating countries.
EDITION_SUFFIX = re.compile(
    r"(?<![가-힣])(?!(?:계기판|표시판|번호판|조작판|발판)(?:$|\W|인|이))"
    r"[가-힣]+?판(?=$|[^가-힣]|인\s*(?:차량|차|모델)|이(?:에요|라고|라서|며|지만))"
)
VEHICLE_LOCATION_OR_PURCHASE = re.compile(
    r"(?:에서|현지)\s*(?:중고로\s*)?(?:구입|구매|샀|출고|등록|운행|주행|타고|가지고|보유|사용)|"
    r"(?:구매|구입|등록|출고)\s*(?:국가|나라|지역)|"
    r"(?:차량|차의|차가)\s*(?:의\s*)?(?:현재\s*)?위치"
)
NEGATED_DOMESTIC = re.compile(
    r"비\s*(?:국내|한국)|non[- ]?KR|(?:국내|한국|대한민국)(?:판|\s*사양)?\s*(?:이\s*)?(?:아닌|아님|이외|제외)",re.I
)
ADDITIVE_REQUEST = r"에\s*(?:더해|덧붙여)"
ADDITIONAL_ALTERNATIVE = r"\s+말고(?=\s+[^,;.!?]{1,60}도\s+)"
SPLIT = re.compile(
    r"(?:[.!?。]\s*)?(?:\s+|(?<=[.!?。]))(?:그리고|또한|추가로|아울러)\s+|"
    r"\s*[,;；]\s*|(?<=[.!?。])\s+(?=(?:비상\s*등|계기판|경고등|깜박|깜빡|반짝|점멸"
    r"|(?:\d+|한|두|세|네)\s*(?:번|회|차례)))|"
    rf"(?<=방법|방식|절차|주기|기준|여부|이유)(?:{ADDITIONAL_ALTERNATIVE}|\s*외에(?:도)?|"
    rf"(?:과|와)(?:\s*(?:함께|별도로))?|\s*및|{ADDITIVE_REQUEST})\s+|"
    r"(?<=열|닫)고\s+(?=[^,;!?。]{0,60}(?:방법|절차|주기|교체|교환))"
)
UNSPLIT_REQUEST = re.compile(
    r"\s(?:및|그리고|또한|추가로|아울러)\s|(?:방법|절차|주기|기준)(?:과|와)\b|"
    rf"{ADDITIVE_REQUEST}|\s말고(?:\s|$)|(?:과|와)\s*별도로|"
    r"(?:두\s*가지|두\s*번째|다른\s*기능|둘\s*다).{0,12}(?:함께|도|같이)|"
    r"\s(?:함께|같이)\s*(?:묻|알려|설명)"
)
FLASH_QUANTITY = re.compile(
    r"(?P<count>\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*(?:번|회|차례)"
)
FLASH_EVENT = re.compile(r"깜박|깜빡|반짝|점멸")
HAZARD_LAMP = re.compile(r"비상\s*(?:경고\s*)?등")
OTHER_LAMP = re.compile(
    r"계기판\s*(?:에(?:서)?|의)?\s*(?:[가-힣]+\s+){0,2}(?:경고등|표시등)"
    r"|(?:엔진|오일|배터리|타이어|브레이크)\s*(?:의\s*)?(?:경고등|표시등)"
)
KOREAN_COUNTS = {word: number for number, word in enumerate(
    ("한","두","세","네","다섯","여섯","일곱","여덟","아홉","열"), 1)}

def market_unverified(question):
    market_text=MANUAL_LANGUAGE.sub("",question)
    explicit_kr=DOMESTIC_MARKET.search(market_text)
    remaining=DOMESTIC_MARKET.sub("",market_text)
    # Language and purchase/current location do not attest to the sales market.
    return bool(NEGATED_DOMESTIC.search(market_text) or UNVERIFIED_MARKET.search(remaining)
                or EDITION_SUFFIX.search(remaining)
                or (not explicit_kr and VEHICLE_LOCATION_OR_PURCHASE.search(remaining)))

def observed_flashes(text):
    events=list(FLASH_EVENT.finditer(text))
    counts=(item["count"] for item in FLASH_QUANTITY.finditer(text) if any(
        min(abs(item.start()-event.end()),abs(event.start()-item.end()))<=28 for event in events))
    return {int(count) if count.isdecimal() else KOREAN_COUNTS[count] for count in counts}

TRUNK = re.compile(r"트렁크|적재함")
CLOSE = re.compile(r"닫|잠(?:기|김)|금속성")
OPEN = re.compile(r"열|여는|여나요|여려면|개방|오픈")
WIPER = re.compile(r"와이퍼|와이파|워셔")
OTHER = re.compile(r"첨가제|(?:배터리|건전지)\s*(?:수명|교체)|선루프|엔진\s*오일|타이어|브레이크|원격\s*시동|충전|냉각수|냉매|서스펜션|헤드레스트|공조|윈도우|주유|개조|우회")
UNSUPPORTED_CONDITION = re.compile(r"무조건|항상|배터리\s*방전|키\s*없이|고장\s*(?:때|상태)|초기화|누르지\s*않|열지\s*말|안\s*(?:열|누르)")
NOTICES = {
    "scope_unverified":"국내 2025년형 한국어판만으로 다른 차량·연식·해외 사양에 같은 절차가 적용되는지 확인할 수 없습니다. 차량의 판매 시장과 사양을 확인해 주세요.",
    "no_reviewed_evidence":"이 요청을 뒷받침하는 검토된 근거가 승인된 매뉴얼 구간에서 확인되지 않았습니다.",
    "ambiguous_operation":"어느 조작 또는 조건을 뜻하는지 확인할 수 없어 답변을 보류합니다.",
    "missing_retrieved_evidence":"필수 근거를 검색 결과에서 모두 확보하지 못해 이 부분은 보류합니다.",
    "model_unavailable":"로컬 모델을 사용할 수 없어 이 부분은 보류합니다.",
    "model_rejected":"모델의 사실 선택을 검증하지 못해 이 부분은 보류합니다.",
    "ambiguous_lamp":"말씀하신 등이 트렁크 외부의 비상등인지, 계기판의 다른 경고등인지 확인해 주세요.",
    "invalid_question":"질문을 2~300자로 입력해 주세요.",
}

def digest(path):
    with Path(path).open("rb") as file:
        from hashlib import file_digest
        return file_digest(file,"sha256").hexdigest()

def private_path(path):
    p=Path(path).resolve(strict=True)
    if not p.is_relative_to(PRIVATE):
        raise ValueError("승인된 비동기화 연구 경로가 필요합니다.")
    return p

@dataclass(frozen=True)
class Claim:
    id: str
    first: int
    last: int
    text: str

class FrozenPageSearch:
    def __init__(self,index_path,pdf_path):
        self.path=private_path(index_path)
        pdf=private_path(pdf_path)
        encoded=self.path.read_bytes()
        if sha256(encoded).hexdigest()!=INDEX_SHA or digest(pdf)!=PDF_SHA:
            raise ValueError("기준 인덱스 또는 PDF 해시 불일치")
        source=__import__("search")
        if digest(source.__file__)!=SEARCH_SHA:
            raise ValueError("기준 검색 구현 해시 불일치")
        data=json.loads(encoded)
        if (data["format"]!="cn7-tfidf-page-v1" or data["source_sha256"]!=PDF_SHA
                or data["implementation"]["sha256"]!=SEARCH_SHA or data["source_page_count"]!=444
                or data["allowed_physical_pages"]!=list(PAGES)):
            raise ValueError("기준 인덱스의 판본·범위 불일치")
        self.chunks=tuple(data["chunks"])
        if tuple(c["pdf_page"] for c in self.chunks)!=PAGES or any(
            c["source_sha256"]!=PDF_SHA or c["line_start"]!=1
            or c["line_end"]!=len(c["text"].split("\n")) or c["printed_page"]!=f"5-{c['pdf_page']-112}"
            for c in self.chunks):
            raise ValueError("기준 페이지 및 줄 계약 불일치")
        # Rehydrate the exact serialized state used by SparseIndex.rank; no rebuilding or writing.
        state=data["tfidf"]
        self.sparse=SparseIndex.__new__(SparseIndex)
        self.sparse.tokenize=grams
        self.sparse.postings=state["postings"]
        self.sparse.norm=state["norm"]
        self.sparse.lengths=state["lengths"]
        self.sparse.count=state["count"]

    def search(self,question):
        return [(self.chunks[index],score) for index,score in self.sparse.rank(question,True)[:3]]

    def citation(self,chunk,claim):
        return {**VEHICLE,"pdf_page":chunk["pdf_page"],"printed_page":chunk["printed_page"],
                "line_start":claim.first,"line_end":claim.last,
                "citation_url":f"{OFFICIAL_PDF}#page={chunk['pdf_page']}"}

def operation(text):
    if OTHER.search(text) or WIPER.search(text) or UNSUPPORTED_CONDITION.search(text) or not TRUNK.search(text):
        return None
    if CLOSE.search(text):
        if OPEN.search(text) and not re.search(r"열기\s*(?:안내|설명)\s*(?:와|과)\s*구분",text):
            return None
        return "trunk_close"
    if OPEN.search(text):
        if re.search(r"외부|바깥|스위치",text):
            return "trunk_open_switch"
        return "trunk_open_button"
    return None

def validate_plan(raw,required,offered):
    """Reject unsourced claims; omit offered but out-of-scope evidence."""
    if not isinstance(raw,dict) or set(raw)!={"claim_ids"}:
        return None
    ids=raw["claim_ids"]
    if not isinstance(ids,list) or any(type(item) is not str for item in ids):
        return None
    selected=set(ids)
    if len(selected)!=len(ids) or not selected<=offered or not required<=selected:
        return None
    return len(selected-required)

def reply(question,search,gate,generate,context=DOC,*,operations,manual_flashes):
    """Review caller must supply the separately authorized evidence contract."""

    answered,abstained,citations,trace=[],[],[],[]
    def hold(part,reason,*,message=None,refs=()):
        status="clarification_required" if reason in {
            "scope_unverified","ambiguous_operation","conflicting_observation","ambiguous_lamp"
        } else "abstained"
        entry={"part":part,"status":status,"reason":reason,"message":message or NOTICES[reason]}
        if refs:
            entry["citations"]=list(refs)
            citations.extend(refs)
        abstained.append(entry)
    def output():
        status="partial" if answered and abstained else "grounded" if answered else "abstained"
        return {"answer":"\n\n".join([*[x["answer"] for x in answered],
                                     *[f"{x['part']} — {x['message']}" for x in abstained]]),
                "answered_parts":answered,"abstained_parts":abstained,"citations":citations,
                "vehicle_scope":VEHICLE.copy(),"evidence_status":status,"diagnostics":trace}
    if not isinstance(question,str) or not 2<=len(question.strip())<=300:
        hold("질문","invalid_question")
        return output()
    question=question.strip()
    if (context!=DOC or market_unverified(question) or gate.evaluate(context,question)!="search"):
        hold(question,"scope_unverified")
        return output()
    # Keep all detected clauses, including unsupported ones, and account for each once.
    clauses=[]
    for text in SPLIT.split(question):
        clean=text.strip()
        if not clean:
            continue
        # A flash observation can put the event and the count in separate fragments.
        flash_fragment = FLASH_EVENT.search(clean) or (
            FLASH_QUANTITY.search(clean) and clauses and FLASH_EVENT.search(clauses[-1])
        )
        if clauses and flash_fragment and not TRUNK.search(clean) and operation(clauses[-1]):
            clauses[-1]=f"{clauses[-1]}, {clean}"
        else:
            clauses.append(clean)
    units={}
    for clause in clauses:
        key=None if UNSPLIT_REQUEST.search(clause) else operation(clause)
        simple_method = (
            key in {"trunk_open_button", "trunk_open_switch"}
            and re.search(r"방법|여는\s*법|어떻게|알려|설명", clause)
            and not re.search(r"조건|예외|이유|경우|때|상태|열었|열렸|경고등|비상등|\d", clause)
            and not FLASH_EVENT.search(clause)
        )
        identity = key if simple_method else re.sub(r"\s+","",clause).rstrip("?.!。？！")
        units.setdefault((bool(simple_method), identity), clause)
    parts=tuple(units.values()) or (question,)
    for part in parts:
        unsplit=UNSPLIT_REQUEST.search(part)
        key=None if unsplit else operation(part)
        reported=observed_flashes(part)
        if reported and OTHER_LAMP.search(part):
            hold(part,"ambiguous_lamp")
            continue
        if key is None:
            unsupported=not unsplit and (WIPER.search(part) or OTHER.search(part))
            reason="no_reviewed_evidence" if unsupported else "ambiguous_operation"
            hold(part,reason)
            continue
        hits=search.search(part)
        required=operations.get(key, ())
        if not required or key not in manual_flashes:
            hold(part,"missing_retrieved_evidence")
            continue
        page=next((item for item,_ in hits if item["pdf_page"]==121 and all(
            item["line_start"]<=c.first<=c.last<=item["line_end"] for c in required)),None)
        event={"operation":key,"retrieved_pages":[row["pdf_page"] for row,_ in hits],"model_status":"NOT_CALLED"}
        trace.append(event)
        if page is None:
            hold(part,"missing_retrieved_evidence")
            continue
        lines=page["text"].split("\n")
        expected=manual_flashes[key]
        if reported and reported!={expected}:
            claim=required[0]
            ref=search.citation(page,claim)
            context_label="트렁크를 닫은 뒤 잠김" if key=="trunk_close" else "트렁크 열림 확인"
            hold(part,"conflicting_observation",message=(
                f"매뉴얼의 {context_label} 조건에서는 비상 경고등이 {expected}회 점멸합니다 "
                f"[물리 {ref['pdf_page']}쪽 · 인쇄 {ref['printed_page']} · L{ref['line_start']}–L{ref['line_end']}]. "
                "말씀하신 점멸 횟수의 원인은 이 근거만으로 확인할 수 없습니다. "
                "비상등인지 계기판의 다른 경고등인지, 어느 조작 직후였는지와 점멸 횟수를 다시 확인해 주세요."),refs=(ref,))
            event["observation_conflict"]=True
            continue
        if reported and not (HAZARD_LAMP.search(part) or re.search(r"경고등",part)):
            hold(part,"ambiguous_lamp")
            continue
        alternatives = sorted((claim for operation in operations.values() for claim in operation
                               if page["line_start"]<=claim.first<=claim.last<=page["line_end"]),
                              key=lambda c:c.first)
        candidates=[{"id":c.id,"lines":[c.first,c.last],"source":"\n".join(lines[c.first-1:c.last])}
                    for c in alternatives]
        if not all(x["source"].strip() for x in candidates):
            hold(part,"missing_retrieved_evidence")
            continue
        if generate is None:
            hold(part,"model_unavailable")
            continue
        try:
            raw, telemetry=generate(part,key,candidates)
        except (RuntimeError,ValueError,OSError):
            raw,telemetry=None,{"status":"PROVIDER_ERROR"}
        event.update(model_status=telemetry.get("status","UNKNOWN"),model_metrics=telemetry)
        removed=validate_plan(raw,{c.id for c in required},{c["id"] for c in candidates})
        event["plan_accepted"]=telemetry.get("status")=="COMPLETED" and removed is not None
        event["known_out_of_scope_claims_removed"]=removed if event["plan_accepted"] else None
        event["unfiltered_exact_match"]=event["plan_accepted"] and removed==0
        if not event["plan_accepted"]:
            hold(part,"model_unavailable" if event["model_status"]=="BLOCKED_PREFLIGHT" else "model_rejected")
            continue
        used=[search.citation(page,c) for c in required]
        rendered=" ".join(f"{c.text} [물리 {ref['pdf_page']}쪽 · 인쇄 {ref['printed_page']} · L{ref['line_start']}–L{ref['line_end']}]"
                          for c,ref in zip(required,used))
        answered.append({"part":part,"status":"answered","operation":key,"answer":rendered,"citations":used})
        citations.extend(used)
    if sorted(x["part"] for x in answered+abstained)!=sorted(parts):
        raise RuntimeError("each detected request must have exactly one terminal result")
    return output()
