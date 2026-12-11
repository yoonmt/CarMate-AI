"""Exact, non-inheriting document rights decisions. No legal determinations."""
from datetime import date
from dataclasses import dataclass

ACTIONS = frozenset("""original_storage text_extraction chunk_storage indexing factual_structuring
 warning_image_use campus_demo user_upload public_rag original_redistribution
 derived_publication external_api_transfer""".split())
MODES = {"local_research","public_demo"}
BASES = {"rights_holder","reviewed_exception","self_authored"}
DENIALS = {"explicit_restriction","revoked","expired","unconfirmed"}

@dataclass(frozen=True)
class Request:
    mode: str
    purpose: str
    audience: str
    on: date

def decide(document, action, records, context):
    if action not in ACTIONS or context.mode not in MODES:
        raise ValueError("Unknown action or mode")
    if action == "external_api_transfer":
        return "mode_blocked"
    kind=document.get("origin")
    if context.mode=="public_demo" and kind not in {"synthetic","licensed_public","official"}:
        return "mode_blocked"
    matches=[r for r in records if (r.get("manual_id"),r.get("sha256"),r.get("action")) ==
             (document["manual_id"],document["sha256"],action)]
    applicable=[r for r in matches if (r.get("mode"),r.get("purpose"),r.get("audience")) ==
                (context.mode,context.purpose,context.audience)]
    for status in ("revoked","explicit_restriction","expired"):
        if any(r.get("status")==status for r in applicable):
            return status
    rejected=set()
    for r in applicable:
        status=r.get("status","unconfirmed")
        if status not in {"allowed","limited"} or r.get("basis") not in BASES:
            continue
        if r["basis"]=="self_authored" and kind!="synthetic":
            continue
        if not isinstance(r.get("evidence"),str) or not r["evidence"].strip():
            continue
        try:
            start,end=date.fromisoformat(r["valid_from"]),date.fromisoformat(r["valid_until"])
        except (KeyError,TypeError,ValueError):
            continue
        if start>end or context.on<start:
            rejected.add("outside_scope")
        elif context.on>end:
            rejected.add("expired")
        elif r.get("limitations") != []:
            # Free-text limitations are sent to review rather than interpreted.
            rejected.add("limited_review_required")
        else:
            return "allowed_"+r["basis"]
    if rejected:
        return next(s for s in ("limited_review_required","expired","outside_scope") if s in rejected)
    return "outside_scope" if matches and not applicable else "unconfirmed"

def allowed(document, action, records, context):
    return decide(document,action,records,context).startswith("allowed_")

