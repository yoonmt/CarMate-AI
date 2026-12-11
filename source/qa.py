"""Phase 3 retrieval and constrained local generation for pinned, separated corpora."""
from collections import Counter
from pathlib import Path
from time import perf_counter
from hashlib import file_digest
import json
import re
import subprocess
import threading
import psutil

from search import Searcher, words, expanded
from quality_search import QualitySearcher

METHODS=("exact_keyword","bm25","character_tfidf","hybrid","quality","dense")
DEFAULT="hybrid"

def tokens(text):
    return set(words(text))

class Retrieval:
    def __init__(self,path,encoder_dir=None):
        self.searcher=QualitySearcher(path)
        self.base=self.searcher.base
        self.chunks=self.base.chunks
        self.encoder=None
        self.vectors=None
        self.encoder_dir=encoder_dir

    def search(self,query,method=DEFAULT):
        if method=="exact_keyword":
            q=tokens(query)
            rows=[(len(q&tokens(r["title"]+" "+r["text"])),r) for r in self.chunks]
            return [r for n,r in sorted(rows,key=lambda row:-row[0]) if n][:3]
        if method=="dense":
            if self.encoder_dir is None:
                raise FileNotFoundError("Pinned embedding files unavailable")
            if self.encoder is None:
                from dense import Encoder, passages
                self.encoder=Encoder(self.encoder_dir)
                self.vectors=self.encoder.encode(list(passages(self.chunks)))
            scores=self.vectors @ self.encoder.encode([query])[0]
            return [self.chunks[int(i)] for i in scores.argsort()[::-1][:3]]
        return self.searcher.search(query,{"bm25":"keyword","character_tfidf":"vector"}.get(method,method),3)

def gate(question,hits,demo):
    q=question.casefold()
    if demo and re.search(r"아반떼|쏘렌토|렉서스|테슬라|cn[78]|(?:19|20)\d{2}년형|다른 차종",q):
        return "other_vehicle"
    if re.search(r"분해|우회|제거|토크|\bpsi\b|\bnm\b|교환\s*주기|교체\s*주기",q):
        return "unverified_maintenance_or_safety"
    if demo and re.search(r"\b(?:d|n)\s*(?:에서|로|에).*(?:열|켜)|.*후진.*\b(?:d|n)\s*(?:에서|로|에)",q):
        return "unverified_premise"
    # Require a concrete overlapping content term, not merely any retrieval score.
    terms={t for t in tokens(question) if len(t)>1 and t not in {"방법","알려주세요","무엇","어디","그거","차량","있나요"}}
    if not any(terms & tokens(r["title"]+" "+r["section"]+" "+r["text"]) for r in hits):
        return "insufficient_relevance"
    return None

def parse_natural(raw,evidence):
    """Allow the LLM to compose Korean prose using cited clauses and neutral connectors."""
    claims=[]
    if raw.strip()=="보류":
        return None
    for line in raw.strip().splitlines():
        m=re.fullmatch(r"\s*\[(\d+)\]\s*(.+?)\s*",line)
        if not m or not 1<=int(m[1])<=len(evidence):
            return None
        phrase=m[2]
        check=re.sub(r"^(?:먼저|그리고|또한|이어서|마지막으로)\s*,?\s+","",phrase).strip()
        matched=evidence[int(m[1])-1]
        # Literal clause verification prevents unsupported figures, instructions and claims.
        allowed_sentences={x.strip().rstrip(".!?。") for x in re.split(r"(?<=[.!?。])\s+|\n",matched["text"])}
        if check.rstrip(".!?。") not in allowed_sentences or len(check)<8:
            return None
        claims.append((phrase,int(m[1])-1))
    if not claims or len(claims)>3:
        return None
    return {"answer":" ".join(x for x,_ in claims),
            "citations":list(dict.fromkeys(i for _,i in claims))}

