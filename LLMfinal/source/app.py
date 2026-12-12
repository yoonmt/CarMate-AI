"""CarMate AI local Streamlit app."""
from datetime import date
from html import escape
from pathlib import Path
from time import perf_counter
from hashlib import sha256
from PIL import Image, ImageDraw
from image_input import detector_size, original_region, prepare
import streamlit as st
from streamlit.components.v1 import html as theme_initializer
from service import (Service, DEMO, WARNING, ITEMS, ExcerptInputError,
                     ExcerptScopeHold, reset_scope, selection_scope)
from upload_ui import upload_page
from vehicle_search import feature_status,options_at,search
import logging
from deployment import research_allowed
import cn7_ui
from warning_meanings import SYMBOLS

def ui_icon(name):
    path=Path(__file__).with_name("static")/"icons"/(name+".svg")
    if not path.is_file():
        return ""
    return '<span class="cm-icon" aria-hidden="true">'+path.read_text("utf8")+'</span>'

def page_heading(title,icon):
    st.header(title)

st.set_page_config(page_title="CarMate AI",layout="wide")
st.markdown("<style>"+Path(__file__).with_name("theme.css").read_text("utf8")+"</style>",unsafe_allow_html=True)
if st.context.theme.type == "dark":
    st.markdown('<span class="g2-dark" aria-hidden="true"></span>',unsafe_allow_html=True)

if not research_allowed(st.get_option("server.address"),st.context.headers):
    st.error("연구 화면은 이 컴퓨터에서만 열 수 있습니다.")
    st.stop()

# Streamlit 1.51 defaults to the OS theme even with theme.base set.
# Initialize its native per-path preference once, then respect the user's choice.
theme_initializer("""<script>
const host = window.parent;
const url = new URL(host.location.href);
const key = "stActiveTheme-" + url.pathname + "-v1";
const choice = url.searchParams.get("appearance");
const cached = host.localStorage.getItem(key);
const previous = cached ? JSON.parse(cached).name : null;
const requested = choice === "dark" ? "Dark" : "Light";
const automatic = !previous || previous === "Custom Theme Auto" || previous === "Use system setting";
if (choice === "light" || choice === "dark" || automatic) {
    host.localStorage.setItem(key, JSON.stringify({name: requested}));
    url.searchParams.delete("appearance");
    host.history.replaceState(null, "", url);
    if (previous !== requested && (!automatic || host.matchMedia("(prefers-color-scheme: dark)").matches || requested === "Dark")) {
        host.location.reload();
    }
}
</script>""",height=0)

@st.cache_resource
def backend():
    return Service()

svc=backend()
session = st.session_state
NAV = {"경고등 분석":"경고등 확인", "매뉴얼 원문 검색":"내 차에 질문하기", "소모품 관리":"소모품 관리"}
RESEARCH_PAGES = ("차량별 지원 현황", "데이터 및 출처", "사용자 매뉴얼 등록")
def go(target):
    session["nav"] = target

def clear_work():
    store = session.get("work_manual_store")
    if store is not None:
        store.clear_vehicle()
    for key in tuple(session):
        if key.startswith("work_") or key.startswith("pick_") or key in {"profile_quick", "vehicle_method"}:
            del session[key]
    session.pop("scope", None)

def commit_vehicle(vehicle_data):
    if vehicle_data != session.get("selected_vehicle"):
        clear_work()
    session["selected_vehicle"] = vehicle_data or (None,None,"등록된 차량이 없습니다")
    go("홈")

def toggle_research(enabled):
    if enabled != session.get("research_view", False):
        clear_work()
    session["research_view"] = enabled
    if not enabled:
        session.pop("research_policy", None)
        if session.get("selected_vehicle", (None,))[0] == DEMO:
            session.pop("selected_vehicle", None)
    go("설정")

research = session.get("research_view", False)
page = session.get("nav", "홈")
if page in RESEARCH_PAGES and not research:
    page = "설정"

with st.container(key="page_controls"):
    brand,home,vehicles,settings=st.columns([3,1,1.15,1],vertical_alignment="center")
    brand.markdown('<div class="g2-brand">'+ui_icon("car-front")+'<span>CarMate AI</span></div>',unsafe_allow_html=True)
    for col,text,target,key in (
        (home,"홈","홈","global_home"),
        (vehicles,"내 차량","차량 선택","global_vehicle"),
        (settings,"설정","설정","global_settings"),
    ):
        active=page==target
        col.button(text,key=key,type="primary" if active else "secondary",
                   on_click=go,args=(target,),width="stretch",help="현재 화면" if active else None)

