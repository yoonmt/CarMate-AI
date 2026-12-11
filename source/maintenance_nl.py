"""Extract grounded maintenance fields. The calculator receives only a confirmed payload."""
from datetime import date, timedelta
import re
from jsonschema import ValidationError, validate

FIELDS=("maintenance_item","current_odometer_km","last_service_odometer_km","last_service_date","driving_condition","service_type")
SCHEMA={"type":"object","additionalProperties":False,"required":["vehicle_profile_id",*FIELDS],
        "properties":{"vehicle_profile_id":{"const":"demo_vehicle"},
         "maintenance_item":{"enum":[None,"fixture"]},
         "current_odometer_km":{"type":["integer","null"],"minimum":0},
         "last_service_odometer_km":{"type":["integer","null"],"minimum":0},
         "last_service_date":{"type":["string","null"],"pattern":r"^\d{4}-\d{2}-\d{2}$"},
         "driving_condition":{"enum":[None,"normal","severe"]},
         "service_type":{"enum":[None,"replace","inspect"]}}}
DIST=re.compile(r"(?<![\d,.])(-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\s*만(?:\s*\d+\s*천)?|\s*천)?)\s*(km|킬로미터|mi|마일|m|미터)(?![a-z])",re.I)
DATE=re.compile(r"(?<!\d)(\d{4})[-./년]\s*(\d{1,2})[-./월]\s*(\d{1,2})(?:일)?(?!\d)")

def distance(token):
    value=token.replace(",","").replace(" ","")
    k=re.fullmatch(r"(\d+)만(?:(\d+)천)?",value)
    if k:return int(k[1])*10000+int(k[2] or 0)*1000
    if value.endswith("천"):return int(value[:-1])*1000
    return int(value)

