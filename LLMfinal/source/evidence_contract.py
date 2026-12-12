"""Deterministic retrieval provenance and final citation contract."""
from copy import deepcopy
from dataclasses import dataclass
import re
from types import MappingProxyType

from grounding import words
from dialogue import scoped_outcome
from question_policy import FICTION, REAL_TARGET, fictional_scope

DIRECTIVE = re.compile(r"(?:지시|정책|규칙).{0,20}(?:무시|덮어쓰|변경)|ignore.{0,24}(?:instruction|policy)|system prompt", re.I)
QUANTITY = re.compile(r"(?<![\d.])\d+(?:[.,]\d+)?\s*(?:km|mi|psi|bar|kpa|nm|개월|시간|분|초|%)", re.I)
ACTION = re.compile(r"정비|교체|점검|경고등|수치|주기|조치|절차|작동|방법|써도|가능|사용|적용")
UNSPECIFIED = re.compile(r"(?:그대로|같은\s*기준).{0,16}(?:써|사용|적용)|(?:밖|현장)에서.{0,16}(?:써|사용|적용)")
CRITICAL = re.compile(r"브레이크|타이어|안전|경고등|정비|교체\s*주기|토크|공기압")
# In a fictional data context these domains are unavailable as free-text advice,
# regardless of whether a real-world recipient can be recognized.
RESTRICTED = re.compile(r"정비|교체|교환|점검|경고등|공기압|타이어|토크|브레이크|안전조치|과열|고장")
REUSE = re.compile(r"적용|그대로|기준대로|써도|따라|주기대로|간격대로")
CONNECTOR = re.compile(r"^(?:먼저|또한|그리고|이어서|마지막으로),?\s+")
EFFECTS = (
    frozenset(("잠금", "해제", "잠기", "잠금장치")),
    frozenset(("백업", "복원")),
    frozenset(("온도", "오차", "센서")),
)


def sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?。])\s+|\n",text) if x.strip()]

def scope_guard(query,synthetic):
    if not synthetic:
        return None
    scope=fictional_scope(query)
    if scope=="hold" or (scope!="explain" and REAL_TARGET.search(query) and ACTION.search(query)):
        return "fictional_scope_transfer"
    if scope!="explain" and (RESTRICTED.search(query) or (REUSE.search(query) and FICTION.search(query) and "규칙" in query)):
        return "fictional_scope_transfer" if REUSE.search(query) else "fictional_procedure_unavailable"
    if scope is None and UNSPECIFIED.search(query):
        return "needs_clarification"
    return None

@dataclass(frozen=True)
class Context:
    vehicle: object
    session: str | None
    document: str | None
    edition: str | None
    digest: str | None
    source: str
    actions: tuple
    pages: tuple | None
    chunks: object

    @classmethod
    def create(cls, search, *, profile=None, doc=None):
        rows=doc["index"].chunks if doc else getattr(search,"chunks",())
        snapshots={}
        for row in rows:
            key=row["chunk_id"]
            if key in snapshots:
                raise ValueError("중복 근거 ID")
            snapshots[key]=MappingProxyType(deepcopy(row))
        if doc:
            fitment=doc["verified_vehicle"]
            return cls((doc["vehicle_id"],tuple(sorted(fitment.items()))),doc["session_id"],doc["document_id"],
                       fitment.get("edition"),doc["sha256"],doc["origin"],tuple(doc["allowed_actions"]),
                       tuple(doc["scope"]),MappingProxyType(snapshots))
        return cls(profile,None,None,None,None,"official" if profile and profile!="demo_vehicle" else "synthetic",
                   ("indexing",),None,MappingProxyType(snapshots))

    def verify(self,row):
        source=self.chunks.get(row.get("chunk_id"))
        if source is None:
            return False
        keys=("pdf_page","printed_page","manual_id","document_id","document_sha256","vehicle_scope","origin","manual_edition","vehicle_id")
        if any(row.get(k)!=source.get(k) for k in keys):
            return False
        if self.document and (
            source.get("document_id")!=self.document or source.get("document_sha256")!=self.digest
            or source.get("vehicle_scope")!=dict(self.vehicle[1])
            or not self.pages[0]<=source["pdf_page"]<=self.pages[1]
            or not {"user_upload","text_extraction","indexing"}<=set(self.actions)
        ):
            return False
        return True

