"""Citation-only support for session documents; never creates calculator rules."""
import re

WARNINGS={
    "ENGINE":"엔진 경고등","OIL":"엔진 오일 압력 경고등","CHARGE":"충전 경고등",
    "BRAKE":"브레이크 경고등","ABS":"ABS 경고등","TPMS":"저압 타이어 경고등",
    "FUEL":"연료 부족 경고등","MASTER":"통합 경고등",
}
def citation(row,text):
    return {k:row[k] for k in ("document_id","document_sha256","pdf_page","printed_page")}|{"text":text}

def warning_evidence(doc,warning_id):
    heading=WARNINGS.get(warning_id)
    if not heading:
        return []
    # Exact headings only. Ambiguous pages and headings are held.
    chunks=[row for row in doc["index"].chunks if row["title"].strip()==heading and row["text"].strip()]
    if len({row["pdf_page"] for row in chunks})!=1:
        return []
    return [citation(chunks[0],chunks[0]["text"][:650])]

def maintenance_candidates(doc,item):
    heading=f"정비: {item.strip()}"
    groups={}
    excerpts=[]
    malformed=False
    for row in doc["index"].chunks:
        if row["title"].strip()!=heading:
            continue
        for line in row["text"].splitlines():
            if not line.strip():
                continue
            excerpts.append(citation(row,line))
            m=re.fullmatch(r"(통상|가혹) (최초|반복) (점검|교체): (.+)",line.strip())
            if not m:
                malformed=True
                continue
            criteria=m[4]
            parts=re.fullmatch(r"([1-9]\d{0,6}) (km|개월)(?: 또는 ([1-9]\d{0,6}) (km|개월) 중 먼저 도래)?",criteria)
            if not parts or (parts[4] and parts[2]==parts[4]):
                malformed=True
                continue
            values=tuple((int(n),u) for n,u in (parts.groups()[:2],parts.groups()[2:]) if n)
            groups.setdefault(m.groups()[:3],set()).add(tuple(sorted(values)))
    conflict=any(len(values)>1 for values in groups.values())
    candidates=[dict(regime=k[0],stage=k[1],action=k[2],criteria=[list(v) for v in sorted(values)])
                for k,values in groups.items()]
    return dict(status="conflict" if conflict else "review_required" if excerpts else "no_evidence",
                incomplete=malformed, candidates=candidates,evidence=excerpts[:24],calculation_allowed=False)
