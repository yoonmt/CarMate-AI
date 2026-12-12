"""Conservative catalog matching and retrieval relevance for Korean questions."""
import re
import unicodedata
from question_policy import model_years

KINDS=("word","ngram","synonym","score","combined")
STOP={"있나요","알려주세요","어떻게","무엇","어디","방법","그거","차량","기능","으로","에서",
      "하려면","언제","둘다","둘","순서","경우","해요","되나요","해주세요","하고","가능"}
ALIASES={"헤드램프":"전조등","헤드라이트":"전조등","오토":"auto","타이어압":"공기압",
         "카메라":"화면","시각":"시간","예약충전":"충전","꺼지":"끄","닫히":"끄",
         "표시되":"켜","열리":"켜","종료":"끄"}
MAKERS={"bmw":["비엠더블유"],"기아":["kia","기아자동차"],"현대자동차":["hyundai","현대"],
        "폭스바겐":["volkswagen","vw"],"lexus":["렉서스"],"mercedes_benz":["벤츠","메르세데스"],
        "toyota":["토요타","도요타"],"tesla":["테슬라"],"audi":["아우디"]}
EXTRA={"5시리즈":"5 Series","3시리즈":"3 Series","5시리즈세단":"5 Series",
       "아반떼":"아반떼","elantra":"아반떼","k5":"K5"}
COMMON={"ev","hev","phev","ice","kr","기타","모델","전기차","트럭","코치","마스터","프라이드",
        "엑센트","클릭","소울","스파크","넥스트","아크","볼트","모닝","캐스퍼","라이트","쏠라티"}
def norm(s):
    return unicodedata.normalize("NFKC",str(s)).casefold()

def compact(s):
    return re.sub(r"[\s_.-]+","",norm(s))

def pattern(name):
    s=re.escape(norm(name).strip())
    s=re.sub(r"\\[\s_.-]",lambda _:r"[\s_.-]*",s)
    return re.compile(r"(?<![a-z0-9])"+s+r"(?![a-z0-9])",re.I)

class Registry:
    def __init__(self,catalog):
        self.catalog=catalog
        makers={}
        models={}
        for v in catalog.families.values():
            mid=v["manufacturer_id"]
            names=[v["manufacturer"],mid,*MAKERS.get(mid,[])]
            makers.setdefault(mid,set()).update(names)
            for model in [v["model"],*v.get("aliases",[])]:
                key=compact(model)
                if len(key)>1 and key not in COMMON and not key.isdecimal():
                    models.setdefault(model,set()).add(v["vehicle_id"])
        for name,canonical in EXTRA.items():
            matches={v["vehicle_id"] for v in catalog.families.values() if compact(v["model"])==compact(canonical)}
            if matches:
                models.setdefault(name,set()).update(matches)
        for alias,mid in catalog.manufacturer_aliases.items():
            makers.setdefault(mid,set()).add(alias)
        for mid,names in MAKERS.items():
            if mid not in makers:
                makers[mid]=set(names)|{mid}
        self.makers=[(mid,pattern(name)) for mid,names in makers.items() for name in names if len(name)>1]
        self.models=sorted([(name,ids,pattern(name)) for name,ids in models.items()],key=lambda x:-len(x[0]))
        self.gens={p["generation_id"] for p in catalog.profiles.values()
                   if p.get("generation_id") and re.fullmatch(r"[a-z]{1,4}\d{1,2}[a-z]?",p["generation_id"])}

    def mismatch(self, question, profile, demo, demo_name="모래길 X1"):
        q=norm(question)
        years=model_years(q)
        if years and (demo or years!={profile.get("model_year")}):
            return True
        if not demo and pattern(demo_name).search(q):
            return True
        makers={m for m,p in self.makers if p.search(q)}
        vid=profile.get("vehicle_id")
        maker=profile.get("manufacturer_id")
        if makers and (demo or any(m!=maker for m in makers)):
            return True
        spans=[]
        for _,ids,p in self.models:
            for match in p.finditer(q):
                if (match.start() and q[match.start()-1].isalnum() and
                        re.fullmatch(r"[가-힣]+",match[0])):
                    continue
                if any(a<=match.start() and match.end()<=b for a,b in spans):
                    continue
                spans.append(match.span())
                if demo or vid not in ids:
                    return True
        return any(pattern(g).search(q) and (demo or g!=profile.get("generation_id")) for g in self.gens)

def words(s, stem=False):
    terms=re.findall(r"[가-힣]+|[a-z0-9]+",norm(s))
    if stem:
        terms=[re.sub(r"(?:으로|에서|에게|라도|부터|까지|이며|하면|하는|은|는|이|가|을|를|에|의|도|와|과|만)$","",t)
               if len(t)>2 else t for t in terms]
    return {t for t in terms if len(t)>1 and t not in STOP}

def expand(s):
    s=norm(s)
    return s+" "+" ".join(v for k,v in ALIASES.items() if k in s)

def grams(text):
    return {t[i:i+2] for t in words(text,True) for i in range(len(t)-1)}

def related(question,hits,method="combined"):
    if not hits:
        return False
    q=words(question,True)
    original=words(question)
    extended=words(expand(question),True)
    qa=grams(question)
    for r in hits:
        title=r["title"]+" "+r["section"]
        h=title+" "+r["text"]
        ng=len(qa & grams(h))/max(1,len(qa))
        synonym=extended & words(expand(h),True)
        score=float(r.get("score",0))
        checks={"word":bool(original & words(h)), "ngram":ng>=.3 and len(qa)>=3,
                "synonym":bool(synonym),"score":score>=.054,
                "combined": bool(q and (len(synonym)>=2 or
                             (synonym and (synonym & words(expand(title),True) or ng>=.28))))}
        if checks[method]:
            return True
    return False

def split_needs(question):
    match=re.search(r"(?P<a>켜(?:는|고|기|려면)|열(?:는|고|기|려면)|시작(?:하는|하고|하기))"
                    r"(?:\s*방법)?\s*(?:과|와|및|,|그리고)?\s*"
                    r"(?P<b>끄(?:는|고|기|려면)|닫(?:는|고|기|으려면)|종료(?:하는|하고|하기))",question)
    if match:
        anchor=question[:match.start()].strip()
        if anchor:
            a="켜는" if match["a"].startswith("켜") else "여는" if match["a"].startswith("열") else "시작하는"
            b="끄는" if match["b"].startswith("끄") else "닫는" if match["b"].startswith("닫") else "종료하는"
            return [anchor+" "+a+" 방법",anchor+" "+b+" 방법"]
    return [question]

def candidates_for_need(need,hits):
    """Require verb-role markers for paired on/off requests."""
    on=bool(re.search(r"켜|열|시작",need))
    off=bool(re.search(r"끄|닫|종료",need))
    if on==off:
        return hits
    pattern_=r"닫|꺼|종료|끄|해제|취소|중지" if off else r"켜|열|시작|표시됩|표시합니다|설정합니다|활성화|예약합니다"
    selected=[]
    for h in hits:
        sentences=[s for s in re.split(r"(?<=[.!?。])\s+|\n",h["text"]) if re.search(pattern_,s) and len(words(need,True) & words(s,True))>=2
                   and (off or not re.search(r"끄려|닫으려|해제하려|취소하려|중지하려",s))]
        if sentences:
            selected.append(dict(h,text=" ".join(sentences)))
    return selected





