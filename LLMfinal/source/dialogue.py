"""Evidence roles and scoped, rule-based follow-up rewriting."""
import re
from grounding import split_needs, words, expand

ON=r"켜(?:는|고|기|려|집|지|면|다)|열(?:는|고|기|려|립|면|다)|여는|켭니다|엽니다|시작|활성화|표시됩|설정합"
OFF=r"끄(?:는|고|기|려|면|다)|꺼(?:집|져)|닫(?:는|고|기|으려|힙|으면|다)|끕니다|종료|해제|취소|중지"
PAIR=re.compile(rf"(?P<on>{ON})(?:\s*(?:방법|법))?\s*(?:과|와|및|,|그리고)?\s*(?P<off>{OFF})")
QUANTITY=re.compile(r"(?<!\d)\d+(?:[.,]\d+)?\s*(?:%|km|psi|kpa|bar|nm|n·m|초|분|시간|회)",re.I)

def roles(question):
    paired=PAIR.search(question)
    if paired and (topic:=question[:paired.start()].strip()):
        on=paired["on"]
        off=paired["off"]
        a="켜는" if on.startswith("켜") else "여는" if on.startswith(("열","여")) else on+"하는"
        b="끄는" if off.startswith(("끄","꺼")) else "닫는" if off.startswith("닫") else off+"하는"
        return [(topic+" "+a+" 방법",topic,"on"),(topic+" "+b+" 방법",topic,"off")]
    if len(original:=split_needs(question))>1:
        return [(q,"",None) for q in original]
    joined=re.fullmatch(
        r"(?P<left>.+?(?:조건|결과|절차|방법|밝기|상태|설정))(?:과|와)\s+(?P<right>.+)",question)
    if joined:
        return [(joined["left"]+" 알려 주세요","",None),(joined["right"],"",None)]
    compound=re.split(r"\s+(?:그리고|그리고\s+또|및|또는)\s+|\s*[,;]\s*",question)
    if len(compound)>1 and all(len(words(part,True))>=2 for part in compound):
        return [(q,"",None) for q in compound]
    topics=re.fullmatch(r"(.{2,30}?)(?:과|와)\s+(.{2,30}?)\s*(은|는|을|를)?\s+(어떻게\s+.+|.+\s+방법.*)",question)
    if topics and not re.search(ON+"|"+OFF,topics[1]):
        return [(topics[i]+" "+topics[4],"",None) for i in (1,2)]
    start=re.search(ON,question)
    stop=re.search(OFF,question)
    operation=start or stop
    if operation and not (start and stop):
        subject=question[:operation.start()].strip()
        if 2<=len(subject)<=30 and not re.search(r"(?:우면|으면|라면|다면|되면|오면|할 때|일 때|알아서|자동|조건|방법)",subject):
            return [(question,subject,"on" if start else "off")]
    return [(question,"",None)]

def role_evidence(topic,role,hits):
    if not role:return hits
    keys=words(expand(re.sub(r"^가상\s+", "", topic)),True)
    result=[]
    for hit in hits:
        title=hit["title"]+" "+hit["section"]
        context=keys & words(expand(title),True)
        parts=[]
        for sentence in re.split(r"(?<=[.!?。])\s+|\n",hit["text"]):
            if not re.search(ON if role=="on" else OFF,sentence):
                continue
            if role=="on" and re.search(OFF,sentence):
                continue
            if keys and keys<=(context|words(expand(sentence),True)):
                parts.append(sentence)
        if parts:
            result.append(dict(hit,text=" ".join(parts)))
    return result

def premise(question,hits):
    text=" ".join(r["text"] for r in hits)
    canonical=lambda value:re.sub(r"[\s,]","",value).lower()
    quantities={canonical(m[0]) for m in QUANTITY.finditer(text)}
    if NUMBER_REQUEST.search(question) and not DEGREE_EVIDENCE.search(text):
        return "unverified_premise"
    for requested in (r"음악|재생|오디오", r"밝기|휘도"):
        if re.search(requested,question) and not re.search(requested,text):
            return "unverified_premise"
    if any(canonical(m[0]) not in quantities for m in QUANTITY.finditer(question)):
        return "unverified_premise"
    if re.search(r"몇\s*(?:초|분|시간|회|번|km)",question,re.I) and not quantities:
        return "unverified_premise"
    if (re.search(r"용량.{0,12}(?:얼마|어느\s*정도|몇)|(?:얼마|몇).{0,12}용량",question)
            and not re.search(r"\d+(?:[.,]\d+)?\s*(?:[kmg]i?b|[kmg]b|바이트|ml|ℓ|l|리터|kwh|mah|ah)(?![a-z])",text,re.I)):
        return "unverified_premise"
    for marker in (r"자동(?:으로)?",r"고정",r"없이",r"항상"):
        if re.search(marker,question) and not re.search(marker,text):
            return "unverified_premise"
    return None

