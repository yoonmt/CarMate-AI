"""Page-blind evidence reranking and separate origin/safety validation."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from warning_vlm import ManualSearch, compact

POLICY_SHA = "238502d7a8920b5b61e3c32391e56b436b92465167bee810ae0f8dcbacc1b525"

def group_coverage(text, groups):
    normalized=compact(text)
    return [any(compact(term) in normalized for term in group) for group in groups]


def pattern(label):
    return r"\s*".join(map(re.escape,label.split()))


def choose_section(spec, hits, page_chunks):
    """Select only within actually returned pages, without expected page metadata."""
    for rank,hit in enumerate(hits,1):
        chunks=page_chunks.get(hit["pdf_page"],[])
        for start,chunk in enumerate(chunks):
            initial=chunk["title"].replace(" / ", " ")+" "+chunk["text"]
            match=re.search(pattern(spec["heading"]),initial)
            if not match:
                continue
            if not spec.get("embedded") and chunk["title"].split(" / ",1)[0].strip()!=spec["heading"]:
                continue
            pieces, ids=[], []
            for offset,entry in enumerate(chunks[start:start+spec.get("window",4)]):
                body=entry["title"].replace(" / ", " ")+" "+entry["text"]
                if offset==0:
                    body=body[match.start():]
                stop=re.search(pattern(spec["end"]),body)
                pieces.append(body[:stop.start()] if stop else body)
                ids.append(entry["chunk_id"])
                text=" ".join(pieces).strip()
                found=group_coverage(text,spec["groups"])
                if all(found):
                    return {"pdf_page":hit["pdf_page"],"printed_page":hit["printed_page"],
                            "citation":hit["citation_url"],"chunk_ids":ids,
                            "excerpt":text,"retrieval_rank":rank,"safety_groups":found}
                if stop:
                    break
    return None


class SafetyManualSearch(ManualSearch):
    def __init__(self, index):
        raw=Path(index).with_name("warning_safety_policy.json").read_bytes()
        if sha256(raw).hexdigest()!=POLICY_SHA:
            raise ValueError("Warning safety policy hash mismatch")
        self.policy=json.loads(raw)
        super().__init__(index)
        self.page_chunks=defaultdict(list)
        for chunk in self.searcher.chunks:
            if chunk["kind"]=="manual_text":
                self.page_chunks[chunk["pdf_page"]].append(chunk)

    def audit(self,label):
        heading=self.policy[label["id"]]["heading"]
        query=f"{heading} {heading} 점등"
        hits=self.searcher.search(query,limit=6)
        picked=choose_section(self.policy[label["id"]],hits,self.page_chunks)
        return hits,picked

    def retrieve(self,label):
        if label["id"] not in self.policy:
            return {"status":"unsupported_safety_policy","pdf_page":None,"printed_page":None,
                    "excerpt":None,"meaning_summary":None}
        hits,picked=self.audit(label)
        source=label["source"]
        missing={"status":"mismatch" if hits else "not_found","pdf_page":None,"printed_page":None,
                 "excerpt":None,"meaning_summary":None}
        if not picked or (picked["pdf_page"],picked["printed_page"])!=(source["pdf_page"],source["printed_page"]):
            return missing
        spec=self.policy[label["id"]]
        if "supplement" in spec:
            rule=spec["supplement"]
            warnings=self.searcher.search(rule["query"],limit=6)
            extra=choose_section(rule,warnings,self.page_chunks)
            if not extra or extra["pdf_page"]!=source["pdf_page"]+rule["expected_offset"]:
                return {**missing,"status":"incomplete_safety_evidence"}
            picked["supplementary_evidence"]=[extra]
        if "scope_note" in spec:
            picked["scope_note"]=spec["scope_note"]
        return {**picked,"status":"matched","meaning_summary":label.get("meaning_summary")}