mode="local_research"
if research:
    with st.sidebar:
        st.title("연구 화면")
        mode_label=st.radio("실행 모드",["로컬 연구","공개 데모"],key="research_policy")
        mode="local_research" if mode_label=="로컬 연구" else "public_demo"
        if mode=="public_demo":
            st.caption("로컬 데모 정책 · 이 컴퓨터에서만 실행")
        for page_title in RESEARCH_PAGES:
            st.button(page_title,key="research_"+page_title,on_click=go,args=(page_title,))
        st.button("가상 연구 차량 선택",key="set_demo",on_click=commit_vehicle,
                  args=((DEMO,DEMO,"모래길 X1 · 가상 연구 차량"),))
        st.button("일반 화면으로 돌아가기",key="leave_research",on_click=toggle_research,args=(False,))

def choice(label,options,key,fmt=None,index=0):
    kwargs={"format_func":fmt} if fmt else {}
    return st.selectbox(label,options,key=key,index=index,placeholder="선택해 주세요",**kwargs)

def select_vehicle():
    catalog=svc.catalog
    st.subheader("카탈로그에서 찾기")
    query=st.text_input("제조사 또는 차종 검색",placeholder="현대, Kia, Avante, CN7",key="pick_query")
    group=choice("차량 구분",["전체","국산차","수입차"],"pick_group")
    families=search(catalog,query,group)
    st.caption(f"카탈로그 검색 결과 {len(families)}건")
    if not families:
        st.info("일치하는 차량이 없습니다. 제조사명이나 차종을 짧게 입력해 보세요.")
        return None,None,"차량 선택 필요"
    makes={f["manufacturer_id"]:f["manufacturer"] for f in families}
    identity=sha256(repr(tuple(makes)).encode()).hexdigest()[:12]
    maker=choice("제조사",list(makes),"pick_make_"+identity,makes.get,0 if len(makes)==1 else None)
    if maker is None:
        return None,None,"제조사를 선택해 주세요"
    make_families={f["vehicle_id"]:f["model"] for f in families if f["manufacturer_id"]==maker}
    identity=sha256(repr(tuple(make_families)).encode()).hexdigest()[:12]
    v=choice("차종",list(make_families),"pick_vehicle_"+identity,make_families.get,0 if len(make_families)==1 else None)
    if v is None:
        return None,None,"차종을 선택해 주세요"
    profiles=catalog.options(vehicle_id=v)
    prefix=v
    for field,label in (("generation_id","세대"),("model_year","모델 연식"),("powertrain_id","동력원"),
                        ("engine_id","엔진"),("transmission_id","변속기")):
        if not profiles:
            break
        options=options_at(profiles,field)
        display={p[field]:p.get("engine_label" if field=="engine_id" else "transmission_label") for p in profiles} if field in {"engine_id","transmission_id"} else {}
        val=choice(label,options,f"pick_{field}_{prefix}",lambda x:display.get(x) or (str(x).upper() if x is not None else "미확인"))
        profiles=[p for p in profiles if p[field]==val]
        prefix+=f"_{val}"
    selected=None
    if len(profiles)==1:
        selected=profiles[0]["vehicle_profile_id"]
    elif profiles:
        selected=choice("프로필", [None,*[p["vehicle_profile_id"] for p in profiles]],f"pick_profile_{prefix}",
                        lambda x:x or "명시적으로 선택")
    return v,selected,f"{makes[maker]} {make_families[v]}"

vehicle,profile,display=session.get("selected_vehicle",(None,None,"등록된 차량이 없습니다"))

reset_scope(st.session_state,selection_scope(mode,vehicle,profile))
demo=profile==DEMO
manual=svc.cn7_manual(profile)
if manual:
    display=manual["vehicle"]+" · "+manual["spec"]
visual_status=svc.visual_access(mode,profile,vehicle_id=vehicle)
visual=visual_status in {"candidate_available","demo_sample_only"}
usable={k:False for k in ("warning","rag","maintenance")} if demo else {k:svc.check(mode,profile,k) for k in ("warning","rag","maintenance")}
statuses=feature_status(demo,visual,usable,manual,profile is not None)

def demo_note():
    if research and demo:
        st.warning("가상 데이터 · 실제 차량의 정비 또는 주행 판단에 사용하지 마세요.")

def manual_details():
    if manual:
        st.caption(f'{manual["title"]} · {manual["edition"]} · {manual["pages"]}쪽')
        st.link_button("현대자동차 공식 취급설명서",manual["portal"])
        st.caption("제조사 사이트에서 직접 열람합니다.")

def reason():
    st.info("선택한 차량의 자료 또는 이용 범위를 확인하는 중입니다. 현재 제공 범위는 차량별 지원 현황에서 볼 수 있습니다.")
    with st.expander("상세 보류 사유"):
        st.text(svc.reasons(mode,profile))

