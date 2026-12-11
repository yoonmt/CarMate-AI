"""Transport and authentication policy for the two Streamlit entry points."""
import hashlib
import hmac
import ipaddress
import re

def research_allowed(address, headers):
    # Reverse-proxy indicators are defense in depth. Never proxy this entry point.
    return address in {"127.0.0.1","::1"} and not any(
        str(k).casefold() in {"forwarded","x-forwarded-for","x-forwarded-host","cf-connecting-ip"} for k in headers)

def private_ipv4(address):
    try:
        addr=ipaddress.IPv4Address(address)
    except (ValueError,TypeError):
        return False
    return any(addr in ipaddress.IPv4Network(block) for block in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))

def restricted_transport(address, cert, key):
    return address=="127.0.0.1" or (private_ipv4(address) and bool(cert and key))

def valid_secret(digest):
    return isinstance(digest,str) and bool(re.fullmatch("[0-9a-f]{64}",digest))

def authenticate(digest, token):
    if not valid_secret(digest) or not isinstance(token,str) or len(token)!=43:
        return False
    return hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(),digest)
