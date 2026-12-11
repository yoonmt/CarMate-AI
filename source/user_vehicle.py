"""Session-only vehicle identities and operator-reviewed document applicability."""
from dataclasses import dataclass, asdict
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata
import uuid

FIELDS=("manufacturer","model","generation","model_year","market","fuel_type","engine","transmission")
MAX_REVIEWED_PAGES=500
MAX_FOREIGN=200
def clean(value):
    return unicodedata.normalize("NFKC",str(value or "")).strip()
def key(value):
    return " ".join(clean(value).casefold().split())

@dataclass(frozen=True)
class UserVehicle:
    user_vehicle_id:str
    session_id:str
    manufacturer:str
    model:str
    generation:str
    model_year:str
    market:str
    fuel_type:str
    engine:str
    transmission:str
    verification_status:str="user_declared"

    @classmethod
    def create(cls,session_id,values):
        values={k:clean(values.get(k)) for k in FIELDS}
        if not values["manufacturer"] or not values["model"]:
            raise ValueError("제조사와 차량 모델을 입력해 주세요.")
        if any(len(v)>100 or any(ord(c)<32 for c in v) for v in values.values()):
            raise ValueError("차량 정보는 한 줄에 100자 이내로 입력해 주세요.")
        if values["model_year"] and not re.fullmatch(r"(?:19|20)\d{2}",values["model_year"]):
            raise ValueError("연식은 네 자리 연도로 입력하거나 비워 두세요.")
        return cls(uuid.uuid4().hex,session_id,**values)

    def view(self,document=None):
        return {**asdict(self),"registered_document_id":document["document_id"] if document else None}

def binding(grant,vehicle,session_id,first,last):
    """Every requested page must be within one unambiguous reviewed vehicle interval."""
    fitments=grant.get("fitments")
    if fitments is None and vehicle is None:
        return dict(grant.get("verified_vehicle") or {}),None
    if not isinstance(vehicle,UserVehicle) or vehicle.session_id!=session_id or not isinstance(fitments,list):
        raise PermissionError("세션 차량에 적용 범위가 검토된 문서를 연결해 주세요.")
    edition=clean(grant.get("edition"))
    if not edition or not all(getattr(vehicle,k) for k in FIELDS):
        raise PermissionError("판본과 적용 차량의 세부 사양을 확인해 주세요.")
    overlapping=[]
    for record in fitments:
        if not isinstance(record,dict):
            raise PermissionError("문서 적용 기록 형식이 올바르지 않습니다.")
        bounds=record.get("pages")
        if not (isinstance(bounds,list) and len(bounds)==2 and all(type(n) is int for n in bounds)
                and 1<=bounds[0]<=bounds[1]<=MAX_REVIEWED_PAGES and record.get("evidence")):
            raise PermissionError("문서 적용 기록 형식이 올바르지 않습니다.")
        if bounds[0]<=last and first<=bounds[1]:
            overlapping.append(record)
    if len(overlapping)!=1:
        raise PermissionError("선택한 범위의 적용 사양이 하나로 확인되지 않습니다.")
    record=overlapping[0]
    if not all(key(record.get(k))==key(getattr(vehicle,k)) for k in FIELDS):
        raise PermissionError("문서 적용 차량과 등록한 차량 사양이 다릅니다.")
    start,end=record["pages"]
    if not start<=first<=last<=end:
        raise PermissionError("선택한 범위가 검토된 차량 적용 범위를 벗어납니다.")
    verified={k:record[k] for k in FIELDS}
    verified.update(year=verified["model_year"],spec=verified["engine"],edition=edition)
    return verified,vehicle.user_vehicle_id

def registry_at(root):
    bundled=json.loads((root/"upload_grants.json").read_text("utf8"))
    path=os.environ.get("CARMATE_USER_GRANTS")
    if not path:
        return bundled
    extra=json.loads(Path(path).read_text("utf8"))
    if (not isinstance(extra,dict) or len(extra)>MAX_FOREIGN or bundled.keys()&extra.keys()
            or any(not re.fullmatch("[a-f0-9]{64}",h) or not isinstance(info,dict)
                   or info.get("origin")!="licensed_user" or not info.get("fitments")
                   for h,info in extra.items())):
        raise PermissionError("별도 검토 기록의 형식 또는 문서 식별자가 올바르지 않습니다.")
    return {**bundled,**extra}

def grant_revision(grant):
    return hashlib.sha256(json.dumps(grant,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
