"""Search the local CN7 manual using fielded sparse retrieval."""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from dense import same_page_context
from search import ALIASES, Searcher, SparseIndex, grams, words

DOMAIN = (
    (r"차체자세|자세\s*제어|\besc\b", "차체자세 제어 장치 ESC 작동 표시등"),
    (r"외장\s*램프|램프.*단선", "외장램프 단선 표시등"),
    (r"tpms.*(?:기온|온도)|(?:기온|온도).*tpms", "저압 타이어 공기압 온도 TPMS"),
    (r"스마트\s*키.*(?:차 안|실내).*(?:없|인식)", "키 확인 표시등 스마트 키 인식"),
    (r"스마트\s*키.*(?:밖에서|걸어\s*둔).*시동|시동.*리모컨", "스마트 키 원격 시동"),
    (r"핸들.*히터|히터.*핸들", "스티어링 휠 히터 열선"),
    (r"선루프.*(?:학습|초기화)|퓨즈.*선루프", "선루프 초기화"),
    (r"와이퍼.*(?:세우|위치|정비)", "와이퍼 블레이드 서비스 포지션"),
    (r"(?:냉각|부동액).*(?:새|누수|샘)", "냉각장치 누수 정기 점검"),
    (r"(?:먼지|비포장).*에어\s*클리너", "에어클리너 필터 가혹 조건"),
    (r"(?:임시|예비)\s*타이어.*(?:연한|제조일|노화)", "타이어 제조일 교체"),
    (r"스마트\s*트렁크|트렁크.*자동.*열", "자동 오픈 스마트 트렁크"),
)
STOP = {"차에서", "차에", "경우", "가요", "어떻게", "어떤", "싶어요", "있나요",
        "되나요", "알려줘", "알려주세요", "하는", "할", "가장", "어디", "무엇"}


def canonical(query):
    return list(dict.fromkeys(value for pattern, value in (*DOMAIN, *ALIASES)
                              if re.search(pattern.replace(r"\\s", r"\s"), query, re.I)))


class QualitySearcher:
    def __init__(self, index):
        self.base = Searcher(index)
        self.index, self.chunks = self.base.index, self.base.chunks
        body = [c["text"] for c in self.chunks]
        headings = [c["title"] for c in self.chunks]
        self.body = SparseIndex(body, words)
        self.title = SparseIndex(headings, grams)
        self.normalized_titles = ["".join(words(s)) for s in headings]

    def search(self, query, method="baseline_context", limit=3):
        if method == "baseline_context":
            hits = self.base.search(query, "hybrid", limit)
            by_id = {c["chunk_id"]: i for i, c in enumerate(self.chunks)}
            return [self.with_context(hit, by_id[hit["chunk_id"]]) for hit in hits]
        if method != "quality":
            return self.base.search(query, method, limit)
        if not query.strip() or limit < 1:
            return []
        concepts = canonical(query)
        compact = " ".join(t for t in words(query) if t not in STOP)
        expanded = " ".join([compact, *concepts])
        title_query = " ".join(concepts) or compact
        rankings = (
            (1.05, self.base.vector.rank(query, True)),
            (0.9, self.base.vector.rank(expanded, True)),
            (1.0, self.base.keyword.rank(expanded, False)),
            (0.55, self.body.rank(expanded, False)),
            (0.65 if concepts else 0.35, self.title.rank(title_query, True)),
        )
        scores = defaultdict(float)
        for weight, ranked in rankings:
            for rank, (doc, _) in enumerate(ranked[:90], 1):
                scores[doc] += weight / (20 + rank)
        phrases = ["".join(words(p)) for p in concepts]
        for doc in scores:
            bonus = 0.017 if any(len(p) >= 5 and p in self.normalized_titles[doc] for p in phrases) else 0
            scores[doc] += bonus
        used, result = set(), []
        for doc in sorted(scores, key=lambda d: (-scores[d], d)):
            chunk = self.chunks[doc]
            page = chunk["pdf_page"]
            if page in used:
                continue
            used.add(page)
            hit = {**chunk, "score": round(scores[doc], 8),
                   "citation_url": f"{self.index['source_file']}#page={page}"}
            result.append(self.with_context(hit, doc))
            if len(result) == limit:
                break
        return result

    def with_context(self, hit, doc):
        return {**hit, "context": same_page_context(self.chunks, doc)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--index", type=Path, default=Path("local/index.json"))
    parser.add_argument("--method", choices=("quality", "keyword", "vector", "hybrid", "baseline_context"),
                        default="baseline_context")
    parser.add_argument("--top", type=int, default=3)
    args = parser.parse_args()
    results = QualitySearcher(args.index).search(args.question, args.method, args.top)
    print(json.dumps({"results": results, "maintenance_notice":
                      "검색은 정비일을 계산하지 않습니다. 공조 필터 통상 주기 보류 유지."},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