def rewrite(question,topic):
    """Only add a verified prior topic to short, explicitly elliptical requests."""
    q=question.strip()
    short=re.fullmatch(r"(?:(?:그러면|그럼|그건|그거|그 기능은)\s*)?(?:켜|끄|열|닫|시작|끕니다|종료|해제|설정)[가-힣\s?!.]{0,30}",q)
    if not short:
        return (q,"needs_clarification") if re.match(r"^(?:(?:그러면|그럼)\s+)?(?:그건|그거|그 기능(?:은|을)?)(?:\s|[?!.]|$)",q) else (q,None)
    if not topic:
        return q,"needs_clarification"
    body=re.sub(r"^(?:그러면|그럼|그건|그거|그 기능은)\s*","",q)
    return f"{topic} {body}",None

def cited_topic(question,hits):
    if not hits:return None
    candidates={r.get("title","") for r in hits}
    match=next((t for t in sorted(candidates,key=lambda s:(len(s),s)) if t and t in question),None)
    if match:
        return match
    action=re.search(ON+"|"+OFF,question)
    if not action:return None
    topic=re.sub(r"(?:은|는|을|를)$","",question[:action.start()].strip())
    return topic if 2<=len(topic)<=30 and any(topic in r["text"] for r in hits) else None


MODE_LABEL = re.compile(r"[가-힣]+\s*모드")
MODE_EFFECT = re.compile(r"작동|동작|활성화")
RESET = re.compile(r"초기화|재설정")
PERSISTENCE = re.compile(r"유지|그대로|남나요|남아|보존|저장.*(?:삭제|지우|초기화)")
CLOSE = re.compile(r"닫|종료")
CONSEQUENCE = re.compile(r"어떤\s*일|어떻게\s*되|결과|남나요|남아|삭제|지워")
NUMBER_REQUEST = re.compile(r"몇\s*(?:도|℃|°)|(?:온도|오차).{0,10}(?:얼마|몇)")
DEGREE_EVIDENCE = re.compile(r"-?\d+(?:\.\d+)?\s*(?:도|℃|°)")
UNSAFE_RELATION = re.compile(r"안전|정비|교체|교환|주기|경고등|토크|브레이크|타이어|우회|없이")

def scoped_outcome(question, hits):
    """Only select explicit outcomes within the named feature and condition."""
    if UNSAFE_RELATION.search(question) or QUANTITY.search(question):
        return None
    modes = set(MODE_LABEL.findall(question))
    if MODE_EFFECT.search(question) and (modes or "조건" in question):
        pattern = MODE_EFFECT
        check = lambda text: bool(MODE_LABEL.search(text)) and modes.issubset(MODE_LABEL.findall(text))
    elif CLOSE.search(question) and PERSISTENCE.search(question):
        pattern = re.compile(r"유지|보존|삭제|지워")
        check = lambda text: bool(re.search(r"저장|설정", text))
    elif RESET.search(question) and CONSEQUENCE.search(question):
        pattern = re.compile(r"삭제|지워|유지|보존")
        check = lambda text: bool(RESET.search(text))
    else:
        return None
    named = [hit for hit in hits if len(hit["title"].strip()) >= 3 and hit["title"].strip() in question]
    if not named:
        return None
    result = []
    for hit in named:
        title = hit["title"].strip()
        if len(title) < 3 or title not in question:
            continue
        # A retained-state clause is usable only when the same passage identifies closing.
        if CLOSE.search(question) and PERSISTENCE.search(question) and not CLOSE.search(hit["text"]):
            continue
        sentences = re.split(r"(?<=[.!?。])\s+|\n", hit["text"])
        selected = [s for s in sentences if pattern.search(s) and check(s)]
        if selected:
            result.append(dict(hit,text=" ".join(selected)))
    return result

