# CarMate AI

[최종 보고서 PDF](CarMate_AI_Final_Report.pdf) · [소스 코드](source/) · [평가 이미지와 정답 라벨](evaluation/synthetic/) · [실험 결과](results/)

이 디렉터리의 정확한 이름은 `LLMfinal`입니다. [공개 환경 재현 안내](docs/REPRODUCE.md) · [합성 데이터와 평가 코드](evaluation/README.md) · [최종 구현 발표자료 PDF](presentation/CarMate_AI_발표자료.pdf) · [편집용 PPTX](presentation/CarMate_AI_발표자료.pptx)

> 계기판의 낯선 기호를 확인하고, 내 차량의 공식 매뉴얼과 관리 기록을 한 화면에서 살펴보는 자동차 지원 프로토타입

CarMate AI는 자동차 운전자가 **사진 속 표시가 무엇인지**, **선택 차량의 설명서 어디에서 확인할 수 있는지**, **최근 소모품 교체 기록이 무엇인지**를 확인하도록 설계한 대학 기말 프로젝트입니다. 사진 후보의 불확실성과 매뉴얼의 차량 적용 범위를 화면에서 드러냅니다.

[설치 및 설정](docs/SETUP.md)

## 개발 배경과 목적

계기판 표시의 이름을 모르면 공식 설명서를 갖고 있어도 필요한 항목을 찾기 어렵습니다. 사진에서 표시 후보를 찾고, 선택한 차량의 설명서와 관리 기록으로 이동하는 흐름을 연결했습니다.

## 주요 기능

| 기능 | 바로 확인할 수 있는 범위 |
| --- | --- |
| 차량 등록 | 아반떼 CN7, 쏘나타, Toyota Camry 예시 검색 및 선택 |
| 경고등 확인 | 단일 기호·전체 계기판 사진, 12종 자동 후보, 직접 수정 및 일반 의미 |
| 공식 매뉴얼 | 2025 아반떼 CN7의 공식 취급설명서 링크 |
| 매뉴얼 질의응답 | 승인된 로컬 연구 환경을 연결한 2025 아반떼 CN7 한국 내수 가솔린 1.6 IVT |
| 소모품 관리 | 현재 주행거리·교체 기록 확인, 가상 차량의 거리·날짜 계산 시연 |

자동 후보 12종은 **엔진 오일 압력, 충전 계통, 브레이크, 엔진, TPMS, ABS, 에어백, 냉각수 온도, EPS, ESC, 안전벨트, 연료 부족**입니다. 사진 결과는 시각 후보이며 차량별 공식 설명에는 별도 근거가 필요합니다.

## 구조와 기술

```mermaid
flowchart TD
    U["Streamlit 화면 · 차량 선택과 세션"]
    U --> V["사진 검증 · 단일 기호 또는 계기판 ROI"]
    V --> H["CPU 형태 · HOG · 품질 검사"]
    H --> C["후보 표시 · 수동 확인"]
    U --> R["CN7 차량·질문 범위 확인"]
    R --> T["페이지 TF-IDF · 로컬 Qwen"]
    T --> E["검증된 사실 · 페이지 및 줄 인용"]
    U --> M["교체 기록 확인 · 가상 일정 계산"]
```

- **최종 사진 인식**은 Pillow, NumPy, SciPy 기반의 형태·HOG 비교와 색상·품질 조건을 사용합니다. TinyCLIP ONNX는 이전 시각언어 모델 연구의 비교 기준입니다.
- **RAG**는 승인된 공식 매뉴얼 물리 120–128쪽의 고정 인덱스에서 근거를 찾습니다. 로컬 CPU llama.cpp의 Qwen2.5-1.5B-Instruct는 근거 후보를 선택하고, 응답에 출처와 인용을 연결합니다.
- **소모품**은 입력을 확인하고 세션에서 기록을 보여 줍니다. 실제 차량의 정비 일정은 공식 적용 근거가 부족하여 보류합니다.

## 폴더 구조

- source/ — Streamlit UI, 차량 검색, 형태·HOG 분석, 검색과 근거 확인, 소모품 관리
- source/cn7_research/ — 기존 CN7 연구의 검색·Qwen 호출·근거 검증 소스
- docs/ — 설치와 로컬 자산 연결, 라이선스 안내
- results/ — 평가 결과와 혼동행렬
- screenshots/ — 자체 합성 기호를 사용한 실제 화면

