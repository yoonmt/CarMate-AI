from hashlib import sha256
"""Single Phase 7 service boundary. Live source checks are delegated to 6-D-2."""
from datetime import date
from functools import cached_property, lru_cache
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock

from image_input import prepare
from cn7 import cn7_spec, manual_card

ROOT=Path(__file__).parent
PROJECT=ROOT.parent
def project_path(key, default):
    requested=Path(os.environ.get(key,str(default))).expanduser()
    return requested if requested.is_absolute() else PROJECT/requested

PRIVATE=project_path("CARMATE_PRIVATE_DIR","private")
MODELS=project_path("CARMATE_MODELS_DIR","models")
PHASE2=PRIVATE/"maintenance"
C1=ROOT/"metadata"
OFFICIAL_INDEX=PRIVATE/"rag/index.json"
MODEL=project_path("CARMATE_QWEN_MODEL",MODELS/"qwen/Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf")
RUNNER=project_path("CARMATE_QWEN_RUNNER",MODELS/"llama/llama-completion.exe")
VISUAL=project_path("CARMATE_TINYCLIP_DIR",MODELS/"tinyclip")

from catalog import Catalog
from policy import Request, allowed
from runtime import Runtime
from sources import canonical_manufacturer, manufacturer_hosts
from qa import Retrieval, infer, DEFAULT
from grounding import Registry, related, candidates_for_need
from evidence_contract import Context, candidates as common_candidates, final_reason, scope_guard, selection_valid
from dialogue import roles, role_evidence, premise, rewrite, cited_topic, scoped_outcome
from maintenance_nl import draft, confirmed_payload
from upload_manual import ScopedSearch, same_relation, matches_vehicle, grant_for
from user_vehicle import registry_at, binding, grant_revision
from user_evidence import warning_evidence,maintenance_candidates
from time import perf_counter
from question_policy import feature_fit, safety_hold, fictional_scope, SCOPE_NOTE

CN7="hyundai_cn7_2025"
INDEX_SHA="aa38ac6e49ae5df1f40468d7714f2b1b8d8cfc4e07a516aa61ce42a479b9ca9e"
MODEL_SHA="d02fe9b69ad8cadbbd228e387667af66612c44bed29ffc8eb1e7caf9ac486c12"
WARNING={"OIL":"엔진오일 압력","CHARGE":"충전 계통","ENGINE":"엔진","TPMS":"타이어 공기압",
         "BRAKE":"브레이크","ABS":"ABS","FUEL":"연료 부족","MASTER":"통합 경고"}
ITEMS={"engine_oil":"엔진오일","cabin_filter":"공조 필터","drive_belt":"구동 벨트",
       "coolant":"냉각수","spark_plug":"점화 플러그","brake_fluid":"브레이크액"}
DEMO="demo_vehicle"
VISUAL_PROFILES={"CN7-2025-1"}
DERIVED_ACTION="derived_publication"

def load(path):
    return json.loads(Path(path).read_text("utf-8-sig"))

def sha(path):
    with path.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()

def selection_scope(mode, vehicle, profile):
    return (mode,vehicle,profile)

def reset_scope(state, scope):
    if state.get("scope")!=scope:
        for k in tuple(state):
            if k.startswith("work_"):
                del state[k]
        state["scope"]=scope

class ExcerptInputError(ValueError):
    """Invalid search input that the user can correct."""


class ExcerptScopeHold(ValueError):
    """Expected hold for a request outside the reviewed excerpt scope."""


