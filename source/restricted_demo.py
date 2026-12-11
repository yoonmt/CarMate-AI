"""Authenticated preview using only self-authored examples and no model calls."""
from pathlib import Path
import json
import os
from time import monotonic
import streamlit as st
from deployment import authenticate,restricted_transport,valid_secret

root=Path(__file__).resolve().parent
digest=os.environ.get("CARMATE_DEMO_SECRET_SHA256")
st.set_page_config(page_title="CarMate AI · 제한 시연",layout="centered")
if (not restricted_transport(st.get_option("server.address"),st.get_option("server.sslCertFile"),
                             st.get_option("server.sslKeyFile")) or not valid_secret(digest)):
    st.error("제한 시연 서버 설정을 확인해 주세요.")
    st.stop()
if monotonic() >= st.session_state.get("demo_deadline",0):
    st.session_state.pop("demo_deadline",None)
    st.title("제한 시연 접속")
    with st.form("demo_login",clear_on_submit=True):
        token=st.text_input("접속 코드",type="password",max_chars=43)
        submitted=st.form_submit_button("접속")
    if submitted:
        if monotonic() < st.session_state.get("demo_retry",0):
            st.warning("잠시 뒤 다시 시도해 주세요.")
        elif authenticate(digest,token):
            st.session_state["demo_deadline"]=monotonic()+15*60
            st.rerun()
        else:
            st.session_state["demo_retry"]=monotonic()+3
            st.warning("접속 코드를 확인해 주세요.")
    st.stop()

st.title("CarMate AI 제한 시연")
st.info("모래길 X1 · 자체 제작 가상 차량")
if st.button("접속 종료"):
    st.session_state.clear()
    st.rerun()
tab=st.radio("보기",["서비스 안내","계기판 예시","매뉴얼 출처 예시"],horizontal=True)
if tab=="서비스 안내":
    st.write("가상 차량 화면과 출처 표기를 살펴볼 수 있습니다. 경고등 분석, 질의응답 추론, 정비 계산 및 사용자 PDF 등록은 연구 환경에서 검증합니다.")
elif tab=="계기판 예시":
    st.image(str(root/"demo_dashboard.png"),caption="직접 제작한 계기판 예시")
else:
    st.text("가상 취급설명서 · 모래길 X1")
    st.text("PDF 1쪽 · 인쇄 1쪽 · 출처 표기 예시")
st.caption("세션 인증은 접속 후 15분에 만료됩니다.")