def execute(fn):
    try:
        t=perf_counter()
        value=fn()
        if research:
            with st.expander("실행 정보"):
                st.caption(f"처리 시간 {perf_counter()-t:.2f}초")
        return value
    except ExcerptScopeHold as e:
        st.warning(str(e))
    except ExcerptInputError as e:
        st.error(str(e))
    except (ValueError,TimeoutError,PermissionError,OSError,RuntimeError,Image.DecompressionBombError) as e:
        logging.getLogger(__name__).warning("Feature execution failed: %s",type(e).__name__)
        message=str(e)
        if isinstance(e,FileNotFoundError):
            st.warning("로컬 모델이나 필요한 자료를 찾을 수 없습니다. 설치 상태를 확인해 주세요.")
        elif isinstance(e,TimeoutError):
            st.warning("처리 시간이 초과됐습니다. 잠시 후 다시 시도해 주세요.")
        elif isinstance(e,ValueError) and message.startswith(("질문은 2~300","정비 설명을 2~500","주행거리는","최근 정비 이력과")):
            st.error(message)
        else:
            st.warning("처리를 마치지 못했습니다. 입력을 확인하고 다시 시도해 주세요.")
    return None

if page=="홈":
    st.markdown('<header class="g2-hero"><h1>내 차 관리</h1><p>계기판의 표시를 확인하고 내 차의 설명서를 찾으세요.</p></header>',
                unsafe_allow_html=True)
    with st.container(border=True,key="vehicle_card"):
        st.subheader("현재 차량")
        st.markdown(f'<p class="g2-car">{escape(display)}</p>',unsafe_allow_html=True)
        if vehicle:
            st.caption("선택한 차량은 이 브라우저 연결에서 유지됩니다.")
        else:
            st.caption("차량을 등록하면 지원 범위와 공식 설명서를 확인할 수 있어요.")
        if not vehicle:
            st.button("차량 등록",key="home_register",type="primary",on_click=go,args=("차량 선택",))
    with st.container(key="home_features"):
        for col,icon,target,desc in zip(st.columns(3),("scan-line","book-open","wrench"),NAV,(
                "계기판 사진에서 표시 후보를 찾습니다.",
                "선택한 차량의 공식 설명서를 찾아봅니다.",
                "현재 확인할 수 있는 점검·교체 정보 범위를 봅니다.")):
            with col:
                with st.container(border=True):
                    st.markdown('<div class="g2-feature-icon">'+ui_icon(icon)+'</div>',unsafe_allow_html=True)
                    st.button(NAV[target],key="home_"+target,on_click=go,args=(target,),width="stretch")
                    st.caption(desc)
    st.caption("사진의 후보만으로 고장 원인이나 주행 가능 여부를 판단할 수 없습니다.")
elif page=="설정":
    page_heading("설정","file-check")
    st.write("이 화면에서 선택한 차량은 브라우저 세션 동안만 등록됩니다.")
    light_mode,dark_mode=st.columns(2)
    light_mode.link_button("라이트 모드","?appearance=light")
    dark_mode.link_button("다크 모드","?appearance=dark")
    if research:
        st.button("연구 화면 닫기",on_click=toggle_research,args=(False,))
    else:
        st.button("연구 화면 열기",on_click=toggle_research,args=(True,))
        st.caption("가상 차량 시험과 검토된 PDF 탐색은 연구 화면에서 이용할 수 있습니다.")
elif page=="사용자 매뉴얼 등록":
    upload_page(svc,mode,svc.catalog.profiles.get(profile))
elif page=="차량 선택":
    page_heading("차량 등록·변경","search")
    st.caption("다른 화면에서도 선택한 차량을 사용합니다. 지원 기능은 차량마다 다릅니다.")
    if vehicle:
        st.write(f"현재 차량 · {display}")
        st.button("차량 초기화",on_click=commit_vehicle,args=(None,))
    quick=st.radio("선택 방법",["아반떼 CN7 빠른 등록","카탈로그에서 찾기"],key="vehicle_method")
    if quick=="아반떼 CN7 빠른 등록":
        trim=st.selectbox("2025 아반떼 CN7 사양",["가솔린 1.6 IVT","LPG 1.6 6AT"],key="profile_quick",index=None)
        if trim is not None:
            profile_data=("D001","CN7-2025-1" if trim.startswith("가솔린") else "CN7-2025-2",
                          "현대 아반떼 CN7 · 2025 · "+trim)
            st.button("이 차량 등록",key="commit_quick",type="primary",on_click=commit_vehicle,args=(profile_data,))
    else:
        found=select_vehicle()
        if found[0]:
            if found[1]:
                candidate=svc.catalog.profiles[found[1]]
                spec=" · ".join(str(candidate.get(k) or "미확인") for k in ("model_year","engine_label","transmission_label"))
                found=(found[0],found[1],found[2]+" · "+spec)
                st.caption(spec)
            else:
                st.info("상세 사양이 확인되지 않은 차량입니다. 이용할 수 있는 기능이 제한됩니다.")
            st.button("이 차량 등록",key="commit_catalog",type="primary",on_click=commit_vehicle,args=(found,))
