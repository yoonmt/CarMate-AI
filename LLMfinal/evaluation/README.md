# 공개 합성 평가 데이터와 코드

- `synthetic/LABELS.csv`는 PNG별 정답입니다. `singles` 160장과 `dashboards` 12장을 제공합니다.
- 기존 최종 후보의 합성 평가 루틴과 자체 도안을 사용합니다. `evaluate_public.py`는 원 평가기에서 비공개 입력 경로를 제외하고, 기존 PNG 사용 옵션과 부작용 없는 출력 경로를 추가한 버전입니다.
- `baseline/`의 두 모듈은 원 실험의 이전 비교 기준입니다.
- 제출된 `results/`는 기존 실험 기록입니다. 두 개의 새 환경 실행은 별도 폴더에 기록했습니다.

[설치와 명령](../docs/REPRODUCE.md)

