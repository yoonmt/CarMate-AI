# 공개 제출본 재현 안내

## 기본 실행

Windows PowerShell과 Python 3.11 x64로 `LLMfinal`에서 실행합니다. 가상환경에는 공개 의존성만 설치합니다. 인터넷 연결은 패키지 설치에 필요합니다.

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m pip check
& .\.venv\Scripts\python.exe -B .\source\start.py --port 8635
```

[로컬 앱](http://127.0.0.1:8635)에서 CN7 가솔린 사양을 등록하고 공식 매뉴얼 링크를 확인합니다. 사진 분석에는 `evaluation/synthetic/singles/ENGINE-1.png`를 사용하고, 소모품 기록에는 현재 12,000 km, 최근 5,000 km와 교체 날짜를 입력합니다. 입력 확인란을 선택하고 교체 기록을 확인합니다. 등록 차량의 기록은 세션에 표시됩니다.

서버를 띄우지 않는 동일 코드의 점검은 다음과 같습니다.

```powershell
& .\.venv\Scripts\python.exe -B .\evaluation\smoke.py
```

## 공개 합성 평가

`evaluation/synthetic`에는 12종 지원 기호 120장, 미지원 기호 40장, 두 기호가 배치된 합성 계기판 12장과 라벨 CSV가 있습니다. `source/warning_glyphs.py`와 `evaluation/evaluate_public.py`의 기존 자체 도안 및 합성 변환을 사용했습니다. 동일 도안 계열을 사용하는 기준·평가 자료의 비교이므로 독립 실차 성능 지표로 사용하지 않습니다.

```powershell
& .\.venv\Scripts\python.exe -B .\evaluation\evaluate_public.py --use-existing --output .\evaluation-run
```

지정한 출력 폴더는 아직 존재하지 않아야 합니다. PNG를 다시 생성하려면 복제본에서 `evaluation/synthetic`을 다른 곳으로 옮겨둔 후 `--use-existing` 없이 실행합니다. 결과는 지정한 출력 폴더에 생성되며 원래 `results/`를 변경하지 않습니다. 표본별 시간은 환경마다 달라집니다.

## 별도 자산과 재현 제한

| 자산 | 확보와 사용 범위 |
| --- | --- |
| 공식 매뉴얼 PDF | [현대자동차 2025 CN7 한국어 포털](https://ownersmanual.hyundai.com/manual/%EC%95%84%EB%B0%98%EB%96%BC?countryCode=A99&langCode=ko_KR&projCode=CN7&year=2025)에서 열람할 수 있습니다. 별도 사용 권한을 확인한 환경에만 저장합니다. 제조사 PDF와 고정 색인, 줄 단위 근거 데이터는 공개 후보에서 제외했습니다. 포털 자료를 내려받아도 고정 색인과 근거 계약이 자동으로 생성되지는 않습니다. |
| Qwen GGUF | [Qwen 공식 모델 카드](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF)에서 `qwen2.5-1.5b-instruct-q4_k_m.gguf` 파일을 별도 확보합니다. 원 연구의 SHA-256은 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`이며 PowerShell `Get-FileHash`로 확인합니다. |
| llama.cpp | [공식 Windows CPU 빌드](https://github.com/ggml-org/llama.cpp/releases)를 별도 폴더에 풀어 실행기와 동봉 DLL을 유지합니다. 공식 최신 빌드의 설치와 원 실험 재현은 별개입니다. 원 실행기의 SHA-256은 `d224ac8f75bcc5034f655b4d46a7f0d4951903187bdce600beaeb1b3974f1fa6`이며, 동일 공개 배포 태그는 확인되지 않았습니다. 기존 연구 실행기는 해시 일치를 요구합니다. |
| 이전 합성 ROI / 사용자 제공 기호 | 이전 합성 ROI는 데이터 권리 원장에 공개 배포 제한이 있고, 사용자 제공 기호는 공개 권한이 확인되지 않았습니다. 과거 결과는 `results/`에서 확인할 수 있습니다. |
| TinyCLIP | 이전 비교 실험의 모델입니다. 현재 공개 앱의 시각 후보 평가에는 가중치가 필요하지 않습니다. |

공개 코드만으로 기존 공식 CN7 Qwen 답변이나 과거 ROI·사용자 원본 실험을 재현할 수 없습니다. 승인된 연구 환경이 있는 경우 기존 실행기 연결은 [설치 안내](SETUP.md)를 따릅니다. 이번 새 Windows 환경에서는 외부 모델 설치나 실제 추론을 실행하지 않았습니다.


## 기존 새 환경 확인 결과

Windows x64 Python 3.11.9에서 패키지 설치와 pip check, CN7 등록, 제조사 링크, Qwen 미설정 시 보류, 소모품 기록 입력을 확인했습니다. 제공 PNG로 재평가한 결과는 지원 정답 수용 119/120, 미지원 오수용 0/40, 계기판 표시 23/24입니다. 합성 표본이며, 실차 계기판에 대한 일반화는 확인되지 않았습니다.