class Service:
    def __init__(self):
        self.catalog=Catalog(C1)
        self.names=Registry(self.catalog)
        self.hosts=manufacturer_hosts(C1)
        self.documents={}
        for item in load(C1/"manual_inventory.json"):
            maker=canonical_manufacturer(item["manufacturer"],C1)
            self.documents[item["manual_id"]]=dict(item, origin="official",official_hosts=self.hosts.get(maker,[]))
        self.lock=Lock()

    def context(self,mode):
        return Request(mode,"manual_processing","private_lab" if mode=="local_research" else "public",date.today())

    def runtime(self, mode):
        return Runtime(self.catalog,self.documents,load(ROOT/"metadata/rights_records.json"),self.context(mode))

    def backend_ok(self,profile,feature):
        return bool(cn7_spec(self.catalog,profile) and
                    (feature!="warning" or profile in VISUAL_PROFILES))

    def cn7_manual(self,profile):
        return manual_card(self.catalog,self.documents,profile)

    def cn7_features(self,mode,profile):
        if not self.cn7_manual(profile):
            return None
        visual=self.visual_access(mode,profile)=="candidate_available"
        return {
            "경고등 이미지 후보 분석":("제한 지원 · 이미지에서 시각 후보만 제공" if visual else
                "보류 · 이 실행 모드 또는 차량 사양에서 후보 분석을 사용할 수 없습니다."),
            "차량별 공식 경고등 설명":"사용 가능" if self.check(mode,profile,"warning") else "보류 · 공식 설명 이용 근거 확인 필요",
            "매뉴얼 질의응답":"제조사 공식 열람 링크 제공",
            "소모품 관리":"사용 가능" if self.check(mode,profile,"maintenance") else "보류 · 공식 정비 규칙 적용 검증 필요",
            "공식 매뉴얼 열람":"사용 가능 · 현대자동차 사이트에서 직접 열람",
        }

    def check(self,mode,profile,feature):
        runtime=self.runtime(mode)
        if not self.backend_ok(profile,feature) or CN7 not in runtime.manual_ids(profile,feature):
            return False
        if mode=="public_demo":
            return allowed(self.documents[CN7],DERIVED_ACTION,runtime.records,runtime.context)
        return True

    def reasons(self, mode,profile):
        spec=self.catalog.profiles.get(profile,{})
        if spec.get("hold_reason"):
            return "이 연식의 공식 매뉴얼 미확보 · 수집 보류"
        if not spec or not all(spec.get(f) for f in ("generation_id","model_year","engine_id","transmission_id","powertrain_id")):
            return "차량 세부 사양 또는 적용 근거가 확인되지 않았습니다."
        if not any(l["vehicle_profile_id"]==profile and l["applicability_verified"] for l in self.catalog.links):
            return "이 사양의 매뉴얼 적용 범위가 확인되지 않았습니다."
        return "이용 권한 및 처리 버전에 대한 실행 검증이 필요합니다."

    @cached_property
    def visual(self):
        from warning_module import LocalRuntime
        return LocalRuntime(VISUAL,OFFICIAL_INDEX,shape_only=True)

    def visual_ready(self):
        return (ROOT/"data/image_manifest.json").is_file()

    def visual_access(self, mode, profile, *, vehicle_id=None):
        """Report access to visual candidates, separately from official guidance rights."""
        if mode not in {"local_research", "public_demo"}:
            return "mode_restricted"
        if profile != DEMO and profile not in self.catalog.profiles and vehicle_id not in self.catalog.families:
            return "profile_required"
        if mode == "public_demo" and profile != DEMO:
            return "mode_restricted"
        if not self.visual_ready():
            return "model_unavailable"
        return "demo_sample_only" if profile == DEMO else "candidate_available"

    def observe(self,mode,profile,data,roi=None,single=False,*,with_boxes=False,vehicle_id=None):
        access = self.visual_access(mode, profile, vehicle_id=vehicle_id)
        if access == "model_unavailable":
            raise FileNotFoundError("로컬 이미지 모델을 설치해 주세요.")
        if access not in {"candidate_available", "demo_sample_only"}:
            raise PermissionError("이 차량 또는 실행 모드에서 이미지 분석이 허용되지 않습니다.")
        if access == "demo_sample_only" and data not in {
                (ROOT/"demo_warning.png").read_bytes(), (ROOT/"demo_dashboard.png").read_bytes()}:
            raise PermissionError("가상 차량에서는 자체 제작 시험 이미지만 분석합니다.")
        return self._observe_local(data,roi,single,with_boxes)

    def _observe_local(self,data,roi,single,with_boxes):
        prepared = prepare(data)
        roi = prepared.roi(roi)
        from warning_module import analyze_dashboard, analyze_single, analyze_warning_region

        boxes = []
        class VisualWithBoxes:
            def observe(_, path, box=None, *, single=False):
                raw = self.visual.observe(path, box, single=single)
                if box is None:
                    boxes.extend(tuple(c["box"]) for c in raw["candidates"])
                return raw

        with TemporaryDirectory() as temp:
            path = Path(temp)/"photo.png"
            prepared.image.save(path, compress_level=1)
            with self.lock:
                runtime = VisualWithBoxes() if with_boxes else self.visual
                result = (analyze_warning_region(path,roi,runtime,single_warning=single) if roi is not None
                          else analyze_single(path,runtime) if single else analyze_dashboard(path,runtime))
        return (result, boxes) if with_boxes else result

    def warning(self,mode,profile,warning_id,observation=None):
        if not self.check(mode,profile,"warning"):
            raise PermissionError("이 차량의 공식 경고등 설명은 보류 중입니다.")
        from warning_module import VehicleSpec,confirm_warning_candidate,search_warning_manual
        vehicle=VehicleSpec("KR","CN7",2025,"Smartstream G1.6")
        with self.lock:
            if observation is None:
                return search_warning_manual(warning_id,vehicle,True,self.visual)
            return confirm_warning_candidate(observation,warning_id,vehicle,True,self.visual)

    @lru_cache(maxsize=2)
    def searcher(self,demo):
        index=ROOT/"demo_corpus.json" if demo else OFFICIAL_INDEX
        model=MODELS/"embedding"
        if not demo and sha(index)!=INDEX_SHA:
            raise ValueError("검증된 검색 인덱스와 일치하지 않습니다.")
        return Retrieval(index,model if (model/"model.safetensors").is_file() else None)

    def answer(self,mode,profile,question,style="selection",method=DEFAULT):
        raise PermissionError("일반 서비스에서는 AI 문서 답변을 제공하지 않습니다.")

    @staticmethod
    def scope_answer(query):
        decision=fictional_scope(query)
        if decision!="explain":
            return None
        return dict(status="answered",answer=SCOPE_NOTE,evidence=[],retrieved=[],reason="fictional_scope_explanation",
                    model_stats=[],needs=[],policy_notice=True)

    def question_hold(self,query,profile,demo,*,synthetic=None):
        if reason:=scope_guard(query,demo if synthetic is None else synthetic):
            return reason
        if (re.search(r"다른\s*(?:(?:가상|실제|제조사(?:의)?)\s*)?(?:차량|차종|모델)",query)
                or self.names.mismatch(query,self.catalog.profiles.get(profile,{}),demo)):
            return "other_vehicle"
        safety=safety_hold(query)
        if safety:
            return safety
        if re.search(r"(?:후진.*)?\b(?:d|n)\s*(?:에서|로|에).*(?:열|켜|표시)",query,re.I):
            return "unverified_premise"
        return None

    def conversation_answer(self,mode,profile,question,style,topic=None):
        raise PermissionError("일반 서비스에서는 AI 문서 답변을 제공하지 않습니다.")

    def user_registry(self):
        return registry_at(ROOT)

    def user_document(self,mode,store):
        doc=store.get()
        if mode!="local_research" or not doc or doc["session_id"]!=store.session_id:
            raise PermissionError("로컬 세션에 처리 가능한 문서를 먼저 등록해 주세요.")
        registry=self.user_registry()
        grant=grant_for(registry,doc["sha256"],{item["sha256"] for item in self.documents.values()},date.today(),mode)
        _,vehicle_id=binding(grant,store.vehicle,store.session_id,*doc["scope"])
        if vehicle_id!=doc["vehicle_id"] or grant_revision(grant)!=doc["grant_revision"]:
            raise PermissionError("차량이나 이용 범위가 바뀌었습니다. 문서를 다시 등록해 주세요.")
        return doc,registry

    def observe_user(self,mode,store,data,roi=None,single=False):
        doc,_=self.user_document(mode,store)
        if not doc["vehicle_id"] or not self.visual_ready():
            raise PermissionError("세션 차량과 로컬 이미지 모델을 확인해 주세요.")
        result=self._observe_local(data,roi,single,False)
        if self.user_document(mode,store)[0] is not doc:
            raise PermissionError("차량이나 문서가 바뀌었습니다.")
        return result

    def user_warning(self,mode,store,warning_id,*,confirmed):
        raise PermissionError("사용자 문서의 안전 절차와 정비 근거는 제공 범위를 벗어납니다.")

    def user_maintenance(self,mode,store,item):
        raise PermissionError("사용자 문서의 안전 절차와 정비 근거는 제공 범위를 벗어납니다.")

    def upload_answer(self,mode,store,question,style="selection",topic=None):
        raise PermissionError("일반 서비스에서는 AI 문서 답변을 제공하지 않습니다.")

    def respond(self,query,search,style,method,*,strict_gate=None,context=None,original=None):
        raise PermissionError("일반 서비스에서는 AI 문서 답변을 제공하지 않습니다.")

    def manual_excerpts(self, mode, profile, query):
        if mode not in {"local_research","public_demo"} or profile!=DEMO:
            raise PermissionError("실제 차량은 제조사 공식 열람 링크를 이용해 주세요.")
        if self.names.mismatch(query,{},True):
            raise PermissionError("선택한 가상 차량에 해당하는 원문만 찾을 수 있습니다.")
        return self._reviewed_excerpts(self.searcher(True),query,{'d1': 'aa7a2b41f99a88ef4cd31bc5bb4c3d73361aeda261fd11e13ffcbe237e896ae7', 'd2': '41bb3fb65608d9eba8e9541f741b4071b777d02acce34f6326700c6ee3e3771a'})

    def document_excerpts(self, mode, store, query):
        doc,registry=self.user_document(mode,store)
        if not matches_vehicle(query,doc,registry):
            raise PermissionError("질문의 차량이 검토된 문서 범위와 다릅니다.")
        if doc["origin"]!="synthetic" or doc["sha256"]!="078c794ca63f29c41f0933a15f6b539326688bb1457ae51ea9a6fb2269fd1a4d" or doc["vehicle_id"] is None:
            raise PermissionError("이 문서에서 표시할 수 있는 검토된 원문 범위가 없습니다.")
        pages={241:"서리 관측 화면을 켜려면 청록색 단추를 누릅니다.",
               242:"서리 관측 화면을 끄려면 회색 단추를 누릅니다."}
        search=ScopedSearch(store,doc["document_id"])
        result=self._reviewed_excerpts(search,query,pages=pages)
        if self.user_document(mode,store)[0] is not doc:
            raise PermissionError("현재 문서를 다시 선택해 주세요.")
        return result

    @staticmethod
    def _reviewed_excerpts(search,query,ids=None,*,pages=None):
        query=query.strip()
        if not 2<=len(query)<=300:
            raise ExcerptInputError("검색어는 2~300자로 입력해 주세요.")
        if scope_guard(query,True):
            raise ExcerptScopeHold("가상 자료의 절차와 수치는 실제 차량에 적용할 수 없습니다. 해당 차량의 공식 취급설명서를 확인해 주세요.")
        matches=[]
        for hit in search.search(query,"hybrid"):
            if pages is None:
                if not ids or ids.get(hit["chunk_id"])!=sha256(hit["text"].encode()).hexdigest():continue
                text=hit["text"]
            else:
                text=pages.get(hit["pdf_page"])
                if not text or text not in hit["text"]:continue
            matches.append({k:hit.get(k) for k in ("chunk_id","pdf_page","printed_page")}|{"text":text})
        return matches

    def extract_maintenance(self,mode,profile,text,today):
        if profile!=DEMO or mode not in {"local_research","public_demo"}:
            raise PermissionError("자연어 정비 입력은 가상 차량에서만 사용할 수 있습니다.")
        if not 2<=len(text.strip())<=500:
            raise ValueError("정비 설명을 2~500자로 입력해 주세요.")
        if self.names.mismatch(text,{},True):
            raise PermissionError("설명과 선택 차량이 다릅니다.")
        result=draft(text,today)
        # The model can choose a source-backed draft or hold. It cannot supply values or rules.
        import json
        quote=json.dumps(result["fields"],ensure_ascii=False,separators=(",",":"))
        evidence=[{"text":quote},{"text":"자료가 불충분하면 사용자 확인이 필요합니다."}]
        with self.lock:
            choice,stats,reason=infer(RUNNER,MODEL,MODEL_SHA,"사용자 설명과 일치하는 정비 입력 후보를 선택하세요: "+text,evidence,"selection")
        result.update(model_stats=stats,model_status=reason,
                      llm_selected=bool(choice and choice["citations"]==[0]))
        return result

    def confirmed_maintenance(self,mode,profile,fields,base_day,now,confirmed):
        if profile!=DEMO or mode not in {"local_research","public_demo"}:
            raise PermissionError("이 자연어 계산 경로는 가상 차량에서만 사용할 수 있습니다.")
        return self.maintenance(mode,profile,confirmed_payload(fields,base_day,now,confirmed))

    def items(self,mode,profile):
        if profile==DEMO:
            return {"fixture":"가상 에어필터"}
        if not self.check(mode,profile,"maintenance"):
            return {}
        lpi=self.catalog.profiles[profile]["engine_id"]=="1_6_lpi"
        engine="1.6 LPI" if lpi else "Smartstream G1.6"
        transmission="자동변속기" if lpi else "IVT"
        return {k:rules[0]["item_name"] for k,rules in self.maintenance_engine.items.items()
                if any(engine in r["engines"] and r["transmission"] in {None,transmission} for r in rules)}

    @property
    def maintenance_engine(self):
        from maintenance_engine import MaintenanceEngine
        return MaintenanceEngine(PHASE2)

    def maintenance(self,mode,profile,inputs):
        if mode not in {"local_research","public_demo"}:
            raise PermissionError("알 수 없는 실행 모드입니다.")
        from maintenance_cli import evaluate_payload,point
        from maintenance_engine import MaintenanceEngine,History,after
        if profile==DEMO:
            from types import SimpleNamespace
            history=inputs["history"]
            current,base=point(inputs["current"]),point(inputs["baseline"])
            if not all(type(k) is int and k>=0 for k in (current.odometer_km,base.odometer_km)):
                raise ValueError("주행거리는 0 이상의 정수여야 합니다.")
            last=point(history["last_periodic"]) if history["state"]=="recorded" else None
            if after(base,current) or (last and (after(last,current) or after(base,last))):
                raise ValueError("최근 정비 이력과 기준일의 순서를 확인해 주세요.")
            if not inputs["conditions"]:
                return {"status":"needs_input"}
            severe=any(inputs["conditions"].values())
            action=inputs.get("action","replace")
            if action not in {"replace","inspect"}:
                raise ValueError("점검 또는 교체를 선택해 주세요.")
            km,months=({"replace":(3200,7),"inspect":(1800,4)} if not severe else {"replace":(1700,3),"inspect":(900,2)})[action]
            req=SimpleNamespace(current=current,baseline=base,history=History(state=history["state"],last_periodic=last))
            return MaintenanceEngine.calculate(req,dict(mode="periodic", distance_km=km,
                                                         months=months,combine="first_due"))
        if not self.check(mode,profile,"maintenance"):
            raise PermissionError("이 차량의 공식 정비 계산이 보류 중입니다.")
        spec=self.catalog.profiles[profile]
        lpi=spec["engine_id"]=="1_6_lpi"
        payload=dict(inputs,vehicle=dict(manufacturer="현대자동차",model="아반떼 CN7",model_year=2025,
            engine="1.6 LPI" if lpi else "Smartstream G1.6",transmission="자동변속기" if lpi else "IVT",
            manual_id="CN7_2025_ko_KR"))
        engine=self.maintenance_engine
        if engine.manual_sha!=self.documents[CN7]["sha256"]:
            raise ValueError("검증된 정비 규칙의 원본 해시가 일치하지 않습니다.")
        return evaluate_payload(engine,payload)










