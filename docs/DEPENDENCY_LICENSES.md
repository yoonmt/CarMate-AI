# 직접 의존성 확인

기존 Windows Python 환경에서 12개 고정 버전과 `pip check`를 확인했다. 아래 내용은 설치된 패키지의 메타데이터와 공급자 고지의 요약이다. 시스템 전이 의존성 전체에 대한 법적 적합성 판정은 포함하지 않는다.

| 직접 의존성 | 고정 버전 | 확인한 표기 또는 근거 |
| --- | --- | --- |
| Streamlit | 1.51.0 | Apache 2.0 |
| Playwright | 1.55.0 | Apache 2.0 |
| ONNX Runtime | 1.23.2 | MIT |
| tokenizers | 0.23.3 | 업스트림 Apache 2.0 안내 |
| Pillow | 12.3.0 | MIT-CMU |
| psutil | 7.2.2 | BSD 3-Clause |
| pypdf | 6.21.4 | [BSD 3-Clause](https://github.com/py-pdf/pypdf/blob/main/LICENSE) |
| pdfplumber | 0.11.9 | 업스트림 MIT 안내 |
| jsonschema | 4.26.0 | MIT |
| safetensors | 0.8.0 | 업스트림 Apache 2.0 안내 |
| SciPy | 1.17.1 | 업스트림 BSD 계열 및 설치 배포판 구성 고지 |
| NumPy | 2.4.6 | 설치 배포판 표기 BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |

[Tokenizers](https://github.com/huggingface/tokenizers/blob/main/LICENSE) · [pdfplumber](https://github.com/jsvine/pdfplumber/blob/stable/LICENSE.txt) · [safetensors](https://github.com/safetensors/safetensors/blob/main/LICENSE) · [SciPy](https://github.com/scipy/scipy/blob/main/LICENSE.txt)

