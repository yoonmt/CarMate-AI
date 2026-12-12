"""One execution path shared by both modes."""
from pipeline import process, VERSION, digest
from policy import allowed

FEATURES={
 "rag":("indexing","chunk_storage","rag_verified"),
 "warning":("factual_structuring","warning_manual_verified"),
 "maintenance":("factual_structuring","maintenance_verified"),
}

def extract(path, document, output, records, context, **kwargs):
    if not allowed(document,"text_extraction",records,context):
        raise PermissionError("Extraction not cleared")
    operations=["text_extraction"]
    if allowed(document,"chunk_storage",records,context):
        operations.append("indexing")  # Internal Phase 6-D flag means emit chunks; no index is built.
    if allowed(document,"factual_structuring",records,context):
        operations.append("factual_structuring")
    scope="private_research" if context.mode=="local_research" else "public_service"
    grant=dict(manual_id=document["manual_id"],manual_sha256=document["sha256"],approved=True,
        scope=scope,operations=operations,evidence="Action-specific decisions evaluated before loading",
        reviewed_on=context.on.isoformat())
    return process(path,document,output,grant,scope=scope,policy_enforced=True,**kwargs)

class Runtime:
    def __init__(self,catalog,documents,records,context):
        self.catalog=catalog
        self.documents=documents
        self.records=records
        self.context=context

    def manual_ids(self, profile, feature):
        result=[]
        scope="private_research" if self.context.mode=="local_research" else "public_service"
        # Decide before catalog.select, which may read and hash document content.
        actions=FEATURES[feature][:-1]
        if feature=="rag" and scope=="public_service":
            actions+=("public_rag",)
        candidate_ids={l["manual_id"] for l in self.catalog.links if l["vehicle_profile_id"]==profile
                       and l["applicability_verified"] and l.get("sha256")==self.catalog.evidence.get(l["manual_id"],{}).get("sha256")}
        for mid in candidate_ids:
            d=self.documents.get(mid)
            if not d or d.get("origin")=="synthetic":
                continue
            if not all(allowed(d,a,self.records,self.context) for a in (*actions,"text_extraction")):
                continue
            if (not self.catalog._supports(mid,feature)
                or d["sha256"] != self.catalog.evidence[mid]["sha256"]):
                continue
            try:
                if digest(self.catalog.local_path(mid))!=d["sha256"]:
                    continue
            except (OSError,LookupError):
                continue
            states={v["state"] for v in self.catalog.validations if
                    (v["vehicle_profile_id"],v["manual_id"],v["scope"],v["sha256"],v.get("processing_version"))
                    == (profile,mid,scope,d["sha256"],VERSION)}
            if {FEATURES[feature][-1],"text_quality_verified","rights_verified"}<=states:
                result.append(mid)
        return sorted(result)

    def status(self,profile):
        return {f+"_usable":bool(self.manual_ids(profile,f)) for f in FEATURES}

    def run(self,profile,feature,handler):
        ids=self.manual_ids(profile,feature)
        if not ids:
            raise PermissionError("Feature held")
        # Existing engine adapters receive only the authorized manual IDs.
        return handler(profile,tuple(ids))

    def official_links(self,profile):
        from sources import is_official
        candidates={l["manual_id"] for l in self.catalog.links if l["vehicle_profile_id"]==profile}
        return sorted({d["official_url"] for mid,d in self.documents.items()
                       if mid in candidates and is_official(d.get("official_url"),d.get("official_hosts",[]))})




def run_demo(document, payload, records, context, renderer):
    """Render an expressly publishable fixture apart from the real vehicle route."""
    if (context.mode!="public_demo" or document.get("origin")!="synthetic"
        or payload.get("synthetic") is not True or payload.get("manual_sha256")!=document["sha256"]
        or not allowed(document,"derived_publication",records,context)):
        raise PermissionError("Synthetic demo publication is held")
    return renderer(dict(payload,display_label="가상 데이터 · 실제 차량 판단에 사용 금지"))
