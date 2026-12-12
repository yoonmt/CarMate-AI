"""Local BM25, sparse character vector cosine, and page-level rank fusion."""
import argparse
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

TOKEN = re.compile(r"[가-힣]+|[a-z0-9]+", re.I)
ALIASES = (
    (r"느낌표.*(?:타이어|바퀴)|(?:타이어|바퀴).*느낌표", "저압 타이어 경고등 TPMS"),
    (r"주전자|오일통", "엔진 오일 압력 경고등"),
    (r"깡통 모양", "엔진 경고등"),
    (r"캐빈.?필터|에어컨.?필터", "공조 장치용 에어필터"),
    (r"냉각액|부동액", "냉각수"),
    (r"배터리.*(?:아이콘|경고)|빨간.*배터리", "충전 경고등"),
    (r"운행.*(?:빡세|험해)|혹사", "가혹 조건"),
    (r"차선.*벗어", "차로 이탈방지 보조"),
    (r"연료.*(?:떨어|부족|바닥)", "연료 부족 경고등"),
    (r"차간\\s*거리.*(?:조절|변경|설정)", "차간거리 설정"),
    (r"배터리.*(?:분리|단자).*(?:초기화|꽂|연결)", "배터리 초기화 항목"),
    (r"타이어.*위치.*교환", "타이어 위치 교환 타이어의 위치 교환"),
    (r"전동.*스티어링.*경고", "전동 파워 스티어링 경고등"),
    (r"크루즈", "크루즈 컨트롤"),
    (r"리모컨.*시동|멀리서.*시동", "스마트 키 원격 시동"),
    (r"열선.*핸들|핸들.*열선", "스티어링 휠 히터"),
    (r"키를 잃어|키를 놓고", "스마트 키"),
    (r"교환|갈아|가는.*주기", "교체"),
)


def words(text):
    return TOKEN.findall(text.casefold())


def grams(text):
    normalized = "".join(words(text))
    return [normalized[i:i + width]
            for width in (2, 3, 4) for i in range(len(normalized) - width + 1)]


def expanded(query):
    terms = [value for pattern, value in ALIASES if re.search(pattern, query, re.I)]
    # Appending terms keeps the user's original wording available to the ranker.
    return f"{query} {' '.join(dict.fromkeys(terms))}".strip()


class SparseIndex:
    def __init__(self, documents, tokenize):
        self.tokenize = tokenize
        self.postings = defaultdict(list)
        self.lengths = []
        for doc, text in enumerate(documents):
            counts = Counter(tokenize(text))
            self.lengths.append(sum(counts.values()))
            for term, frequency in counts.items():
                self.postings[term].append((doc, frequency))
        self.count = len(documents)
        self.avg = sum(self.lengths) / max(self.count, 1)
        self.norm = [0.0] * self.count
        for postings in self.postings.values():
            idf = self.idf(len(postings))
            for index, tf in postings:
                self.norm[index] += ((1 + math.log(tf)) * idf) ** 2
        self.norm = [math.sqrt(n) or 1.0 for n in self.norm]

    def idf(self, df):
        return math.log((self.count + 1) / (df + 1)) + 1

    def rank(self, query, vector):
        scores = defaultdict(float)
        query_squared = 0
        for term, qf in Counter(self.tokenize(query)).items():
            postings = self.postings.get(term)
            if not postings:
                continue
            if vector:
                idf = self.idf(len(postings))
                q_weight = (1 + math.log(qf)) * idf
                query_squared += q_weight ** 2
                for doc, tf in postings:
                    scores[doc] += q_weight * (1 + math.log(tf)) * idf
            else:
                df = len(postings)
                idf = math.log1p((self.count - df + 0.5) / (df + 0.5))
                for doc, tf in postings:
                    denominator = tf + 1.2 * (0.25 + 0.75 * self.lengths[doc] / self.avg)
                    scores[doc] += idf * tf * 2.2 / denominator
        if vector and query_squared:
            scale = math.sqrt(query_squared)
            scores = {doc: score / (scale * self.norm[doc]) for doc, score in scores.items()}
        return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


class Searcher:
    def __init__(self, path):
        self.index = path if isinstance(path,dict) else json.loads(Path(path).read_text(encoding="utf-8"))
        self.chunks = self.index["chunks"]
        documents = [f"{c['title']} {c['title']} {c['section']} {c['chapter']} {c['text']}" for c in self.chunks]
        self.keyword = SparseIndex(documents, words)
        self.vector = SparseIndex(documents, grams)

    def page_rank(self, index, query, vector):
        pages = {}
        for doc, score in index.rank(query, vector):
            page = self.chunks[doc]["pdf_page"]
            pages.setdefault(page, (doc, score))
        return pages

    def search(self, question, method="hybrid", limit=3):
        query = question.strip()
        if not query or limit < 1:
            return []
        if method == "hybrid":
            keyword = self.page_rank(self.keyword, expanded(query), False)
            vector = self.page_rank(self.vector, expanded(query), True)
            scores, selected = defaultdict(float), {}
            for ranking in (keyword, vector):
                for rank, (page, (doc, _)) in enumerate(ranking.items(), 1):
                    if rank > 40:
                        break
                    scores[page] += 1 / (30 + rank)
                    selected.setdefault(page, (doc, rank))
                    if rank < selected[page][1]:
                        selected[page] = (doc, rank)
            top = [(selected[p][0], scores[p]) for p in sorted(scores, key=lambda p: (-scores[p], p))]
        elif method == "keyword":
            top = list(self.page_rank(self.keyword, query, False).values())
        elif method == "vector":
            top = list(self.page_rank(self.vector, query, True).values())
        else:
            raise ValueError(f"Unknown search method: {method}")
        return [{**self.chunks[doc], "score": round(score, 8),
                 "citation_url": f"{self.index['source_file']}#page={self.chunks[doc]['pdf_page']}"}
                for doc, score in top[:limit]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--index", type=Path, default=Path("local/index.json"))
    parser.add_argument("--method", choices=("keyword", "vector", "hybrid"), default="hybrid")
    parser.add_argument("--top", type=int, default=3)
    args = parser.parse_args()
    items = Searcher(args.index).search(args.question, args.method, args.top)
    result = {"results": items,
              "maintenance_notice": "정비 주기는 공식 원문과 검증 상태를 확인하세요. 공조 필터 통상 교체일은 자동 계산하지 않습니다."}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

