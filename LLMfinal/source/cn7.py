"""Verified CN7 profile and official link metadata, without loading document contents."""
MANUAL_ID = "hyundai_cn7_2025"
PORTAL = "https://ownersmanual.hyundai.com/manual/%EC%95%84%EB%B0%98%EB%96%BC?countryCode=A99&langCode=ko_KR&projCode=CN7&year=2025"
PDF = "https://ownersmanual.hyundai.com/full_pdf/CN7/2025/ko_KR"
SPECS = "https://www.hyundai.com/contents/repn-car/catalog/avante-2025-price.pdf"
PROFILES = {
    "CN7-2025-1": ("smartstream_g1_6", "ivt", "가솔린 Smartstream G1.6 · IVT"),
    "CN7-2025-2": ("1_6_lpi", "6at", "LPG 1.6 LPi · 6단 자동"),
}

def cn7_spec(catalog, profile):
    expected = PROFILES.get(profile)
    spec = catalog.profiles.get(profile, {})
    if not expected or tuple(spec.get(k) for k in (
        "manufacturer_id","vehicle_id","generation_id","model_year","market","powertrain_id",
        "engine_id","transmission_id"
    )) != ("현대자동차","D001","cn7",2025,"KR","ice",*expected[:2]):
        return None
    return expected[2]

def manual_card(catalog, documents, profile):
    spec = cn7_spec(catalog, profile)
    doc = documents.get(MANUAL_ID, {})
    if (not spec or doc.get("official_url") != PDF or doc.get("model_year") not in (2025,"2025") or doc.get("market")!="KR"
            or doc.get("document_kind")!="owner_manual" or doc.get("pages")!=444):
        return None
    verified = any(
        link.get("vehicle_profile_id")==profile and link.get("manual_id")==MANUAL_ID
        and link.get("applicability_verified") is True and link.get("sha256")==doc.get("sha256")
        and PDF in link.get("official_evidence",[]) and SPECS in link.get("official_evidence",[])
        for link in catalog.links
    )
    if not verified or not doc.get("sha256"):
        return None
    return {"vehicle":"현대 아반떼 CN7 · 국내 2025년형","spec":spec,"title":"한국어 취급설명서",
            "edition":"2025년형 한국어판 · 별도 판본 번호 미확인",
            "pages":doc["pages"],"portal":PORTAL,"pdf":PDF,"manual_id":MANUAL_ID}
