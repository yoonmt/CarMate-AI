# 설치 및 로컬 기능 설정

[README](../README.md)의 Windows Python 3.11 명령으로 기본 앱을 실행합니다. `source/` 레이아웃은 기존 실행기와 상대 경로를 보존하기 위해 유지했습니다. 로컬 또는 다른 PC에서 접속할 때 주소는 각 PC의 `127.0.0.1`을 뜻합니다. 이 후보는 GitHub Pages에서 Streamlit을 실행하는 호스팅 구성이 아닙니다.

## 공개 사본의 기본 시연

세 차종의 기본 카탈로그 검색과 등록, 12종 사진 후보, 2025 CN7 공식 링크, 소모품 기록, 가상 규칙 계산을 제공합니다. PDF 및 실제 공식 정비 일정의 로컬 재현에 필요한 비공개 자료는 포함하지 않았습니다. 권리가 확인된 교육 시연 자료만 사용하세요.

## 작성자 PC의 기존 승인 Qwen 환경

Qwen 질문은 별도 승인 연구 워크스페이스를 연결할 때만 활성화됩니다. 해당 작업 폴더에서 기존 `Integrated_Development/CN7_RAG_LLM_Integration/run_local.py`와 기반 모듈을 사용합니다. 원래 승인된 비동기화 연구 위치에 PDF·고정 TF-IDF 인덱스·Qwen2.5-1.5B-Instruct Q4_K_M GGUF와 llama.cpp CPU 실행기가 있어야 합니다. 이 저장소의 연구 코드 사본은 교수자 검토용입니다. 실행에 필요한 전체 연구 워크스페이스, 공식 PDF, 인덱스, 사실별 근거 및 가중치는 별도로 유지됩니다. 승인된 연구 워크스페이스가 연결된 경우 기존 UI 경로에서 기존 실행기를 호출합니다.

```powershell
$env:CARMATE_CN7_RESEARCH_WORKSPACE = (Resolve-Path '<기존 승인 연구 폴더>').Path
& .\.venv\Scripts\python.exe -B .\source\start.py --port 8635
```

기존 호출 전 메모리 기준은 5,121,662,976바이트입니다. 연구 자산이 없으면 [실제 실행 기록](../results/QWEN_RESTART_BROWSER.json)에서 결과와 범위를 확인할 수 있습니다. 새 PC 설치 및 Qwen 실험을 이 공개용 구성에서 다시 실행한 결과는 없습니다.


공개 후보의 일반 PDF 추출은 pypdf와 pdfplumber로 처리합니다. 파서 변경으로 일반 PDF의 추출 순서와 줄이 달라질 수 있습니다. 검증된 CN7 검색 인덱스는 별도 승인 연구 환경의 기존 고정 자산을 사용합니다.