def draft(text,today):
    data={k:None for k in FIELDS}|{"vehicle_profile_id":"demo_vehicle"}
    issues=[]
    item=bool(re.search(r"(?:가상\s*)?에어\s*필터",text))
    other=bool(re.search(r"엔진오일|오일\s*필터|타이어|냉각수|브레이크액|점화\s*플러그",text))
    if item and not other:data["maintenance_item"]="fixture"
    elif other:issues.append("지원 범위는 가상 에어필터 한 항목입니다.")
    for key,pattern in (("service_type",{"replace":r"교체|교환","inspect":r"점검"}),
                        ("driving_condition",{"normal":r"통상|일반\s*운행","severe":r"가혹|먼지\s*많|짧은\s*거리\s*반복"})):
        choices=[value for value,regex in pattern.items() if re.search(regex,text)]
        if len(choices)==1 and not re.search(r"아니|\b안\s",text):
            data[key]=choices[0]
        elif len(choices)>1:issues.append(f"{key} 입력이 서로 충돌합니다.")
    conflicts=set()
    matches=list(DIST.finditer(text))
    for i,m in enumerate(matches):
        prior=text[matches[i-1].end() if i else 0:m.start()]
        after=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]
        role=list(re.finditer(r"현재|누적|지금|마지막|최근|지난|교체|교환|점검",prior))
        tag=role[-1][0] if role else ""
        key=("current_odometer_km" if tag in {"현재","누적","지금"} else
             "last_service_odometer_km" if tag or re.search(r"(?:에서|때).*?(?:교체|교환|점검)",after) else None)
        try:n=distance(m[1])
        except ValueError:n=-1
        if m[2].casefold() not in {"km","킬로미터"} or n<0:
            issues.append("0 이상의 km 값으로 확인해 주세요.")
        elif key in conflicts:continue
        elif key and data[key] is None:data[key]=n
        elif key and data[key]!=n:
            conflicts.add(key)
            data[key]=None
            issues.append("같은 항목의 주행거리 값이 충돌합니다.")
        elif not key:issues.append("주행거리가 현재 값인지 정비 당시 값인지 확인해 주세요.")
    dates=list(DATE.finditer(text))
    relative=list(re.finditer(r"(작년|지난해|올해)\s*(\d{1,2})월(?:\s*(\d{1,2})일)?",text))
    short=list(re.finditer(r"(?<![가-힣])(?:어제|그제|그저께)(?![가-힣])",text))
    nonservice=r"(?:현재\s*(?:날짜|일자)?|기준일|출고일|등록일)\s*[:=]?\s*$"
    # Exclude a named baseline only when there is an independently stated past day.
    if short:
        dates=[m for m in dates if not re.search(nonservice,text[:m.start()])]
    if len(dates)+len(relative)+len(short)>1:
        issues.append("여러 날짜 중 최근 정비 일자를 확인해 주세요.")
        dates=[]
        relative=[]
        short=[]
    if candidates:=dates or relative or short:
        matched=candidates[0]
        if re.search(r"(?:현재\s*(?:날짜|일자)?|기준일|출고일|등록일)\s*[:=]?\s*$",text[:matched.start()]):
            issues.append("입력된 날짜의 용도를 확인해 주세요.")
            dates=[]
            relative=[]
            short=[]
    if len(dates)==1 and re.search(r"최근|마지막|교체|교환|점검",text):
        try:
            when=date(*(int(x) for x in dates[0].groups()))
            if when>today:issues.append("최근 정비 날짜가 미래입니다.")
            else:data["last_service_date"]=when.isoformat()
        except ValueError:issues.append("유효한 날짜를 입력해 주세요.")
    elif relative and re.search(r"최근|마지막|교체|교환|점검",text):
        m=relative[0]
        year=today.year-(m[1]!="올해")
        if m[3]:
            try:
                when=date(year,int(m[2]),int(m[3]))
                if when>today:issues.append("최근 정비 날짜가 미래입니다.")
                else:data["last_service_date"]=when.isoformat()
            except ValueError:issues.append("유효한 날짜를 입력해 주세요.")
        else:issues.append(f"{year}년 {m[2]}월로 해석했습니다. 정확한 일자를 입력해 주세요.")
    elif short and re.search(r"최근|마지막|교체|교환|점검",text):
        days=1 if short[0][0]=="어제" else 2
        data["last_service_date"]=(today-timedelta(days=days)).isoformat()
    if (data["current_odometer_km"] is not None and data["last_service_odometer_km"] is not None
            and data["current_odometer_km"]<data["last_service_odometer_km"]):
        issues.append("최근 정비 주행거리가 현재 값보다 큽니다.")
    validate(data,SCHEMA)
    return {"fields":data,"missing":[k for k in FIELDS if data[k] is None],"issues":issues,
            "relative_date_base":today.isoformat()}

def confirmed_payload(fields,baseline,now,confirmed):
    if confirmed is not True:
        raise PermissionError("입력값을 확인한 뒤 계산해 주세요.")
    try:
        validate(fields,SCHEMA)
    except ValidationError as error:
        raise ValueError("정비 입력 형식이 올바르지 않습니다.") from error
    if any(fields[k] is None for k in FIELDS) or not baseline:
        raise ValueError("누락된 항목과 기준일을 확인해 주세요.")
    last=date.fromisoformat(fields["last_service_date"])
    if not baseline<=last<=now or fields["last_service_odometer_km"]>fields["current_odometer_km"]:
        raise ValueError("기준일·정비일·현재 날짜와 주행거리 순서를 확인해 주세요.")
    action=fields["service_type"]
    return dict(item_key="fixture",action=action,current={"odometer_km":fields["current_odometer_km"],"on":now.isoformat()},
                baseline={"odometer_km":0,"on":baseline.isoformat()},
                history={"state":"recorded","item_key":"fixture","action":action,"initial_completed":True,
                         "last_periodic":{"odometer_km":fields["last_service_odometer_km"],"on":last.isoformat()}},
                conditions={"1":fields["driving_condition"]=="severe","2":False})
