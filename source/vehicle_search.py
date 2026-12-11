"""Search catalogue labels without changing vehicle or document identity."""
import unicodedata

# Search aliases only. Profiles and applicability are always looked up by ID.
MODEL_ALIASES = {"D001": ("Avante",)}
DOMESTIC = {"현대자동차","기아","제네시스","kgm","르노코리아","쉐보레","쉐보레_한국gm","타타대우모빌리티","기타_국내_제작사"}

def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKC", str(value or "")).casefold() if c.isalnum())

def vehicle_group(family):
    return "국산차" if str(family["vehicle_id"]).startswith("D") or family["manufacturer_id"] in DOMESTIC else "수입차"

def search(catalog, query, group="전체"):
    key = normalize(query)
    profiles = {}
    for profile in catalog.profiles.values():
        profiles.setdefault(profile["vehicle_id"], []).append(profile)
    ranked = []
    for f in catalog.families.values():
        if group != "전체" and vehicle_group(f) != group:
            continue
        vid = f["vehicle_id"]
        make = f["manufacturer_id"]
        makers = {make, f["manufacturer"], *(a for a, target in catalog.manufacturer_aliases.items() if target == make)}
        models = {f["model"], *f.get("aliases", []), *MODEL_ALIASES.get(vid, ())}
        generations = {p["generation_id"] for p in profiles.get(vid, [])}
        labels = {normalize(v) for v in makers | models | generations if v}
        labels.update(normalize(f"{m} {v}") for m in makers for v in models | generations if v)
        if key and not any(key in v for v in labels):
            continue
        rank = 0 if key in labels else 1 if any(v.startswith(key) for v in labels) else 2
        ranked.append((rank, f["manufacturer"], f["model"], vid, f))
    return [row[-1] for row in sorted(ranked, key=lambda row: row[:-1])]

def options_at(profiles, field):
    return sorted({p[field] for p in profiles},key=lambda x:(x is None,str(x)))

def feature_status(demo, visual, usable, manual_status=None, has_profile=True):
    available = "이용 가능"
    hold = "이용 범위 확인 필요" if manual_status else "준비 중" if has_profile else "자료 미확보"
    return {
        "경고등 이미지 후보": "후보 분석 가능" if visual else "준비 중",
        "공식 경고등 설명": available if usable["warning"] else "자료 미확보" if demo else hold,
        "매뉴얼 질의응답": "검토된 가상 원문 후보" if demo else "제조사 링크 확인",
        "소모품 관리": "제한적 이용 · 가상 규칙" if demo else available if usable["maintenance"] else hold,
    }