elif page=="차량별 지원 현황":
    page_heading("차량별 지원 현황","file-check")
    st.subheader(display)
    st.write("차량 후보 등록" if not demo else "가상 시험 프로필")
    for label,status in statuses.items():
        st.write(f"**{label}** · {status}")
    manual_details()
    features=svc.cn7_features(mode,profile)
    if features:
        with st.expander("세부 기능과 검증 상태"):
            for label,status in features.items():
                st.write(f"**{label}** · {status}")
    if demo: demo_note()
    else: reason()
elif page=="데이터 및 출처":
    page_heading("데이터 및 출처","external-link")
    manual_details()
    links=[] if manual else svc.runtime(mode).official_links(profile)
    if not links and not manual:
        st.info("현재 선택한 프로필에 연결된 공식 링크가 없습니다.")
    for url in links:
        st.link_button("제조사 공식 매뉴얼",url)
    st.write("공식 링크 확인, 사양 적용 검증, 이용 권한 확인은 각각 별도입니다.")
    st.write("가상 시연 자료는 자체 작성했습니다. 공식 차종 데이터에 연결하지 않습니다.")
elif page=="경고등 분석":
    page_heading("경고등 확인","scan-line")
    demo_note()
    st.caption(display)
    st.info("안전한 곳에 정차한 다음 계기판을 촬영해 주세요.")
    if not visual:
        message={
            "profile_required": "차종과 연식, 세부 사양을 등록하면 사진 분석 지원 여부를 확인할 수 있어요.",
            "profile_unsupported": "이 차량 사양은 현재 사진 분석 지원 대상이 아니에요.",
            "applicability_unconfirmed": "이 차량 사양과 매뉴얼의 적용 범위를 아직 확인하지 못했어요.",
            "model_unavailable": "이 컴퓨터의 사진 분석 기능을 준비해야 해요. 준비 후 다시 시도해 주세요.",
            "mode_restricted": "현재 데모에서는 자체 제작 시험 사진만 분석할 수 있어요.",
        }
        st.info(message.get(visual_status,"현재 이용 범위에서는 사진을 분석할 수 없어요."))
        if not profile:
            st.button("차량 사양 선택",key="warning_register",on_click=go,args=("차량 선택",))
        if research:
            with st.expander("사진 분석 지원 조건"):
                st.caption(f"사진 분석: {visual_status} · 사양: {profile or '미선택'}")
    if not demo:
        st.caption("대표 경고등 12종의 후보를 찾습니다. 불확실하거나 지원 범위 밖의 표시는 보류합니다.")
    st.caption("이미지 후보는 고장이나 주행 안전을 판단하지 않습니다. 유사 기호와 불명확한 사진은 보류될 수 있습니다.")
    file=st.file_uploader("계기판 사진",type=["png","jpg","jpeg","webp","mpo"],key="work_upload",disabled=not visual or demo or mode=="public_demo")
    sample=st.checkbox("자체 제작 시험 이미지 사용",key="work_sample") if demo and research else False
    data=(Path(__file__).with_name("demo_dashboard.png").read_bytes() if demo and sample else file.getvalue() if file else None)
    roi=None
    photo_mode=st.radio("사진 종류",["경고등 하나","전체 계기판"],horizontal=True,key="work_warning_photo_mode")
    single=photo_mode=="경고등 하나"
    invalid_roi=False
    def clear_region():
        for key in ("work_x","work_y","work_single","work_observation","work_ai_choice"):
            st.session_state.pop(key,None)
    def open_region():
        clear_region()
        st.session_state["work_offer_roi"]=True
        st.session_state["work_crop"]=True
    image_key = sha256(data).hexdigest() if data else None
    if st.session_state.get("work_image_key") != image_key:
        for key in ("work_observation", "work_x", "work_y", "work_crop", "work_single", "work_ai_choice", "work_offer_roi", "work_warning_selection", "work_warning_official"):
            st.session_state.pop(key, None)
        st.session_state["work_image_key"] = image_key
    if data:
        try:
            prepared = prepare(data)
            preview = prepared.image
            width,height = preview.size
            if (research or st.session_state.get("work_offer_roi")) and st.checkbox("경고등 영역 선택",key="work_crop"):
                left,right=st.slider("가로 범위",0,width,(0,width),key="work_x")
                top,bottom=st.slider("세로 범위",0,height,(0,height),key="work_y")
                single=st.checkbox("영역에 경고등 하나만 포함",key="work_single")
                st.button("영역 다시 선택",on_click=clear_region)
                try:
                    roi=prepared.roi((left,top,right,bottom))
                    if min(roi[2]-roi[0],roi[3]-roi[1])<8:
                        raise ValueError("영역이 너무 작습니다.")
                except ValueError:
                    invalid_roi=True
                    roi=None
                    st.warning("선택 영역을 넓히거나 초기화한 뒤 다시 시도해 주세요.")
            thumbnail = preview.copy()
            thumbnail.thumbnail((820,500))
            if roi:
                scale=(thumbnail.width/width,thumbnail.height/height)
                ImageDraw.Draw(thumbnail).rectangle(tuple(round(v*scale[i%2]) for i,v in enumerate(roi)),outline="#4dffd2",width=3)
            st.image(thumbnail,caption="업로드 이미지 미리보기")
            if roi:
                zoom=original_region(data,prepared,roi)
                zoom.thumbnail((480,340))
                if max(zoom.size)<240:
                    ratio=240/max(zoom.size)
                    zoom=zoom.resize(tuple(max(1,round(x*ratio)) for x in zoom.size),Image.Resampling.NEAREST)
                st.image(zoom,caption="선택 영역")
                st.caption("선택 영역 확대 · 방향을 보정한 원본 기준")
            if research:
                st.caption(f"{prepared.format} · 분석 입력 {width} × {height}")
        except ValueError:
            st.error("사진을 열지 못했어요. 파일 형식과 크기를 확인하고 다시 올려 주세요.")
            data=None
    ready_key=(image_key,roi,single)
    saved=st.session_state.get("work_observation")
    if st.button("AI 분석",type="primary",disabled=not visual or not data or invalid_roi or bool(saved and saved[:3]==ready_key)):
        st.session_state.pop("work_observation",None)
        with st.spinner("사진에서 계기판 표시를 찾는 중…"):
            result=execute(lambda:svc.observe(mode,profile,data,roi,single,with_boxes=True,vehicle_id=vehicle))
        if result:
            st.session_state["work_observation"]=(image_key,roi,single,result)
            st.rerun()
    previous=st.session_state.get("work_observation")
    if previous and (invalid_roi or previous[:3]!=(image_key,roi,single)):
        st.session_state.pop("work_observation",None)
        previous=None
    obs, boxes=previous[3] if previous and data and visual else (None, [])
    if obs and not obs.candidates:
        if obs.reason=="select_one_warning":
            st.info("선택한 영역에 표시가 하나만 있다면 확인란을 선택해 주세요.")
        elif obs.reason=="possible_multiple_warnings":
            st.info("선택한 영역에 여러 표시가 있을 수 있습니다. 하나만 포함하도록 좁혀 주세요.")
        elif obs.reason in {"invalid_region","model_or_input_error","insufficient_memory"}:
            st.warning("이 입력의 분석을 완료하지 못했습니다. 영역을 다시 선택하거나 사진을 바꿔 주세요.")
        else:
            st.info("경고등 후보를 찾지 못했습니다. 사진을 다시 찍거나 경고등 하나가 보이도록 영역을 지정해 주세요.")
        if obs.mode in {"dashboard","single"}:
            st.button("표시 하나를 직접 지정",on_click=open_region)
    if obs and obs.candidates:
        if len(boxes)>1:
            rendered=prepared.image.copy()
            rendered.thumbnail((820,500))
            dw,dh=detector_size(prepared.image.size)
            draw=ImageDraw.Draw(rendered)
            for x,y,right,bottom in boxes:
                draw.rectangle((x*rendered.width/dw,y*rendered.height/dh,
                                right*rendered.width/dw-1,bottom*rendered.height/dh-1),
                               outline="#4dffd2",width=2)
            st.image(rendered,caption="감지한 표시 위치")
        with st.container(key="warning_predictions"):
            st.subheader("이미지에서 찾은 후보")
            for candidate in obs.candidates:
                st.write(SYMBOLS[candidate][0])
        if len(boxes)>1:
            st.caption("사진에서 여러 영역이 감지됐습니다. 자동 후보와 개별 위치의 연결은 확인되지 않았습니다.")
            st.button("표시 하나를 직접 지정",key="select_single_after_result",on_click=open_region)
        st.caption("후보가 사진과 다르면 다시 촬영하거나 표시 하나를 지정해 주세요.")
        st.info("사진과 기호를 비교해 후보를 확인하거나 아래에서 다른 표시로 바꿔 주세요.")
    st.subheader("경고등 확인 또는 수정")
    ordered=list(dict.fromkeys([*(obs.candidates if obs else ()), *SYMBOLS]))
    target=choice("경고등 직접 선택",ordered,"work_manual_warning",lambda key:SYMBOLS[key][0],index=None)
    if st.button("선택한 경고등 확인",disabled=target is None):
        session["work_warning_selection"]=target
        session.pop("work_warning_official",None)
    if target:
        st.caption(f"선택한 표시 · {SYMBOLS[target][0]}")
    if target and session.get("work_warning_selection")==target:
        st.markdown("**일반적인 의미**")
        st.write(SYMBOLS[target][1])
        st.caption("사진 속 표시나 차량의 고장 상태를 확정하지 않습니다.")
        st.markdown("**차종별 공식 설명**")
        if usable["warning"] and target in WARNING:
            if st.button("공식 설명 확인"):
                session["work_warning_official"]=execute(lambda:svc.warning(mode,profile,target))
            official=session.get("work_warning_official")
            if official and official.get("status")=="manual_guidance":
                evidence=official["evidence"]
                if evidence.get("meaning_summary"):
                    st.write(evidence["meaning_summary"])
                if evidence.get("citation"):
                    st.link_button(f"공식 설명서 PDF {evidence['pdf_page']}쪽 · 인쇄 {evidence['printed_page']}",evidence["citation"])
            elif official:
                st.info("선택 차량의 공식 근거를 확인하지 못했습니다.")
        else:
            st.info("선택 차량과 표시의 공식 근거를 확인하지 못했습니다.")
