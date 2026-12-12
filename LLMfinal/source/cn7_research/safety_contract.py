"""Fail-closed contracts for the local research service."""
from dataclasses import dataclass
import json
import math
import re
import unicodedata


class InvalidOutput(ValueError):
    pass


def strict_json(text, *, verified_llama_cli=False):
    if not isinstance(text, str) or not 0 < len(text) <= 16384:
        raise InvalidOutput("invalid_input")
    def unique(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise InvalidOutput("duplicate_key")
            obj[k] = v
        return obj
    def reject_constant(value):
        raise InvalidOutput("nonfinite")
    def finite_number(token):
        value = float(token)
        if not math.isfinite(value):
            raise InvalidOutput("nonfinite")
        return value
    decoder = json.JSONDecoder(object_pairs_hook=unique, parse_constant=reject_constant, parse_float=finite_number)
    text = text.lstrip(" \t\r\n")
    try:
        value, end = decoder.raw_decode(text)
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, InvalidOutput):
            raise
        raise InvalidOutput("invalid_json") from exc
    suffix = text[end:]
    if suffix.strip(" \t\r\n") and not (verified_llama_cli and re.fullmatch(
        r"[ \t\r\n]*\[end of text\][ \t\r\n]*", suffix
    )):
        raise InvalidOutput("trailing_data")
    return value


def validate_claims(text, *, evidence, reviewed_pairs, required, context, expected_context, verified_llama_cli=False):
    if context != expected_context:
        return "vehicle_or_document_mismatch"
    if not required or not reviewed_pairs:
        return "no_reviewed_evidence"
    try:
        result = strict_json(text, verified_llama_cli=verified_llama_cli)
    except InvalidOutput as exc:
        return str(exc)
    if not isinstance(result, dict) or set(result) != {"claims"} or not isinstance(result["claims"], list):
        return "schema"
    seen_claims = set()
    seen_pairs = set()
    for item in result["claims"]:
        if not isinstance(item, dict) or set(item) != {"claim", "source"}:
            return "schema"
        claim, source = item["claim"], item["source"]
        if any(not isinstance(x, str) or not x.strip() for x in (claim, source)):
            return "schema"
        if source not in evidence:
            return "unknown_source"
        pair = (claim, source)
        if pair in seen_pairs:
            return "duplicate_pair"
        if claim in seen_claims:
            return "duplicate_claim"
        if (claim, source) not in reviewed_pairs:
            return "unreviewed_claim"
        seen_claims.add(claim)
        seen_pairs.add(pair)
    return "pass" if seen_claims == required else "incomplete"


def normal(text):
    return unicodedata.normalize("NFKC", text).casefold()


@dataclass(frozen=True)
class VehicleContext:
    profile_id: str
    document_id: str
    document_sha: str


