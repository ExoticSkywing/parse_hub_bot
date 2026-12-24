"""Multi-format Cookie input normalization for the /admin panel.

Supports:
1. Netscape cookies.txt (pasted text or uploaded .txt, tab or whitespace delimited, with or without header comments)
2. JSON cookie exports (list of {name, value} objects, {"cookies": [...]}, or flat {name: value} object)
3. Base64-encoded JSON/Netscape cookies (standalone or embedded in delimited account bundles like `...:W3si...==`)
4. Standard single-line HTTP Cookie header strings (one account per line, optional leading "Cookie:")
"""

import base64
import binascii
import json
import re
from typing import Any

_NETSCAPE_HEADER_RE = re.compile(r"^#\s*(?:netscape\s+)?http\s+cookie\s+file\b", re.IGNORECASE)
_NETSCAPE_EXPIRY_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_NETSCAPE_WS_RE = re.compile(
    r"^(?:#HttpOnly_)?\S+\s+(?:TRUE|FALSE)\s+/\S*\s+(?:TRUE|FALSE)\s+-?\d+(?:\.\d+)?\s+(\S+)(?:\s+(.*))?$",
    re.IGNORECASE,
)
_COOKIE_HEADER_PREFIX_RE = re.compile(r"^cookie\s*:\s*", re.IGNORECASE)
_BASE64_TOKEN_RE = re.compile(r"^[A-Za-z0-9+/=_-]{3,}$")
_BUNDLE_SEP_RE = re.compile(r"(?:----|[\|\t])")


def _parse_netscape_line(line: str) -> tuple[str, str] | None:
    """Parse one Netscape cookie line (tab-delimited first, whitespace fallback)."""
    raw_line = line.rstrip("\r\n")
    if not raw_line.strip():
        return None
    if raw_line.startswith("#") and not raw_line.startswith("#HttpOnly_"):
        return None

    if "\t" in raw_line:
        fields = raw_line.split("\t", 6)
        if len(fields) < 6:
            return None
        domain, flag, path, secure, expiry, name = (f.strip() for f in fields[:6])
        value = fields[6].strip() if len(fields) == 7 else ""
        if (
            not domain
            or flag.upper() not in ("TRUE", "FALSE")
            or not path.startswith("/")
            or secure.upper() not in ("TRUE", "FALSE")
            or not _NETSCAPE_EXPIRY_RE.fullmatch(expiry)
            or not name
        ):
            return None
        return name, value

    match = _NETSCAPE_WS_RE.match(raw_line.strip())
    if not match:
        return None
    name = match.group(1).strip()
    value = (match.group(2) or "").strip()
    return (name, value) if name else None


