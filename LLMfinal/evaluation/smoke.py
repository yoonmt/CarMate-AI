"""Offline smoke check on public assets only."""
from datetime import date
from pathlib import Path
import os
import sys

from streamlit.testing.v1 import AppTest

source = Path(__file__).resolve().parents[1] / "source"
os.environ.pop("CARMATE_CN7_RESEARCH_WORKSPACE", None)
os.chdir(source)
sys.path.insert(0, str(source))
app = AppTest.from_file("app.py").run()
assert not app.exception
app.button(key="home_register").click().run()
app.selectbox(key="profile_quick").select("가솔린 1.6 IVT").run()
app.button(key="commit_quick").click().run()
assert not app.exception and app.button(key="home_매뉴얼 원문 검색")
app.button(key="home_매뉴얼 원문 검색").click().run()
assert not app.exception and any(
    "준비해야" in item.value or "제공하지" in item.value for item in app.info
)
assert any("hyundai" in item.proto.url for item in app.get("link_button"))
app.button(key="global_home").click().run()
app.button(key="home_소모품 관리").click().run()
app.number_input[0].set_value(12000)
app.number_input[1].set_value(5000)
app.date_input[0].set_value(date(2025, 1, 2))
app.checkbox[0].check()
next(item for item in app.button if item.label == "교체 기록 확인").click().run()
assert not app.exception and any("12,000" in item.value for item in app.success)
from warning_checks import scan_single, visual_support
from warning_shape import ShapeMatcher
path = source.parent / "evaluation/synthetic/singles/ENGINE-1.png"
assert visual_support(scan_single(path, ShapeMatcher())) == ["ENGINE"]
print("Streamlit CN7 registration, manufacturer link and Qwen hold, maintenance record, image classification: OK")

