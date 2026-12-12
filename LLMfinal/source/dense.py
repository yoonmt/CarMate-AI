"""Offline Korean text embeddings and BM25 + dense retrieval."""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
from search import ALIASES, Searcher, SparseIndex, expanded, words

MODEL = "kekeappa/kor-static-embedding-64"
REVISION = "cd83eb6b52aa4ea0401cbff7c51c6e21d20e3d6c"
DIMENSION = 64
WEIGHT_SHA256 = "610690daedd7fb81bd2446e6ebaba191f2f0519b74334f62aa649cd69ef13fc4"
TOKENIZER_SHA256 = "cc02cedb56df2e4d3bb6b5478cef6aa0daa98930c96b46976c8acdd2432459a8"


def digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class Encoder:
    def __init__(self, model_dir):
        from safetensors.numpy import load_file
        from tokenizers import Tokenizer

        self.device = "cpu"
        weights = model_dir / "model.safetensors"
        if not weights.is_file():
            raise FileNotFoundError("Prepare the pinned model files before running offline retrieval.")
        if digest(weights) != WEIGHT_SHA256 or digest(model_dir / "tokenizer.json") != TOKENIZER_SHA256:
            raise ValueError("Model files do not match the pinned model revision")
        stored = load_file(str(weights))
        self.weights = stored["embedding.weight"] if "embedding.weight" in stored else stored["embeddings"]
        if self.weights.ndim != 2 or self.weights.shape[1] != DIMENSION:
            raise ValueError("Unexpected embedding dimension")
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.no_padding()

    def encode(self, texts):
        encoded = self.tokenizer.encode_batch(texts, add_special_tokens=False)
        vectors = np.zeros((len(texts), DIMENSION), dtype=np.float32)
        for i, item in enumerate(encoded):
            if item.ids:
                vectors[i] = self.weights[item.ids].mean(axis=0)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.where(norms > 0, norms, 1)


def passage(chunk, previous_title=""):
    heads = dict.fromkeys([chunk["title"], previous_title, chunk["section"], chunk["chapter"]])
    return " / ".join(filter(None, heads)) + "\n" + chunk["text"]


def passages(chunks):
    previous = None
    for chunk in chunks:
        neighbor = ""
        if previous and previous["pdf_page"] == chunk["pdf_page"] and chunk["kind"] == "manual_text":
            neighbor = previous["title"]
        yield passage(chunk, neighbor)
        previous = chunk


def build(index, output, model_dir):
    corpus = json.loads(index.read_text(encoding="utf8"))
    encoder = Encoder(model_dir)
    vectors = encoder.encode(list(passages(corpus["chunks"])))
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output, vectors=vectors, corpus_sha=digest(index),
                        weight_sha=digest(model_dir / "model.safetensors"),
                        tokenizer_sha=digest(model_dir / "tokenizer.json"))
    print(f"{vectors.shape[0]} x {vectors.shape[1]} float32 on {encoder.device}")


def same_page_context(chunks, doc):
    chunk = chunks[doc]
    if chunk["kind"] != "manual_text":
        return []
    return [{"chunk_id": candidate["chunk_id"], "title": candidate["title"], "text": candidate["text"]}
            for candidate in chunks[max(0, doc - 1):doc + 2]
            if candidate is not chunk and candidate["pdf_page"] == chunk["pdf_page"]
            and candidate["kind"] == "manual_text"]


class ContextSearcher:
    """Sparse-only control for inspecting the effect of additional evidence context."""
    def __init__(self, index):
        self.base = Searcher(index)
        self.index, self.chunks = self.base.index, self.base.chunks
        self.positions = {chunk["chunk_id"]: i for i, chunk in enumerate(self.chunks)}

    def search(self, query, method="hybrid_context", limit=3, query_vector=None):
        if method != "hybrid_context":
            return self.base.search(query, method, limit)
        hits = self.base.search(query, "hybrid", limit)
        return [{**hit, "context": same_page_context(self.chunks, self.positions[hit["chunk_id"]])}
                for hit in hits]


class DenseSearcher(ContextSearcher):
    def __init__(self, index, vector_path, model_dir):
        with np.load(vector_path, allow_pickle=False) as data:
            if str(data["corpus_sha"]) != digest(index):
                raise ValueError("Dense index does not match the source chunks")
            if str(data["weight_sha"]) != digest(model_dir / "model.safetensors"):
                raise ValueError("Dense index does not match the local model weights")
            if str(data["tokenizer_sha"]) != digest(model_dir / "tokenizer.json"):
                raise ValueError("Dense index does not match the local tokenizer")
            self.vectors = data["vectors"]
        super().__init__(index)
        if self.vectors.shape != (len(self.chunks), DIMENSION) or not np.isfinite(self.vectors).all():
            raise ValueError("Invalid dense index")
        self.encoder = Encoder(model_dir)
        self.lexical = SparseIndex(list(passages(self.chunks)), words)
        self.headings = ["".join(words(chunk["title"])) for chunk in self.chunks]

    def search(self, query, method="dense", limit=3, query_vector=None):
        if not query.strip() or limit < 1:
            return []
        if method not in {"dense", "hybrid_dense"}:
            return super().search(query, method, limit, query_vector)
        vector = query_vector if query_vector is not None else self.encoder.encode([query])[0]
        similarity = self.vectors @ vector
        dense = np.argsort(-similarity, kind="stable") if np.any(vector) else []
        if method == "dense":
            ranked = [(int(doc), float(similarity[doc])) for doc in dense]
        else:
            scores = defaultdict(float)
            aliases = [value for pattern, value in ALIASES
                       if re.search(pattern.replace(r"\\s", r"\s"), query, re.I)]
            lexical_query = " ".join((expanded(query), *dict.fromkeys(aliases)))
            lexical = self.lexical.rank(lexical_query, False)
            for rank, doc in enumerate(dense[:120], 1):
                scores[int(doc)] += 1.0 / (40 + rank)
            for rank, (doc, _) in enumerate(lexical[:120], 1):
                scores[doc] += 0.7 / (40 + rank)
            phrases = {"".join(words(value)) for value in aliases}
            # Match manual terminology in headings. Never use a page target.
            for doc, title in enumerate(self.headings):
                if any(len(phrase) >= 5 and phrase in title for phrase in phrases):
                    scores[doc] += 0.025
            ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
        pages, results = set(), []
        for doc, score in ranked:
            chunk = self.chunks[doc]
            page = chunk["pdf_page"]
            if page in pages:
                continue
            pages.add(page)
            context = same_page_context(self.chunks, doc) if method == "hybrid_dense" else []
            results.append({**chunk, "score": score, "context": context,
                            "citation_url": f"{self.base.index['source_file']}#page={page}"})
            if len(results) == limit:
                break
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?")
    parser.add_argument("--index", type=Path, default=Path("local/index.json"))
    parser.add_argument("--vectors", type=Path, default=Path("local/dense.npz"))
    parser.add_argument("--model", type=Path, default=Path("local/model-ko"))
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--method", choices=("dense", "hybrid_dense"), default="hybrid_dense")
    args = parser.parse_args()
    if args.build:
        build(args.index, args.vectors, args.model)
    elif args.question:
        hits = DenseSearcher(args.index, args.vectors, args.model).search(args.question, args.method)
        print(json.dumps({"results": hits, "maintenance_notice":
                          "검색은 정비 시점을 계산하지 않습니다. 공조 필터 통상 주기 보류 유지."},
                         ensure_ascii=False, indent=2))
    else:
        parser.error("Pass --build or a question")


if __name__ == "__main__":
    main()