개발 카탈로그는 259개 차량 계열 후보를 포함합니다. 이 공개 후보에는 세 차량 계열의 예시가 포함됩니다. 등록 차량에서 사진 후보를 분석할 수 있으며, 공식 매뉴얼 질의응답은 별도 연구 자산을 연결한 2025년형 아반떼 CN7 한국 내수 가솔린 1.6 IVT에 한해 검증했습니다.

공개 평가 PNG 172장과 라벨은 [evaluation/synthetic](evaluation/synthetic/)에, 생성·재평가 코드는 [evaluation/](evaluation/)에 있습니다. 공개용 보고서는 표지 개인정보와 공식 매뉴얼 답변 화면을 제외했습니다.

## 빠른 실행

Windows PowerShell에서 Python 3.11을 활성화한 후 저장소 폴더에서 실행합니다.

```powershell
python --version
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m pip check
& .\.venv\Scripts\python.exe -B .\source\start.py --port 8635
```

[로컬 화면](http://127.0.0.1:8635)을 열고 차량을 등록합니다. 경고등 화면에서 `source/demo_dashboard.png`로 합성 예시를 시험하거나 소모품 화면에서 기록을 확인할 수 있습니다. 기본 시연에 모델 다운로드나 API 키가 필요하지 않습니다. **전체 카탈로그, 공식 PDF·색인, Qwen 가중치·실행기는 공개용 폴더에 포함하지 않았습니다.** [CN7 연구 코드 안내](source/cn7_research/README.md)에는 코드의 출처와 분리된 입력을 설명합니다. 승인된 환경에서의 Qwen 연결 절차는 [설정 안내](docs/SETUP.md)를 참고하세요.

## 평가 기록

| 개발 평가 | 관찰 결과 |
| --- | --- |
| 기존 합성 검증 ROI | Top-1 48/48, 정답 수용 41/48 (85.4%), 이전 31/48 (64.6%), 약 20.8%p 개선, 보류 7 |
| 자체 합성 단일 기호 | 정답 수용 119/120 (99.2%) |
| 자체 합성 미지원 기호 | 오수용 0/40 |
| 기존 합성 개발 ROI | 정답 수용 39/48 |
| 기존 합성 검증 미지원 기호 | 오수용 0/8 |
| 합성 계기판 | 12장에 포함된 표시 종류 23/24 확인 |
| 사용자 제공 기호 이미지 | 충전 계통·TPMS 2/2 회귀 |
| 실제 Qwen 질문 1건 | 공식 PDF 물리 121쪽·인쇄 5-9쪽·35–38행 인용. 모델 프로세스 7.825초, 전체 UI 10.019초 |

ROI는 지정 기호 영역입니다. 정답 수용률은 보류까지 분모에 포함합니다. 자체 합성은 참조와 도안 계열을 공유하며 실제 차량 정확도를 나타내지 않습니다. 기존 검증에서는 정답 수용률이 85.4%였습니다. [성능 집계](results/METRICS.json) · [혼동행렬](results/CONFUSION.csv) · [실제 Qwen 기록](results/QWEN_RESTART_BROWSER.json)

## 주요 화면

[엔진 경고등 후보](screenshots/engine.png) · [엔진 오일 압력 후보](screenshots/oil.png)

## 기술적 과제와 발전 방향

서로 비슷한 기호의 후보 분리, 노란색 경고등의 품질 검사, 여러 표시의 영역 분리, 근거와 차량 사양의 일치를 다뤘습니다. 실차 일반화는 별도 촬영 자료로 검증해야 합니다. 간접적으로 표현된 해외 판매 사양에 국내 매뉴얼 근거가 적용될 수 있으므로 판매 시장·연식·판본을 더 폭넓게 검증해야 합니다. 현 단계는 localhost에서 실행하는 교육용 시연입니다.

교수자용 확정 보고서는 별도 제출합니다. 제조사 매뉴얼 원문과 사용자 원본 이미지는 재배포하지 않습니다. 자체 제작 합성 자료와 제3자 자산의 범위는 [공개 자료 및 라이선스 안내](docs/ASSET_NOTICES.md)에 기재했습니다.


## 참고 자료와 라이선스

[Qwen 모델 카드](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) · [llama.cpp](https://github.com/ggml-org/llama.cpp) · [TinyCLIP 논문](https://openaccess.thecvf.com/content/ICCV2023/html/Wu_TinyCLIP_CLIP_Distillation_via_Affinity_Mimicking_and_Weight_Inheritance_ICCV_2023_paper.html) · [HOG 논문](https://doi.org/10.1109/CVPR.2005.177) · [의존성 고지](docs/DEPENDENCY_LICENSES.md)
