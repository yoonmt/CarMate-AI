"""Candidate parsing for explicitly labelled layouts; unresolved cells stay unverified."""
import re

WARNING_FIELDS={"색상":"warning_color","점등":"activation_condition","점멸":"blinking_condition",
                "의미":"meaning","조치":"recommended_action","안전 등급":"safety_level"}
def warnings(text, rows):
    for row in rows:
        for line in row["excerpt"].splitlines():
            item=re.match(r"\s*(색상|점등|점멸|의미|조치|안전 등급)\s*[:：]\s*(.+)",line)
            if item:
                row[WARNING_FIELDS[item[1]]]=item[2].strip()
    return rows

def enrich_warnings(text, rows):
    lines=text.splitlines()
    for row in rows:
        index=next((i for i,s in enumerate(lines) if s.strip()==row["warning_name_ko"]),None)
        if index is not None:
            tail=[]
            for line in lines[index+1:index+9]:
                if not re.match(r"\s*(색상|점등|점멸|의미|조치|안전 등급)\s*[:：]",line):
                    break
                tail.append(line)
            row["excerpt"]="\n".join(tail) or row["excerpt"]
    return warnings(text,rows)

def labelled_tables(tables,text,previous,page_number):
    """Carry headers only across an explicit continuation of the same named table."""
    mark=re.search(r"표 식별\s*[:：]\s*([A-Z0-9-]+)(?:\s+(계속))?",text)
    context={}
    processed=[]
    for table in tables:
        if not table or not table[0]:
            continue
        head=table[0]
        header=any(re.search("거리|기간|주기|조건",str(cell)) for cell in head)
        if header and mark:
            context=dict(id=mark[1],header=head,page=page_number)
        elif (mark and mark[2] and previous.get("id")==mark[1] and previous.get("page")==page_number-1
                and len(head)==len(previous["header"])):
            head=previous["header"]
            context=dict(id=mark[1],header=head,page=page_number)
            table=[head,*table]
        elif not header:
            processed.append(table)
            continue
        # Keep each item associated only with the explicit columns on its own row.
        result=[["항목","정비 주기"]]
        for cells in table[1:]:
            if not cells or not cells[0]:
                continue
            details=[]
            for name,value in zip(head[1:],cells[1:]):
                name=str(name or "").strip()
                value=str(value or "").strip()
                if not value or not name:
                    continue
                if re.match(r"거리",name) and re.fullmatch(r"\d[\d,]*",value):
                    value+=" km"
                if re.match(r"기간",name) and value.isdecimal():
                    value+="개월"
                if "작업" in name:
                    value={"I":"점검","R":"교환"}.get(value,value)
                details.append(value)
            result.append([cells[0]," ".join(details)])
        processed.append(result)
    return processed,context

def enrich_rules(rows,text):
    footnotes={m[1]:m[2] for m in re.finditer(r"(?m)^\s*\*([A-Z]\d*)\s*[:：]\s*(.+)$",text)}
    for r in rows:
        s=" ".join(r["raw_cells"])
        r["condition_codes"]=re.findall(r"\b[A-Z]\d+\b",s)
        refs=re.findall(r"\*([A-Z]\d*)\b",s)
        r["footnote_references"]=refs
        r["footnotes"]=[footnotes[k] for k in refs if k in footnotes]
        r["unresolved_footnotes"]=[k for k in refs if k not in footnotes]
        r["powertrain"]=next(iter(re.findall(r"\b(ICE|LPG|HEV|PHEV|BEV)\b",s)),r["powertrain"])
        r["engine_type"]=next(iter(re.findall(r"엔진\s*=\s*([A-Z0-9-]+)",s)),None)
        r["transmission"]=next(iter(re.findall(r"변속기\s*=\s*([A-Z0-9-]+)",s)),None)
        if r["powertrain"] in {"BEV","EV"} and re.search(r"엔진\s*오일",r["item_name"]):
            r["verification_status"]="blocked_powertrain_conflict"
    return rows

