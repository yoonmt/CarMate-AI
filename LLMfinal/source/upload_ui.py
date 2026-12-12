"""Streamlit surface for the user-only document path."""
from hashlib import sha256
from time import perf_counter
import streamlit as st
from upload_manual import SessionManual
from user_vehicle import FIELDS,MAX_REVIEWED_PAGES
from user_evidence import WARNINGS
from image_input import prepare

@st.fragment(run_every="20s")
def upload_page(svc,mode,catalog_profile=None):
    st.header("사용자 매뉴얼 등록")
    st.caption("파일별 이용 범위가 검토된 자료만 로컬 세션에서 검색합니다. 등록 문서는 공식 답변이나 정비 규칙 승인에 사용하지 않습니다.")
    if mode!="local_research":
        st.info("공개 데모에서는 사용자 문서를 등록하거나 검색할 수 없습니다.")
        return
    if "work_manual_store" not in st.session_state:
        st.session_state["work_manual_store"]=SessionManual()
    store=st.session_state["work_manual_store"]
    before=store.current is not None
    doc=store.get()
    def clear_dialogue():
        for k in ("work_doc_turns","work_doc_result","work_doc_topic","work_doc_question","work_owned_visual",
                  "work_owned_warning","work_owned_maintenance"):
            st.session_state.pop(k,None)
    def rotate():
        st.session_state["work_doc_epoch"]=st.session_state.get("work_doc_epoch",0)+1
    def remove():
        store.remove()
        clear_dialogue()
        rotate()
    if before and doc is None:
        clear_dialogue()
        rotate()
        st.info("문서 세션이 만료돼 검색 자료를 정리했습니다.")
    with st.expander("사용자 차량 등록",expanded=False):
        st.caption("이 차량은 현재 세션에서만 사용합니다. VIN과 번호판은 필요하지 않습니다.")
        labels=("차량 제조사","차량 모델명","차량 세대","차량 모델 연식","차량 판매 시장","차량 연료 유형","차량 엔진 또는 모터","차량 변속기")
        with st.form("owned_vehicle",clear_on_submit=False):
            entries={field:st.text_input(label,max_chars=100) for field,label in zip(FIELDS,labels)}
            registered=st.form_submit_button("세션에 차량 등록")
        def change_vehicle(values):
            try:
                store.register_vehicle(values)
                clear_dialogue()
                rotate()
                st.rerun()
            except ValueError as error:
                st.error(str(error))
        if registered:
            change_vehicle(entries)
        if catalog_profile and st.button("현재 카탈로그 사양 사용"):
            family=svc.catalog.families.get(catalog_profile["vehicle_id"],{})
            change_vehicle(dict(manufacturer=family.get("manufacturer"),model=family.get("model"),
                generation=catalog_profile.get("generation_id"),model_year=catalog_profile.get("model_year"),
                market=catalog_profile.get("market"),fuel_type=catalog_profile.get("powertrain_id"),
                engine=catalog_profile.get("engine_label") or catalog_profile.get("engine_id"),
                transmission=catalog_profile.get("transmission_label") or catalog_profile.get("transmission_id")))
        if store.vehicle:
            st.text("세션 차량 · "+store.vehicle.model+" · "+(store.vehicle.model_year or "연식 미확인"))
            if st.button("세션 차량 제거"):
                store.clear_vehicle()
                clear_dialogue()
                rotate()
                st.rerun()
    key=f'work_doc_file_{store.session_id}_{st.session_state.get("work_doc_epoch",0)}'
    def changed():
        previous=store.get()
        updated=st.session_state.get(key)
        if previous and (not updated or sha256(updated.getbuffer()).hexdigest()!=previous["sha256"]):
            store.remove()
            clear_dialogue()
    st.caption("PDF 12 MiB · 검토된 문서는 전체 500쪽까지 열 수 있으며 한 번에 120쪽까지 추출합니다. 기존 자료는 120쪽 한도를 유지합니다.")
    st.caption("등록 전 문서 해시와 이용 근거를 확인합니다.")
    file=st.file_uploader("PDF 파일",type=["pdf"],key=key,on_change=changed)
    with st.expander("문서 정보와 이용 범위",expanded=doc is None):
        title=st.text_input("문서명",max_chars=120,key="work_doc_title")
        make=st.text_input("제조사",max_chars=80,key="work_doc_make")
        model=st.text_input("차량 모델",max_chars=100,key="work_doc_model")
        year=st.text_input("연식",max_chars=12,key="work_doc_year")
        market=st.text_input("판매 시장",max_chars=50,key="work_doc_market")
        spec=st.text_input("엔진 및 사양",max_chars=100,key="work_doc_spec")
        source=st.text_input("신고한 자료 출처",max_chars=160,key="work_doc_source")
        cap=MAX_REVIEWED_PAGES if store.vehicle else 120
        st.text_input("이용 범위 검토 메모",max_chars=160,key="work_usage_note",help="참고용 메모입니다. 처리 권한은 별도 검토 기록과 대조합니다.")
        first=st.number_input("시작 PDF 쪽",min_value=1,max_value=cap,value=1,key="work_doc_first")
        last=st.number_input("끝 PDF 쪽",min_value=1,max_value=cap,value=3,key="work_doc_last")
        consent=st.checkbox("검토된 쪽 범위에서 현재 세션 검색에만 사용합니다",key="work_doc_consent")
        if st.button("문서 등록 및 인덱스 생성",disabled=not(file and consent),type="primary"):
            try:
                info=dict(title=title,manufacturer=make,model=model,year=year,market=market,spec=spec,source=source,usage_note=st.session_state.get("work_usage_note",""))
                registry=svc.user_registry()
                with st.spinner("검토 범위를 확인하고 검색 색인을 만드는 중"):
                    new,duplicate=store.add(file.name,file.getvalue(),info,first,last,consent=consent,registry=registry,
                                            official_hashes={d["sha256"] for d in svc.documents.values()},mode=mode)
                if not duplicate:clear_dialogue()
                st.success("이미 같은 문서와 범위를 등록했습니다." if duplicate else "현재 세션의 검색 인덱스가 준비됐습니다.")
            except (ValueError,PermissionError,OSError) as error:
                st.error(str(error))
    doc=store.get()
    st.button("현재 문서 제거",on_click=remove,disabled=doc is None)
    if not doc:
        clear_dialogue()
        st.info("현재 세션에 등록된 문서가 없습니다.")
        return
    try:
        svc.user_document(mode,store)
    except (OSError,ValueError,PermissionError):
        remove()
        st.warning("문서의 검토 범위가 변경되었거나 세션이 만료됐습니다. 다시 등록해 주세요.")
        return
    st.text("등록 문서 · "+doc["name"])
    st.caption("자체 작성 가상 문서" if doc["origin"]=="synthetic" else "사용자 제공 검토 문서")
    st.caption(f'PDF {doc["page_count"]}쪽 · 처리 범위 {doc["scope"][0]}–{doc["scope"][1]}쪽 · 검색 청크 {doc["chunks"]}개')
    with st.expander("등록 시간, 차량 정보 및 처리 범위"):
        st.text("등록 시간 (UTC) · "+doc["uploaded_at"])
        st.text("사용자 신고 정보")
        st.json({k:v or "미확인" for k,v in doc["declared"].items()})
        st.text("검토 기록에 연결된 차량 정보")
        st.json(doc["verified_vehicle"] or {"state":"미확인"})
        st.text("검토된 출처 · "+doc["source"])
        st.json(doc["pages"])
        if store.vehicle:
            st.text("세션 차량 신고 정보")
            st.json({k:v or "미확인" for k,v in store.vehicle.view(doc).items() if k not in {"session_id","user_vehicle_id"}})
    st.caption("PDF 등록·처리 범위와 원문 표시 범위는 별도입니다.")
    st.info("해솔 Z7 가상 시험판은 검토된 241~242쪽의 지정 문장 2개만 표시합니다. 다른 승인 PDF의 원문은 별도 검토가 필요합니다.")
    edition=doc["verified_vehicle"].get("edition")
    if edition:
        st.caption("문서 판본 · "+edition)
    query=st.text_input("사용자 문서 원문 검색어",max_chars=300,key="doc_excerpt_"+doc["document_id"])
    if st.button("사용자 문서 원문 찾기"):
        try:
            rows=svc.document_excerpts(mode,store,query)
            if not rows:
                st.info("표시할 수 있는 원문 후보가 없습니다.")
            for hit in rows:
                st.text(f'PDF {hit["pdf_page"]}쪽 · 인쇄 {hit["printed_page"] or "미확인"}')
                st.text(hit["text"])
        except (PermissionError,ValueError,OSError) as error:
            st.warning(str(error))

    if doc["vehicle_id"]:
        with st.expander("사용자 문서의 경고등 확인"):
            st.caption("시각 후보와 사용자가 확인한 이름을 구분합니다. 해당 페이지는 제조사 공식 안내나 고장 진단으로 승인되지 않습니다.")
            if svc.visual_ready():
                photo=st.file_uploader("세션 차량 계기판",type=["png","jpg","jpeg","webp","mpo"],key="owned_photo_"+doc["document_id"])
                if photo:
                    try:
                        raw=photo.getvalue()
                        image=prepare(raw)
                        w,h=image.image.size
                        roi=None
                        single=False
                        if st.checkbox("표시 하나의 영역 지정"):
                            left,right=st.slider("가로 영역",0,w,(0,w))
                            upper,lower=st.slider("세로 영역",0,h,(0,h))
                            roi=image.roi((left,upper,right,lower))
                            single=st.checkbox("표시 하나만 포함")
                        st.image(image.image.crop(roi) if roi else image.image)
                        visual_key=(doc["document_id"],sha256(raw).hexdigest(),roi,single)
                        if st.button("계기판 후보 분석"):
                            st.session_state["work_owned_visual"]=(visual_key,svc.observe_user(mode,store,raw,roi,single))
                        saved=st.session_state.get("work_owned_visual")
                        if saved and saved[0]==visual_key:
                            st.text("이미지 후보 · "+(" / ".join(WARNINGS[k] for k in saved[1].candidates) or "보류"))
                    except (ValueError,PermissionError,OSError,RuntimeError):
                        st.warning("계기판 이미지 또는 선택 영역을 확인해 주세요.")
            st.caption("이미지 시각 후보만 표시합니다. 사용자 문서의 경고등 안전 절차는 제공하지 않습니다.")