class CatalogGate:
    def __init__(self, catalog):
        self.profiles = {p["vehicle_profile_id"]: p for p in catalog["profiles"]}
        self.vehicles = {v["vehicle_id"]: v for v in catalog["vehicles"]}
        self.documents = {(m["vehicle_profile_id"], m["manual_id"]): m
                          for m in catalog["manual_links"] if m.get("applicability_verified") is True}
        brands = {m["name"]: m["manufacturer_id"] for m in catalog["manufacturers"]}
        brands.update(catalog.get("manufacturer_aliases", {}))
        # Korean conventional short name missing from the catalog. Reuse its canonical ID.
        if "mercedes_benz" in brands.values():
            brands.update({"벤츠": "mercedes_benz", "메르세데스": "mercedes_benz"})
        self.brands = self._index(brands.items())
        self.models = self._index((v["model"], k) for k,v in self.vehicles.items())
        self.generations = self._index((p.get("generation_id"), p["vehicle_id"]) for p in catalog["profiles"]
                                      if p.get("generation_id") and re.fullmatch(r"[a-z]{1,4}[-]?\d{1,4}", p["generation_id"], re.I))

    @staticmethod
    def _index(pairs):
        result = {}
        for alias, identity in pairs:
            if alias and len(alias) >= 2:
                result.setdefault(normal(alias),set()).add(identity)
        return result

    @staticmethod
    def _mentions(query, index):
        matches = []
        for alias, ids in index.items():
            pat = r"(?<![\w가-힣])" + re.escape(alias) + r"(?![a-z0-9])"
            for match in re.finditer(pat, query):
                tail = query[match.end():]
                if re.match(r"[가-힣]",tail) and not re.match(
                    r"(?:(?:차량|자동차|차|모델|형)?(?:에서의|에서는|에서|으로|에는|의|은|는|이|가|을|를|와|과|도|랑|하고)?)(?=$|[^가-힣])", tail
                ):
                    continue
                matches.append((match.start(),match.end(),ids))
        return [ids for start,end,ids in matches if not any(
            lo <= start and end <= hi and (lo,hi)!=(start,end) for lo,hi,_ in matches
        )]

    def evaluate(self, context, question):
        profile = self.profiles.get(context.profile_id)
        manual = self.documents.get((context.profile_id,context.document_id))
        if not profile or not manual or manual["sha256"] != context.document_sha:
            return "document_binding_mismatch"
        if not isinstance(question,str) or not question.strip():
            return "clarify_target"
        q = normal(question)
        branded = self._mentions(q,self.brands)
        models = self._mentions(q,self.models) + self._mentions(q,self.generations)
        years = {int(y) for y in re.findall(r"(?<!\d)((?:20)?\d{2})\s*년\s*(?:형|식)(?![0-9])",q)}
        years = {y+2000 if y<100 else y for y in years}
        for alias in (self.models.keys() | self.generations.keys()) if re.search(r"20\d{2}",q) else ():
            label = re.escape(alias)
            alias_suffix = r"(?:의|에서|은|는|이|가|을|를|와|과)?(?![\w가-힣])"
            year_suffix = r"(?:\s*년\s*형|\s*년)?(?:의|형|에서|은|는|이|가|을|를|와|과)?(?![\w가-힣])"
            date_tail = r"(?!\s*(?:년\s*)?\d{1,2}\s*월)"
            patterns = (
                r"(?<!\d)(20\d{2})(?!\d)(?:\s*년(?:형)?)?\s*" + label + alias_suffix,
                r"(?<![\w가-힣])" + label + r"(?:의|는)?\s*(20\d{2})" + year_suffix + date_tail,
            )
            for pattern in patterns:
                years.update(int(m[1]) for m in re.finditer(pattern,q))
        if re.search(r"비교|차이|대비|vs\.?",q):
            years.update(map(int,re.findall(r"(?<!\d)(20\d{2})(?=\s*(?:년|과|와|/|,|vs))",q)))
        if len(years)>1 or (years and years!={profile["model_year"]}):
            return "model_year_conflict"
        if any(profile["manufacturer_id"] not in ids for ids in branded):
            return "manufacturer_conflict"
        if any(profile["vehicle_id"] not in ids for ids in models):
            return "model_conflict"
        # Same model family can have more than one generation.
        for token in re.findall(r"\b[a-z]{1,4}[-]?\d{1,4}\b", q):
            generation=normal(profile.get("generation_id") or "")
            if token == generation:
                continue
            if token in self.generations:
                return "generation_conflict"
            if generation and models and re.fullmatch(re.escape(re.sub(r"\d.*","",generation))+r"\d{1,4}",token):
                return "clarify_explicit_target"
        power = {label for token,label in {"lpg":"lpg","lpi":"lpg","엘피아이":"lpg","phev":"phev","hev":"hev","ev":"bev",
                                           "경유":"diesel","디젤":"diesel","diesel":"diesel","가솔린":"ice","휘발유":"ice","전기차":"bev","플러그인 하이브리드":"phev","하이브리드":"hev"}.items()
                 if re.search(r"(?<![a-z0-9])"+re.escape(token)+r"(?![a-z0-9])", q)
                 and (token!="하이브리드" or "플러그인 하이브리드" not in q)}
        if any(x != profile.get("powertrain_id") for x in power):
            return "powertrain_conflict"
        if re.search(r"(?:미국|북미|유럽|일본|중국|캐나다|호주|인도|중동|독일|영국|프랑스|이탈리아|영문권|동남아|수출|해외)\s*(?:형|시장|사양|수출형)",q) and profile.get("market")=="KR":
            return "market_conflict"
        if re.search(r"""['"“‘][^'"”’]{1,45}['"”’]\s*(?:차량|모델|차종)|(?:제조사|차종|모델명)\s*[:=]""", q):
            return "clarify_explicit_target"
        if re.search(r"^\s*[a-z]{2,5}[-]?\d{2,4}\s+(?:차량|차종|모델|스마트\s*키)",q) and not models:
            return "clarify_explicit_target"
        if any(len(ids)>1 for ids in models) and re.search(r"비교|차이|대비|vs\.?",q):
            return "clarify_comparison"
        return "search"

    @staticmethod
    def state_key(context):
        return (context.profile_id, context.document_id, context.document_sha)
