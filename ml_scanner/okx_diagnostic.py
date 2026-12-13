"""OKX Diagnostic V1.1: bounded, sanitized evidence; no retry or root-cause claim."""
import json
import re

VERSION = "1.1"
MAX_ERROR_BYTES = 16384
ID_RE = re.compile(r"(?:[0-9a-fA-F]{16,64}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{16,32}-[A-Za-z]{3})", re.ASCII)
CODE_RE = re.compile(r"[0-9]{1,8}", re.ASCII)
HEADERS = ("x-okx-request-id", "x-request-id", "request-id", "x-correlation-id", "cf-ray")

def safe_value(value, pattern, secrets):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        return None
    # Drop a value if any supplied credential is embedded in it; never echo raw errors.
    if any(isinstance(s, str) and s and s.casefold() in value.casefold() for s in secrets):
        return None
    return value

def header(headers, name):
    if headers is None:
        return None
    # HTTPMessage is case-insensitive; also support ordinary dictionaries in tests.
    v = headers.get(name)
    if v is None:
        v = next((v for k,v in headers.items() if str(k).lower() == name), None)
    return v if isinstance(v, str) else None

def evidence(endpoint, status, headers=None, body=b"", secrets=()):
    """Only fixed schema, bounded numeric codes and strictly shaped correlation IDs."""
    raw = body[:MAX_ERROR_BYTES] if isinstance(body, bytes) else b""
    ctype = (header(headers, "content-type") or "").split(";", 1)[0].strip().lower()
    obj = None
    try:
        if len(body) <= MAX_ERROR_BYTES and raw:
            obj = json.loads(raw)
    except (ValueError, UnicodeError, TypeError, RecursionError):
        pass
    if isinstance(obj, (dict, list)):
        kind = "JSON"
    elif ctype in ("text/html", "application/xhtml+xml") or raw.lstrip().lower().startswith((b"<!doctype html", b"<html")):
        kind = "HTML"
    elif ctype == "application/json" or ctype.endswith("+json"):
        kind = "JSON_UNPARSED"
    elif not raw:
        kind = "EMPTY_OR_UNAVAILABLE"
    else:
        kind = "OTHER"
    code = None
    if isinstance(obj, dict):
        v = obj.get("code")
        if type(v) is int and 0 <= v <= 99999999:
            v = str(v)
        code = safe_value(v, CODE_RE, secrets)
    request_id = source = None
    for name in HEADERS:
        request_id = safe_value(header(headers, name), ID_RE, secrets)
        if request_id:
            source = name
            break
    if not request_id and isinstance(obj, dict):
        for name in ("requestId", "request_id", "traceId"):
            request_id = safe_value(obj.get(name), ID_RE, secrets)
            if request_id:
                source = "body." + name
                break
    if status == 403:
        classification = {"JSON":"FORBIDDEN_JSON_RESPONSE", "HTML":"FORBIDDEN_HTML_RESPONSE"}.get(kind, "FORBIDDEN_UNKNOWN_RESPONSE")
    elif status == 401:
        classification = "AUTH_REJECTED"
    elif status == 402:
        classification = "PAYMENT_REQUIRED"
    elif status == 429:
        classification = "RATE_LIMIT"
    elif status is None:
        classification = "NETWORK_OR_RESPONSE_ERROR"
    elif 200 <= status < 300:
        classification = "API_OR_SCHEMA_REJECTED"
    else:
        classification = "HTTP_ERROR"
    retry = safe_value(header(headers, "retry-after"), CODE_RE, secrets)
    # Endpoint is a fixed allowlisted path supplied by the client, never a URL/query.
    return dict(version=VERSION, endpoint=endpoint, http_status=status, response_kind=kind,
                api_code=code, request_id=request_id, request_id_source=source,
                retry_after_seconds=int(retry) if retry is not None else None,
                classification=classification, root_cause="UNCONFIRMED",
                provider_action="STOP_NO_RETRY")

def from_http_error(endpoint, exc, secrets=()):
    body = b""
    try:
        body = exc.read(MAX_ERROR_BYTES + 1)
    except (OSError, ValueError, TypeError):
        pass
    finally:
        try:
            exc.close()
        except (OSError, ValueError):
            pass
    return evidence(endpoint, exc.code, exc.headers, body, secrets)
