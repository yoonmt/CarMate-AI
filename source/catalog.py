"""Shared catalog with exact fitment and purpose-specific document selection."""
from functools import lru_cache
from hashlib import file_digest
import json
from pathlib import Path
import unicodedata

DIMENSIONS = ("manufacturer_id","vehicle_id","generation_id","model_year",
              "powertrain_id","engine_id","transmission_id","market")
FEATURES = {"rag_verified":"rag","warning_manual_verified":"warning","vlm_verified":"warning",
            "maintenance_verified":"maintenance","text_quality_verified":None,"rights_verified":None}


class Catalog:
    def __init__(self, root):
        root = Path(root)
        data = json.loads((root/"vehicle_catalog.json").read_text("utf8"))
        self.families = {row["vehicle_id"]: row for row in data["vehicles"]}
        self.profiles = {row["vehicle_profile_id"]: row for row in data["profiles"]}
        self.links = data["manual_links"]
        self.evidence = {row["manual_id"]: row for row in data["manual_summaries"]}
        self.validations = data.get("validations",[])
        self.manufacturer_aliases = data.get("manufacturer_aliases",{})
        self.kinds = json.loads((root/"document_kinds.json").read_text("utf-8-sig"))
        self._locations_path = root/"private_locations.json"
        self._manual_path = lru_cache(maxsize=16)(self._read_path)

    def resolve_vehicle(self, manufacturer_id, name):
        def normalize(s):
            return " ".join(unicodedata.normalize("NFKC",s).casefold().split())
        aliases = {normalize(k):v for k,v in self.manufacturer_aliases.items()}
        target = aliases.get(normalize(manufacturer_id),manufacturer_id)
        return [v["vehicle_id"] for v in self.families.values() if normalize(v["manufacturer_id"]) == normalize(target)
                and normalize(name) in {normalize(s) for s in [v["model"],*v.get("aliases",[])]}]

    def options(self, **filters):
        if set(filters)-set(DIMENSIONS):
            raise ValueError("Unknown vehicle selection field")
        return [row.copy() for row in self.profiles.values()
                if all(row[field] == value for field,value in filters.items())]

    def identify(self, **selection):
        if set(selection) != set(DIMENSIONS) or any(selection[f] in (None,"") for f in DIMENSIONS):
            return {"status":"incomplete","profile_ids":[]}
        if type(selection["model_year"]) is not int:
            return {"status":"invalid","profile_ids":[]}
        matches = [p["vehicle_profile_id"] for p in self.options(**selection)]
        return {"status":"matched" if len(matches)==1 else "ambiguous" if matches else "not_found",
                "profile_ids":matches}

    def _supports(self, manual, purpose):
        return purpose in self.kinds.get(self.evidence[manual]["document_kind"], [])

    def _links(self, profile_id):
        return [l for l in self.links if l["vehicle_profile_id"] == profile_id]

    def _applicable(self, link, health):
        manual = self.evidence[link["manual_id"]]
        return (link["applicability_verified"] and manual["manual_acquired"]
                and link.get("sha256") == manual["sha256"]
                and health in {"verified","private_location_unavailable"})

    def select(self, profile_id, purpose="owner"):
        if not isinstance(profile_id,str) or profile_id not in self.profiles:
            return {"status":"invalid_profile","manual_ids":[],"reasons":["vehicle_profile_not_found"]}
        if not isinstance(purpose,str) or purpose not in {"owner","rag","warning","maintenance"}:
            return {"status":"invalid_purpose","manual_ids":[],"reasons":["unknown_document_purpose"]}
        links = [l for l in self._links(profile_id) if self._supports(l["manual_id"],purpose)]
        health = {l["manual_id"]:self.manual_health(l["manual_id"]) for l in links}
        matches = [l["manual_id"] for l in links if self._applicable(l,health[l["manual_id"]])]
        failure = next((v for v in health.values() if v in {"file_missing","file_corrupt","hash_mismatch"}),None)
        reasons = [] if matches else [self.profiles[profile_id].get("hold_reason") or failure or
                     ("official_applicability_unverified" if links else "manual_not_acquired")]
        return {"status":"matched" if matches else "held","manual_ids":matches,
                "candidate_manual_ids":[l["manual_id"] for l in links],"reasons":reasons,
                "file_health":health}

    def support(self, profile_id, *, scope="public_service"):
        if scope not in {"private_research","public_service"}:
            raise ValueError("Unknown validation scope")
        registered = isinstance(profile_id,str) and profile_id in self.profiles
        links = self._links(profile_id) if registered else []
        health = {l["manual_id"]:self.manual_health(l["manual_id"]) for l in links}
        acquired = {m for m,state in health.items() if state in {"verified","private_location_unavailable"}}
        applicable = {l["manual_id"] for l in links if self._applicable(l,health[l["manual_id"]])}
        state = {"catalog_registered":registered,"manual_acquired":bool(acquired),
                 "applicability_verified":bool(applicable)}
        for flag,purpose in (("owner_manual_acquired","owner"),("warning_chapter_acquired","warning_chapter"),
                             ("maintenance_chapter_acquired","maintenance_chapter")):
            state[flag] = any(self._supports(m,purpose) for m in acquired)
        verified = {(v["manual_id"],v["state"]):v for v in self.validations
                    if v["vehicle_profile_id"] == profile_id and v["scope"] == scope
                    and v["manual_id"] in applicable and health[v["manual_id"]] == "verified"
                    and v["sha256"] == self.evidence[v["manual_id"]]["sha256"]}
        for flag,purpose in FEATURES.items():
            state[flag] = any(s == flag and (purpose is None or self._supports(m,purpose)) for m,s in verified)
        state["rag_usable"] = any(self._supports(m,"rag") and all((m,flag) in verified for flag in
                                  ("rag_verified","text_quality_verified","rights_verified")) for m in applicable)
        reasons = []
        if not registered:
            reasons.append("vehicle_profile_not_found")
        elif not applicable:
            reasons.append(self.profiles[profile_id].get("hold_reason") or
                           ("official_applicability_unverified" if acquired else "manual_not_acquired"))
        for flag,pending in (("rights_verified",scope+"_rights_unverified"),
                             ("text_quality_verified","text_quality_review_pending")):
            if not state[flag]:
                reasons.append(pending)
        reasons.extend(dict.fromkeys(s for s in health.values()
                                   if s in {"file_missing","file_corrupt","hash_mismatch"}))
        return {"flags":state,"reasons":reasons,"scope":scope,"file_health":health,
                "active_validations":list(verified.values())}

    def _location_stamp(self):
        s = self._locations_path.stat()
        return (s.st_mtime_ns,s.st_ctime_ns,s.st_size,s.st_ino)

    def _read_path(self, manual_id, stamp):
        item = self.evidence[manual_id]
        locations = json.loads(self._locations_path.read_text("utf-8-sig"))
        return Path(locations[item["sha256"]]["path"])

    def invalidate_locations(self):
        self._manual_path.cache_clear()

    def manual_health(self, manual_id):
        item = self.evidence.get(manual_id)
        if not item or not item["manual_acquired"]:
            return "not_acquired"
        try:
            stamp = self._location_stamp()
        except FileNotFoundError:
            return "private_location_unavailable"
        try:
            path = self._manual_path(manual_id,stamp)
            with path.open("rb") as stream:
                if stream.read(5) != b"%PDF-":
                    return "file_corrupt"
                stream.seek(0)
                actual = file_digest(stream,"sha256").hexdigest()
            return "verified" if actual == item["sha256"] else "hash_mismatch"
        except (FileNotFoundError,KeyError):
            return "file_missing"
        except (ValueError,OSError,TypeError):
            return "file_corrupt"

    def local_path(self, manual_id):
        health = self.manual_health(manual_id)
        if health != "verified":
            raise LookupError(f"{manual_id}: {health}")
        return self._manual_path(manual_id,self._location_stamp())


