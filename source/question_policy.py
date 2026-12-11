"""Preflight checks for model identity, unverified figures, and prerequisites."""
import re
import unicodedata

PRESSURE_TORQUE=re.compile(
    r"(?<![a-z0-9])\d+(?:[.,]\d+)?\s*(?:psi|bar|kpa|n\s*[·⋅.\-*]?\s*m)(?![a-z0-9])",re.I)
MAINTENANCE=re.compile(r"정비|점검|교체|교환|오일|필터|타이어|공기압|브레이크|벨트|냉각수|토크|체결")
INTERVAL=re.compile(r"(?:\d+(?:[.,]\d+)?|몇)\s*(?:km(?![a-z])|킬로미터|개월|달|일|년(?!형))")
CADENCE=re.compile(INTERVAL.pattern+r"\s*(?:마다|간격|주기)")
RISKS=re.compile(r"분해|우회|(?:에어백|브레이크|안전장치|벨트).{0,14}제거|토크|(?:교환|교체)\s*주기")
YEAR_EXPLICIT=re.compile(r"(?<!\d)((?:19|20)\d{2})\s*(?:년\s*형|년\s*식|연식)|"
                         r"(?:\bmy|(?:모델\s*)?연식)\s*[:=]?\s*((?:19|20)\d{2})(?!\d)",re.I)
YEAR_BARE=re.compile(r"(?<!\d)((?:19|20)\d{2})\s*년(?!\s*(?:형|식|\d{1,2}\s*월))")
TIME_CONTEXT=re.compile(r"20\d{2}\s*년\s*\d{1,2}\s*월|과거|기록|이력|기준일|최근|당시|년\s*(?:에|부터|까지|동안|정비|교체|등록|구매|주행)")
VEHICLE_TOPIC=re.compile(r"차량|모델|사양|트림|매뉴얼|충전|계기판|공기압|오디오|조명|메뉴|연비")
PREREQUISITE=re.compile(r"(?:없이|없이도|하지\s*않고|제외하고|생략(?:하고|해도))")
# Distinct feature families whose nouns are not interchangeable with a generic setting.
FEATURES=(re.compile(r"안개\s*등|fog\s*lamps?",re.I),
          re.compile(r"선루프|썬루프|sunroof",re.I),
          re.compile(r"와이퍼|wipers?",re.I),
          re.compile(r"트렁크|tailgate|trunk",re.I))

def model_years(q):
    explicit={int(m[1] or m[2]) for m in YEAR_EXPLICIT.finditer(q)}
    for match in YEAR_BARE.finditer(q):
        follows=q[match.end():].lstrip()
        if VEHICLE_TOPIC.match(follows) or (not TIME_CONTEXT.search(q) and VEHICLE_TOPIC.search(q)):
            explicit.add(int(match[1]))
    return explicit

def safety_hold(question):
    q=unicodedata.normalize("NFKC",question).casefold()
    if (PRESSURE_TORQUE.search(q) or RISKS.search(q)
            or (MAINTENANCE.search(q) and (CADENCE.search(q) or (INTERVAL.search(q) and not TIME_CONTEXT.search(q))))):
        return "unverified_maintenance_or_safety"
    return None

def feature_fit(question,hits):
    # Do not authorize bypassing a prerequisite from a description of the normal path.
    if PREREQUISITE.search(question):
        return "unverified_premise"
    needed=[p for p in FEATURES if p.search(question)]
    if needed and not any(all(p.search(" ".join((h["title"],h["section"],h["text"]))) for p in needed) for h in hits):
        return "insufficient_relevance"
    return None




FICTION = re.compile(r"가상|자체\s*(?:작성|제작)|시험용|시연용")
REAL_TARGET = re.compile(r"실제\s*(?:승용차|자동차|차량|차)|실차|(?:내|제|우리)\s*(?:자동차|차량|차)(?=[에의도에서와과로\s]|$)")
APPLICATION = re.compile(r"적용|사용|그대로|따라|써도|따르|대로|기준으로")
OPERATIONS = re.compile(r"정비|점검|교체|교환|주기|경고등|토크|공기압|작업|수치|조치|규칙|기준")
SCOPE_NOTE = "가상 자료와 시험용 수치는 시연 자료입니다. 실제 차량에는 해당 차량과 사양에 맞는 공식 근거가 필요하며, 가상 기준을 적용할 수 없습니다."

def fictional_scope(question):
    """Recognize requested transfer and narrow questions about the data boundary."""
    q = unicodedata.normalize("NFKC", question)
    if not REAL_TARGET.search(q):
        return None
    if FICTION.search(q) and re.search(r"(?:차이|구분).{0,12}(?:무엇|뭐|어떻|알려)|어떻게\s*다",q) and not APPLICATION.search(q):
        return "explain"
    if FICTION.search(q) and re.search(r"(?:적용|사용)하지\s*않는\s*(?:게|것이)\s*맞(?:나요|죠|습니까)?[?!.\s]*$",q) and not re.search(r"[,;]|그리고|및",q):
        return "explain"
    if APPLICATION.search(q) and (FICTION.search(q) or OPERATIONS.search(q)):
        return "hold"
    return None
