"""Maintainer-configured exact official hosts; retrieval alone proves no applicability."""
import json
from pathlib import Path
from urllib.parse import urlsplit

def is_official(url, hosts):
    if not isinstance(url,str):
        return False
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and parts.netloc.lower() in hosts
                and not parts.fragment and not any(c.isspace() for c in url))
    except ValueError:
        return False

def manufacturer_hosts(root):
    return json.loads((Path(root)/"manufacturer_hosts.json").read_text("utf-8-sig"))


def canonical_manufacturer(value, root):
    import unicodedata
    def normalize(text):
        return " ".join(unicodedata.normalize("NFKC",text).casefold().split())
    candidate = normalize(value)
    path = Path(root)/"manufacturer_aliases.json"
    aliases = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
    return {normalize(k):v for k,v in aliases.items()}.get(candidate,candidate)