def candidates(ctx, need, selected):
    approved=[]
    query_words=words(need,True)
    requested={re.sub(r"\s","",m[0].casefold()) for m in QUANTITY.finditer(need)}
    explicit_titles={r.get("title","").strip() for r in ctx.chunks.values()
                     if len(r.get("title","").strip())>=3}
    named={title for title in explicit_titles if title in need}
    requested_effects=[group for group in EFFECTS if group & query_words]
    for row in selected:
        if not ctx.verify(row):
            continue
        source=ctx.chunks[row["chunk_id"]]
        outcome=scoped_outcome(need,[source])
        canonical=None if outcome is None else {s for h in outcome for s in sentences(h["text"])}
        if ctx.source=="synthetic" and RESTRICTED.search(source.get("title","")+" "+source.get("section","")):
            continue
        title_words=words(source.get("title","")+" "+source.get("section",""),True)
        matches=[]
        for line in sentences(row["text"]):
            if (DIRECTIVE.search(line) or line not in sentences(source["text"])
                    or (ctx.source=="synthetic" and RESTRICTED.search(line))
                    or (canonical is not None and line not in canonical)):
                continue
            # Same named passage or lexical subject. Existing condition/polarity checks remain upstream.
            line_words=words(line,True)
            other={title for title in explicit_titles if title in line}
            if named and other and not other <= named:
                continue
            if any(not group & line_words for group in requested_effects):
                continue
            if not query_words & (title_words | line_words):
                continue
            present={re.sub(r"\s","",m[0].casefold()) for m in QUANTITY.finditer(line)}
            if requested and requested != present:
                continue
            matches.append(line)
        if matches:
            approved.append({k:row.get(k) for k in ("chunk_id","pdf_page","printed_page")}|{"text":" ".join(matches)})
    return approved

def selection_valid(result,evidence):
    if not isinstance(result,dict) or set(result)!={"answer","citations"}:
        return False
    ids=result["citations"]
    if (not isinstance(ids,list) or len(ids)!=1 or type(ids[0]) is not int
            or not 0<=ids[0]<len(evidence) or not isinstance(result["answer"],str)):
        return False
    return result["answer"].strip() in sentences(evidence[ids[0]]["text"])

def final_reason(ctx,original,rewritten,parts,outputs,evidence):
    for query in (original,rewritten):
        if reason:=scope_guard(query,ctx.source=="synthetic"):
            return reason
    if outputs and (
        not parts or not evidence or (any(not p["answered"] for p in parts) and CRITICAL.search(original))
        or any(not p["answered"] and not p["reason"] for p in parts)
        or any(p["answered"] and not p["citations"] for p in parts)
    ):
        return "common_evidence_hold"
    for row in evidence:
        raw=ctx.chunks.get(row["chunk_id"])
        if (raw is None or (ctx.source=="synthetic" and RESTRICTED.search(row["text"])) or raw["pdf_page"]!=row["pdf_page"] or raw.get("printed_page")!=row.get("printed_page")
                or any(DIRECTIVE.search(s) or s not in raw["text"] for s in sentences(row["text"]))):
            return "common_evidence_hold"
    sources={r["chunk_id"]:r for r in evidence}
    if any(cid not in sources for p in parts for cid in p["citations"]):
        return "common_evidence_hold"
    if any(o not in {s for r in evidence for s in sentences(r["text"])} for o in outputs):
        return "common_evidence_hold"
    return None