elif page=="매뉴얼 원문 검색":
    page_heading("내 차에 질문하기","book-open")
    st.caption(display)
    if demo and research:
        st.caption("모래길 X1 · 자체 작성 가상 매뉴얼 · 판본 표기 없음")
        st.info("표시 범위는 검토된 원문 2개 청크입니다. 실제 차량 안내에는 사용할 수 없습니다.")
        query=st.text_input("원문 검색어",max_chars=300,key="work_excerpt_query")
        if st.button("원문 찾기"):
            rows=execute(lambda:svc.manual_excerpts(mode,profile,query))
            if rows==[]:
                st.info("표시할 수 있는 원문 후보가 없습니다.")
            for row in rows or []:
                st.text(f'PDF {row["pdf_page"]}쪽 · 인쇄 {row["printed_page"] or "미확인"}')
                st.text(row["text"])
    elif profile == cn7_ui.PROFILE and mode == "local_research":
        st.caption(cn7_ui.TITLE + " · 한국어 공식 취급설명서")
        paths=cn7_ui.assets()
        available=cn7_ui.ready(paths)
        if not available:
            st.info("이 컴퓨터에서 공식 매뉴얼 질문 기능을 준비해야 합니다.")
        query=st.text_input("차량 매뉴얼에 질문하기",max_chars=300,key="work_cn7_question")
        if st.button("질문하기",type="primary",disabled=not available or len(query.strip())<2):
            session.pop("work_cn7_reply",None)
            with st.spinner("공식 매뉴얼 근거를 확인하는 중…"):
                result=cn7_ui.answer(paths,profile,query)
            if result is None:
                st.warning("지금은 답변을 완료할 수 없습니다. 잠시 후 다시 시도하거나 공식 설명서를 확인해 주세요.")
            else:
                session["work_cn7_reply"]=(query,result)
        saved=session.get("work_cn7_reply")
        if saved and saved[0]==query:
            result=saved[1]
            memory_hold=cn7_ui.memory_hold(result)
            for part in result["answered_parts"]:
                st.write(part["answer"])
            for part in result["abstained_parts"]:
                label="추가 확인" if part["status"]=="clarification_required" else "답변 보류"
                message=part["message"]
                if memory_hold and part["reason"]=="model_unavailable":
                    message="가용 메모리가 부족해 답변을 보류했습니다. 잠시 후 다시 시도하거나 공식 설명서를 확인해 주세요."
                st.info(f"{label} · {message}")
                st.text(part["part"])
            for citation in result["citations"]:
                st.link_button(f"공식 설명서 PDF {citation['pdf_page']}쪽 · 인쇄 {citation['printed_page']}",
                               citation["citation_url"])
        manual_details()
    else:
        st.info("자동 답변은 현재 제공하지 않습니다.")
        if manual:
            manual_details()
        elif profile:
            links=svc.runtime(mode).official_links(profile)
            if not links:
                st.caption("이 차량에 연결된 공식 설명서가 아직 확인되지 않았습니다.")
            for url in links:
                st.link_button("제조사 공식 매뉴얼",url)
        else:
            st.button("차량 등록하기",key="manual_register",on_click=go,args=("차량 선택",))