def infer(runner,model,expected_hash,query,evidence,style):
    if not runner.is_file() or not model.is_file():
        return None,{}, "model_missing"
    with model.open("rb") as f:
        if file_digest(f,"sha256").hexdigest()!=expected_hash:
            return None,{},"model_hash_mismatch"
    text="\n".join(f"[{i+1}] {r['text']}" for i,r in enumerate(evidence))
    sentences=[]
    if style=="selection":
        sentences=[(s.strip(),i) for i,r in enumerate(evidence) for s in re.split(r"(?<=[.!?。])\s+|\n",r["text"]) if len(s.strip())>=6][:8]
        text="\n".join(f"{i+1}. {s}" for i,(s,_) in enumerate(sentences))
        instruction="Select a single evidence sentence that answers the question. Output its digit only. Use 0 if insufficient."
    else:
        instruction=("한국어로 질문에 답하세요. 한 줄에 출처 [번호] 뒤에 근거 문장 전체를 그대로 쓰세요. "
                     "복수 근거는 줄을 나눠 최대 세 줄로 연결하세요. 첫머리에 '먼저', '또한', '그리고'를 붙여도 됩니다. "
                     "질문에 필요한 근거가 없거나 전제가 틀리면 보류만 출력하세요. 다른 설명, 숫자, 기호를 추가하지 마세요.")
    prompt=("<|im_start|>system\n"+instruction+"<|im_end|>\n<|im_start|>user\n"+
            json.dumps({"question":query,"sources":text},ensure_ascii=False)+"<|im_end|>\n<|im_start|>assistant\n")
    cmd=[str(runner),"-m",str(model),"-ngl","0","-t","4","-c","2048","-n","4" if style=="selection" else "160",
         "--temp","0","--no-display-prompt","--no-conversation","--no-warmup","--simple-io","-p",prompt]
    if style=="selection":
        cmd.extend(["--grammar","root ::= [0-8]"])
    if style=="natural":
        allowed_lines=[]
        for i,row in enumerate(evidence,1):
            for sentence in re.split(r"(?<=[.!?。])\s+|\n",row["text"]):
                sentence=sentence.strip()
                if 8<=len(sentence)<=220:
                    for prefix in ("","먼저, ","또한, ","그리고, "):
                        allowed_lines.append(json.dumps(f"[{i}] {prefix}{sentence}",ensure_ascii=False))
        if not allowed_lines:
            return None,{},"insufficient_evidence"
        grammar=r'root ::= "보류" | line ("\n" line)? ("\n" line)?' + "\nline ::= "+" | ".join(allowed_lines)
        cmd.extend(["--grammar",grammar])
    t=perf_counter()
    child_peak=0
    family_peak=0
    flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          encoding="utf8",errors="replace",creationflags=flags) as process:
        stop=threading.Event()
        def sample():
            nonlocal child_peak,family_peak
            parent=psutil.Process()
            while not stop.is_set():
                try:
                    child=psutil.Process(process.pid).memory_info().rss
                    child_peak=max(child_peak,child)
                    family_peak=max(family_peak,child+parent.memory_info().rss)
                except psutil.Error:
                    pass
                stop.wait(.04)
        worker=threading.Thread(target=sample,daemon=True)
        worker.start()
        try:
            stdout,_=process.communicate(timeout=75)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return None,{"seconds":perf_counter()-t,"child_rss":child_peak,"family_rss":family_peak},"timeout"
        finally:
            stop.set()
            worker.join()
    stats={"seconds":perf_counter()-t,"child_rss":child_peak,"family_rss":family_peak,"raw":stdout}
    stdout=re.sub(r"\s*\[end of text\]\s*$","",stdout).strip()
    if process.returncode:
        return None,stats,"runner_error"
    if style=="natural":
        result=parse_natural(stdout,evidence)
    else:
        match=re.fullmatch(r"\s*([0-8])\s*",stdout)
        n=int(match[1]) if match else 0
        result={"answer":sentences[n-1][0],"citations":[sentences[n-1][1]]} if 1<=n<=len(sentences) else None
    return result,stats,"accepted" if result else "held_by_validator"