def _is_netscape_comment(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("#") and not stripped.startswith("#HttpOnly_")


def _format_cookie_pairs(pairs: dict[str, str]) -> str:
    return "; ".join(f"{name}={value}" for name, value in pairs.items())


def _try_parse_netscape(raw: str) -> str | None:
    """Detect and convert Netscape cookies.txt text into a single Cookie header string.

    Returns None if the input is not Netscape format.
    Raises ValueError if it has a Netscape header but contains no valid cookies.
    """
    lines = raw.splitlines()
    has_header = any(_NETSCAPE_HEADER_RE.match(line.strip()) for line in lines)

    cookies: dict[str, str] = {}
    non_comment_count = 0
    matched_count = 0

    for line in lines:
        if not line.strip() or _is_netscape_comment(line):
            continue
        non_comment_count += 1
        parsed = _parse_netscape_line(line)
        if parsed is not None:
            matched_count += 1
            name, value = parsed
            cookies[name] = value

    if has_header:
        if not cookies:
            raise ValueError("Netscape Cookie 中未找到有效条目")
        return _format_cookie_pairs(cookies)

    if non_comment_count > 0 and matched_count == non_comment_count:
        return _format_cookie_pairs(cookies)

    return None


def _extract_json_cookie_list(items: list[Any]) -> dict[str, str] | None:
    cookies: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            return None
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        value = item.get("value")
        cookies[name.strip()] = "" if value is None else str(value).strip()
    return cookies


def _try_parse_json(raw: str) -> str | None:
    """Detect and convert JSON cookie exports into a single Cookie header string.

    Returns None if the input is not valid JSON cookie format.
    Raises ValueError if it is a JSON cookie container with zero valid cookies.
    """
    stripped = raw.strip()
    if not (
        (stripped.startswith("[") and stripped.endswith("]"))
        or (stripped.startswith("{") and stripped.endswith("}"))
    ):
        return None

    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        return None

    if isinstance(data, list):
        cookies = _extract_json_cookie_list(data)
        if cookies is None:
            return None
        if not cookies:
            raise ValueError("JSON Cookie 中未找到有效条目")
        return _format_cookie_pairs(cookies)

    if isinstance(data, dict):
        if isinstance(data.get("cookies"), list):
            cookies = _extract_json_cookie_list(data["cookies"])
            if cookies is not None:
                if not cookies:
                    raise ValueError("JSON Cookie 中未找到有效条目")
                return _format_cookie_pairs(cookies)

        if data and all(
            isinstance(k, str) and (v is None or isinstance(v, (str, int, float, bool)))
            for k, v in data.items()
        ):
            cookies = {k.strip(): ("" if v is None else str(v).strip()) for k, v in data.items() if k.strip()}
            if not cookies:
                raise ValueError("JSON Cookie 中未找到有效条目")
            return _format_cookie_pairs(cookies)

    return None


def _try_decode_base64_cookie(token: str) -> str | None:
    """Decode a Base64 (standard or URL-safe) JSON/Netscape cookie payload."""
    candidate = token.strip()
    if not _BASE64_TOKEN_RE.fullmatch(candidate):
        return None

    normalized = candidate.replace("-", "+").replace("_", "/")
    padded = normalized + "=" * (-len(normalized) % 4)
    try:
        decoded_bytes = base64.b64decode(padded, validate=True)
        decoded = decoded_bytes.decode("utf-8").lstrip("\ufeff")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None

    json_cookie = _try_parse_json(decoded)
    if json_cookie is not None:
        return json_cookie
    return _try_parse_netscape(decoded)


def _try_parse_line_cookie(line: str) -> str | None:
    """Parse one line as JSON, standalone Base64 cookie, or delimited account bundle."""
    json_cookie = _try_parse_json(line)
    if json_cookie is not None:
        return json_cookie

    b64_cookie = _try_decode_base64_cookie(line)
    if b64_cookie is not None:
        return b64_cookie

    empty_err: ValueError | None = None

    # Check account bundles separated by ----, |, or tab (may carry Base64 or raw JSON segments).
    if _BUNDLE_SEP_RE.search(line):
        for seg in reversed(_BUNDLE_SEP_RE.split(line)):
            seg = seg.strip()
            if not seg:
                continue
            try:
                parsed = _try_decode_base64_cookie(seg) or _try_parse_json(seg)
            except ValueError as e:
                empty_err = e
                continue
            if parsed is not None:
                return parsed

    # Check colon-delimited account bundles (e.g. token:uuid:auth_token:W3si...==).
    if ":" in line:
        for seg in reversed(line.split(":")):
            seg = seg.strip()
            if not seg:
                continue
            try:
                parsed = _try_decode_base64_cookie(seg)
            except ValueError as e:
                empty_err = e
                continue
            if parsed is not None:
                return parsed

    if empty_err is not None:
        raise empty_err
    return None


def normalize_cookie_input(raw: str) -> list[str]:
    """Normalize pasted or uploaded cookie input into a deduplicated list of Cookie header strings."""
    cleaned = raw.lstrip("\ufeff")
    if not cleaned.strip():
        raise ValueError("没有收到 Cookie")

    netscape_cookie = _try_parse_netscape(cleaned)
    if netscape_cookie is not None:
        return [netscape_cookie]

    json_cookie = _try_parse_json(cleaned)
    if json_cookie is not None:
        return [json_cookie]

    cookies: list[str] = []
    for line in cleaned.splitlines():
        item = _COOKIE_HEADER_PREFIX_RE.sub("", line.strip()).strip()
        if not item:
            continue
        parsed = _try_parse_line_cookie(item)
        cookies.append(parsed if parsed is not None else item)
    deduped = list(dict.fromkeys(cookies))
    if not deduped:
        raise ValueError("没有收到 Cookie")
    return deduped