elif page=="소모품 관리":
    page_heading("소모품 점검 및 교체 관리","wrench")
    st.caption(display)
    demo_note()
    if not (demo and research):
        st.info("이 차량에 검증된 정비 기준이 없어 점검·교체 일정은 계산하지 않습니다.")
        if profile and not demo:
            with st.form("work_maintenance_record"):
                item=st.selectbox("기록할 소모품",list(ITEMS.values()))
                current=st.number_input("현재 누적 주행거리 (km)",min_value=0,step=100)
                previous=st.number_input("최근 교체 주행거리 (km)",min_value=0,step=100)
                changed_on=st.date_input("최근 교체 날짜",value=None,max_value=date.today())
                confirmed=st.checkbox("입력한 교체 기록을 확인했습니다")
                if st.form_submit_button("교체 기록 확인"):
                    if not confirmed or changed_on is None or previous>current:
                        st.warning("확인란, 교체 날짜, 주행거리를 확인해 주세요.")
                    else:
                        session["work_confirmed_record"]=(item,current,previous,changed_on)
            record=session.get("work_confirmed_record")
            if record:
                name,km,last_km,on=record
                st.success(f"확인한 기록 · {name} · 현재 {km:,} km · 최근 교체 {last_km:,} km ({on})")
            st.caption("확인한 기록은 현재 브라우저 연결에서만 표시됩니다.")
        manual_details()
    if demo and research:
        st.caption("정비 이력을 문장으로 입력하거나 아래에서 직접 입력할 수 있습니다.")
        with st.expander("자연어로 정비 이력 입력"):
            text=st.text_area("가상 에어필터 정비 설명",key="work_nl_text",max_chars=500)
            if st.button("정비 정보 추출"):
                with st.spinner("입력값을 구조화하는 중"):
                    parsed=execute(lambda:svc.extract_maintenance(mode,profile,text,date.today()))
                if parsed:
                    st.session_state["work_nl_draft"]=(text,parsed)
            saved_draft=st.session_state.get("work_nl_draft")
            if not saved_draft or saved_draft[0]!=text:
                st.session_state.pop("work_nl_result",None)
            if saved_draft and saved_draft[0]==text:
                data=saved_draft[1]
                fields=data["fields"]
                key="work_nl_"+sha256(text.encode()).hexdigest()[:12]
                st.caption("기준일 · "+data["relative_date_base"]+" · 필드를 직접 확인하고 수정할 수 있습니다.")
                if not data["llm_selected"]:
                    st.info("모델이 후보를 선택하지 않았습니다. 표시된 입력을 직접 확인해 주세요.")
                for warning in data["issues"]:
                    st.warning(warning)
                labels={"maintenance_item":"소모품","current_odometer_km":"현재 주행거리",
                        "last_service_odometer_km":"최근 정비 거리","last_service_date":"최근 정비 날짜",
                        "driving_condition":"운행 조건","service_type":"정비 작업"}
                if data["missing"]:
                    st.info("초안에서 확인이 필요한 항목 · "+", ".join(labels[k] for k in data["missing"]))
                def field_choice(label,name,options,names):
                    return st.selectbox(label,options,index=options.index(fields[name]),
                        format_func=names.get,key=key+name)
                item=field_choice("자연어 소모품","maintenance_item",[None,"fixture"],{None:"선택 필요","fixture":"가상 에어필터"})
                action=field_choice("자연어 정비 작업","service_type",[None,"replace","inspect"],{None:"선택 필요","replace":"교체","inspect":"점검"})
                drive=field_choice("자연어 운행 조건","driving_condition",[None,"normal","severe"],{None:"선택 필요","normal":"통상 운행","severe":"가혹 운행"})
                km=st.number_input("자연어 현재 주행거리 (km)",min_value=0,value=fields["current_odometer_km"],key=key+"km")
                last_km=st.number_input("자연어 최근 정비 주행거리 (km)",min_value=0,value=fields["last_service_odometer_km"],key=key+"lastkm")
                last=st.date_input("자연어 최근 정비 날짜",date.fromisoformat(fields["last_service_date"]) if fields["last_service_date"] else None,key=key+"last")
                base=st.date_input("자연어 출고일 또는 기준일",None,key=key+"base")
                edited=dict(vehicle_profile_id=DEMO,maintenance_item=item,service_type=action,driving_condition=drive,
                            current_odometer_km=km,last_service_odometer_km=last_km,last_service_date=last.isoformat() if last else None)
                signature=sha256(repr((edited,base,date.today())).encode()).hexdigest()[:12]
                ready=base is not None and all(v is not None for v in edited.values())
                if ready:
                    st.caption(f"확인할 정비 날짜 {last.isoformat()} · 기준일 {base.isoformat()}")
                consent=st.checkbox("위 정비 입력값을 확인했습니다",key=key+signature,disabled=not ready)
                previous=st.session_state.get("work_nl_result")
                if previous and (not ready or not consent or previous[:2]!=(key,signature)):
                    st.session_state.pop("work_nl_result",None)
                if st.button("확인한 값으로 가상 정비 계산",disabled=not (ready and consent)):
                    result=execute(lambda:svc.confirmed_maintenance(mode,profile,edited,base,date.today(),consent))
                    st.session_state["work_nl_result"]=(key,signature,result)
                computed=st.session_state.get("work_nl_result")
                if computed and computed[:2]==(key,signature) and computed[2]:
                    info=computed[2]
                    st.success(f'가상 정비 예정 주행거리 {info["due_odometer_km"]:,} km')
                    if due:=info.get("due_date"):
                        st.write(f"가상 정비 예정 날짜 {due}")
                    remaining=st.columns(2)
                    remaining[0].metric("예정 거리까지",f'{info["remaining_km"]:,} km' if info.get("remaining_km") is not None else "—")
                    remaining[1].metric("예정 날짜까지",f'{info["remaining_days"]:,}일' if info.get("remaining_days") is not None else "—")
                    labels={"overdue":"정비 기한 경과","due":"정비 시점 도래","upcoming":"정비 예정"}
                    st.caption(labels.get(info["status"],"추가 입력 필요"))
                    schedule=info.get("selected_schedule",{})
                    if schedule.get("distance_km") is not None and schedule.get("months") is not None:
                        st.caption(f'적용 가상 규칙 · {schedule["distance_km"]:,} km 또는 {schedule["months"]}개월 중 먼저 도래')
    items=svc.items(mode,profile) if demo and research else {}
    if not items:
        if demo and research:
            st.info("가상 정비 규칙을 사용할 수 없습니다.")
    else:
        st.subheader("정비 이력 직접 입력")
        item=choice("소모품",list(items),"work_item",items.get)
        action=choice("작업",["replace","inspect"],"work_action",lambda x:{"replace":"교체","inspect":"점검"}[x])
        left,right=st.columns(2)
        with left:
            nowkm=st.number_input("현재 누적 주행거리 (km)",min_value=0,step=100,key="work_km")
            now=st.date_input("현재 날짜",date.today(),key="work_now")
            baseline=st.date_input("출고일 또는 기준일",None,key="work_base")
        with right:
            history=choice("정비 이력",["unknown","never","recorded"],"work_history",
                  lambda x:{"unknown":"모름","never":"정비 이력 없음","recorded":"최근 이력 입력"}[x])
            lastkm=st.number_input("최근 정비 주행거리 (km)",min_value=0,step=100,key="work_lastkm",disabled=history!="recorded")
            last=st.date_input("최근 정비 날짜",None,key="work_last",disabled=history!="recorded")
            initial=st.checkbox("최초 정비 완료",key="work_initial",disabled=history!="recorded")
        driving=choice("운행 조건",["unknown","normal","severe"],"work_driving",
                       lambda x:{"unknown":"모름","normal":"통상 운행","severe":"가혹 조건 선택"}[x])
        if demo:
            descriptions={1:"먼지가 많은 모래길 반복 시험",2:"짧은 거리 반복 시험"}
        else:
            from service import load, PHASE2
            descriptions={int(x["condition_id"]):x["description"] for x in load(PHASE2/"maintenance_conditions.json")["conditions"]}
        severe=st.multiselect("가혹 조건",list(descriptions),key="work_severe",format_func=descriptions.get,disabled=driving!="severe")
        detail={"state":history}
        if history=="recorded":
            detail.update(item_key=item,action=action,initial_completed=initial,
                          last_periodic={"odometer_km":lastkm,"on":last.isoformat() if last else None})
        conditions={str(i):i in severe for i in descriptions} if driving=="severe" and severe else (
            {str(i):False for i in descriptions} if driving=="normal" else {})
        payload=dict(item_key=item,action=action,current={"odometer_km":nowkm,"on":now.isoformat()},
            baseline={"odometer_km":0,"on":baseline.isoformat() if baseline else None},history=detail,conditions=conditions)
        old=st.session_state.get("work_plan")
        if old and old[0]!=payload:
            st.session_state.pop("work_plan",None)
            st.info("입력이 변경됐습니다. 새 조건으로 다시 계산해 주세요.")
        if st.button("정비 일정 계산"):
            with st.spinner("입력과 규칙을 확인하는 중"):
                result=execute(lambda:svc.maintenance(mode,profile,payload))
            if result:
                st.session_state["work_plan"]=(payload,result)
        saved=st.session_state.get("work_plan")
        if saved:
            report=saved[1]
            st.caption(f'{display} · {items[item]} · {"교체" if action=="replace" else "점검"} · {nowkm:,} km · {now}')
            st.caption("규칙 버전 · 모래길 X1 가상 v1" if demo else f'원본 해시 · {report.get("manual_sha256","")[:12]}')
            for row in report.get("tasks",[report]):
                status=row.get("status")
                label={"overdue":"교체 필요" if action=="replace" else "점검 필요",
                       "due":"교체 필요" if action=="replace" else "점검 필요","upcoming":"예정 · 현재 정상 범위",
                       "needs_input":"추가 정보 필요","invalid":"입력값 확인","blocked":"공식 규칙 상충으로 계산 보류"}.get(status,status)
                st.write(f"**{label}**")
                if row.get("due_odometer_km") is not None:
                    st.write(f'예정 주행거리 {row["due_odometer_km"]:,} km')
                if row.get("due_date"):
                    st.write("예정 날짜",row["due_date"])
                if row.get("anchor"):
                    st.caption("계산 기준 · " + ("최근 정비 이력" if row["anchor"]=="last_periodic" else "출고일 또는 최초 기준"))




