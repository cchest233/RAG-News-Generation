"""Minimal Congress.gov API client (synchronous) used by workers.

Notes:
- This intentionally keeps function signatures synchronous to avoid ripple
  changes in workers/pipeline.
- Fields are extracted defensively since the API payload can vary.
- Only the minimum data needed by the current pipeline is returned.
"""

import os
import re
from typing import Dict, List

import httpx
from .logging import get_logger

API_BASE = "https://api.congress.gov/v3"
WEB_BASE = "https://www.congress.gov"
API_KEY = os.getenv("CONGRESS_API_KEY", "")
CONGRESS = os.getenv("CONGRESS_SESSION", "119")
log = get_logger("congress")


def _get(url: str, params: Dict = None) -> Dict:
    params = dict(params or {})
    # dynamically read API key each call to avoid import-order issues
    key = os.getenv("CONGRESS_API_KEY", "")
    if key:
        params.setdefault("api_key", key)
    # always request JSON
    params.setdefault("format", "json")
    try:
        with httpx.Client(timeout=10) as client:
            # mask api_key in logs
            _log_params = dict(params)
            if _log_params.get("api_key"):
                _log_params["api_key"] = "***"
            log.info("GET %s | params=%s", url, _log_params)
            r = client.get(url, params=params)
            r.raise_for_status()
            data = r.json() or {}
            log.info("OK %s | keys=%s", url, list(data.keys()))
            return data
    except Exception as e:
        log.error("API error %s | %s", url, e)
        return {}


def _parse_bill_id(bill_id: str):
    """Parse human bill id like 'H.R.1', 'S.24', 'H.J.Res.12', 'S.Con.Res.3', 'H.Res.353'.

    Returns: (bill_type, number, site_segment) where bill_type is for API path,
    and site_segment is for congress.gov web URL.
    """
    bill_id = bill_id.strip()
    # Accept all 8 types: hr, s, hjres, sjres, hconres, sconres, hres, sres
    pat = (
        r"^(H\.R\.|S\.|H\.J\.Res\.|S\.J\.Res\.|H\.Con\.Res\.|S\.Con\.Res\.|H\.Res\.|S\.Res\.)\s*(\d+)$"
    )
    m = re.match(pat, bill_id, re.I)
    if not m:
        return None, None, None
    prefix, number = m.group(1).lower(), m.group(2)
    if prefix == "h.r.":
        bill_type = "hr"
        seg = "house-bill"
    elif prefix == "s.":
        bill_type = "s"
        seg = "senate-bill"
    elif prefix == "h.res.":
        bill_type = "hres"
        seg = "house-resolution"
    elif prefix == "s.res.":
        bill_type = "sres"
        seg = "senate-resolution"
    elif prefix == "h.j.res.":
        bill_type = "hjres"
        seg = "house-joint-resolution"
    elif prefix == "s.j.res.":
        bill_type = "sjres"
        seg = "senate-joint-resolution"
    elif prefix == "h.con.res.":
        bill_type = "hconres"
        seg = "house-concurrent-resolution"
    elif prefix == "s.con.res.":
        bill_type = "sconres"
        seg = "senate-concurrent-resolution"
    else:
        return None, None, None
    return bill_type, number, seg


def _bill_web_url(bill_type: str, number: str, congress: str) -> str:
    # Congress.gov canonical form uses e.g. /bill/118th-congress/house-bill/1
    segment = {
        "hr": "house-bill",
        "s": "senate-bill",
        "hres": "house-resolution",
        "sres": "senate-resolution",
        "hjres": "house-joint-resolution",
        "sjres": "senate-joint-resolution",
        "hconres": "house-concurrent-resolution",
        "sconres": "senate-concurrent-resolution",
    }.get(bill_type, "bill")
    return f"{WEB_BASE}/bill/{congress}th-congress/{segment}/{number}"


def get_bill(bill_id: str) -> Dict:
    """Fetch a single bill's detailed JSON and return a minimal normalized dict.

    Only uses GET /bill/:congress/:billType/:billNumber
    """
    bill_type, number, _ = _parse_bill_id(bill_id)
    if not bill_type:
        return {"bill_id": bill_id, "title": "", "url": WEB_BASE, "raw": {}}

    log.info("get_bill | bill_id=%s", bill_id)
    # Try the configured session first, then fallback to recent sessions
    conf = os.getenv("CONGRESS_SESSION", "")
    try_order = []
    if conf:
        try_order.append(str(conf))
    for c in ("119", "118", "117", "116", "115"):
        if c not in try_order:
            try_order.append(c)
    used_congress = None
    bill = {}
    for c in try_order:
        url = f"{API_BASE}/bill/{c}/{bill_type}/{number}"
        data = _get(url)
        bill = data.get("bill", {})
        if bill:
            used_congress = c
            break

    title = bill.get("title") or bill.get("titleTop") or ""
    result = {
        "bill_id": bill_id,
        "title": title,
        "url": _bill_web_url(bill_type, number, used_congress or (conf or "")),
        "raw": bill,
    }
    return result


def get_bill_committees(bill_id: str) -> List[str]:
    """Fetch committees for a bill and return a list of committee codes (e.g., HSGO, HSRU).

    Endpoint: GET /bill/:congress/:billType/:billNumber/committees
    """
    bill_type, number, _ = _parse_bill_id(bill_id)
    if not bill_type:
        return []
    conf = os.getenv("CONGRESS_SESSION", "")
    if not conf:
        return []
    codes: List[str] = []
    seen = set()
    c = str(conf)
    url = f"{API_BASE}/bill/{c}/{bill_type}/{number}/committees"
    data = _get(url)
    items = data.get("committees") or []
    if not isinstance(items, list):
        return []
    def add_code(val: str):
        if not isinstance(val, str):
            return
        letters = "".join(ch for ch in val if ch.isalpha())[:4].upper()
        if letters and letters not in seen:
            seen.add(letters)
            codes.append(letters)

    for it in items:
        if not isinstance(it, dict):
            continue
        # only use systemCode
        sc = it.get("systemCode")
        add_code(sc)
        # include subcommittees if present
        subs = it.get("subcommittees") or []
        if isinstance(subs, list):
            for sub in subs:
                if isinstance(sub, dict):
                    add_code(sub.get("systemCode"))
    return codes
