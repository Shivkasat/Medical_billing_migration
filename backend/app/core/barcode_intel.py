"""Pharmaceutical Barcode Intelligence: GS1 AI parser & QR/barcode classifier.

Distinguishes:
  - product        : standard retail/manufacturer/Mediverse barcodes (EAN-13, EAN-8, UPC-A, Code 128, Code 39, etc.)
  - gs1_pharma     : GS1-128 / GS1 DataMatrix / GS1 Digital Link with GTIN, Batch (10), Mfg (11), Expiry (17), Serial (21)
  - upi_payment    : UPI payment QR codes (must NEVER be added as medicines)
  - url            : arbitrary website / marketing URLs (must NEVER be auto-navigated or added as medicines)
  - pairing_qr     : Mediverse mobile scanner pairing QR codes
  - rejected       : empty or non-product payloads
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional
from urllib.parse import parse_qs, urlparse

GS = "\x1d"  # ASCII Group Separator (FNC1 in decoded GS1 strings)

_FIXED_AIS: dict[str, int] = {
    "00": 18,
    "01": 14,
    "02": 14,
    "11": 6,
    "12": 6,
    "13": 6,
    "15": 6,
    "16": 6,
    "17": 6,
    "20": 2,
}

_VAR_AIS: tuple[str, ...] = ("10", "21", "22", "30", "37", "240", "241", "250", "251")


@dataclass
class ParsedBarcode:
    raw: str
    classification: str  # product | gs1_pharma | upi_payment | url | pairing_qr | rejected
    barcode_format: str
    lookup_candidates: list[str] = field(default_factory=list)
    gtin: Optional[str] = None
    product_code: Optional[str] = None
    batch_no: Optional[str] = None
    mfg_date: Optional[str] = None   # ISO YYYY-MM-DD
    expiry_date: Optional[str] = None  # ISO YYYY-MM-DD
    serial_no: Optional[str] = None
    ais: dict[str, str] = field(default_factory=dict)
    reason: Optional[str] = None


def _parse_gs1_yymmdd(raw: str) -> Optional[str]:
    if not raw or len(raw) != 6 or not raw.isdigit():
        return None
    yy = int(raw[0:2])
    mm = int(raw[2:4])
    dd = int(raw[4:6])
    year = 2000 + yy if yy < 80 else 1900 + yy
    if not (1 <= mm <= 12):
        return None
    last_day = calendar.monthrange(year, mm)[1]
    if dd == 0:
        dd = last_day
    if not (1 <= dd <= last_day):
        return None
    return date(year, mm, dd).isoformat()


def _parse_gs1_parenthesized(text: str) -> dict[str, str]:
    ais: dict[str, str] = {}
    matches = list(re.finditer(r"\((\d{2,4})\)", text))
    for idx, m in enumerate(matches):
        ai = m.group(1)
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        val = text[start:end].strip(GS + " \r\n\t")
        if val:
            ais[ai] = val
    return ais


def _parse_gs1_raw(text: str) -> dict[str, str]:
    """Parse raw FNC1-delimited GS1 element string (without parentheses)."""
    cleaned = text
    for prefix in ("]d2", "]C1", "]e0", "]Q3"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
            break
    cleaned = cleaned.lstrip(GS)
    ais: dict[str, str] = {}
    i = 0
    n = len(cleaned)
    while i < n:
        if cleaned[i] == GS:
            i += 1
            continue
        matched = False
        # Check 2-digit fixed AIs
        if i + 2 <= n and cleaned[i:i + 2] in _FIXED_AIS:
            ai = cleaned[i:i + 2]
            length = _FIXED_AIS[ai]
            val = cleaned[i + 2:i + 2 + length]
            if len(val) == length:
                ais[ai] = val
                i += 2 + length
                matched = True
        if matched:
            continue
        # Check 3-digit then 2-digit variable AIs
        for ai in sorted(_VAR_AIS, key=len, reverse=True):
            if cleaned.startswith(ai, i):
                start = i + len(ai)
                gs_pos = cleaned.find(GS, start)
                end = gs_pos if gs_pos != -1 else n
                val = cleaned[start:end]
                if val:
                    ais[ai] = val
                i = end + 1 if gs_pos != -1 else n
                matched = True
                break
        if not matched:
            break
    return ais


def _gtin_candidates(gtin: str) -> list[str]:
    out: list[str] = []
    if gtin:
        out.append(gtin)
        if len(gtin) == 14 and gtin.startswith("0"):
            out.append(gtin[1:])  # EAN-13
        if len(gtin) == 14 and gtin.startswith("00"):
            out.append(gtin[2:])  # UPC-A
    return out


def _detect_1d_format(code: str, hint: Optional[str] = None) -> str:
    if hint:
        return hint.upper()
    if code.isdigit():
        if len(code) == 13:
            return "EAN_13"
        if len(code) == 8:
            return "EAN_8"
        if len(code) == 12:
            return "UPC_A"
        if len(code) in (6, 7):
            return "UPC_E"
        if len(code) == 14:
            return "GS1_128"
    if re.fullmatch(r"[A-Z0-9\-\.\ \$\/\+\%]+", code):
        return "CODE_39"
    return "CODE_128"


def parse_barcode(raw_code: str, format_hint: Optional[str] = None) -> ParsedBarcode:
    raw = (raw_code or "").strip()
    if not raw:
        return ParsedBarcode(raw="", classification="rejected", barcode_format="UNKNOWN", reason="Empty barcode.")

    lower = raw.lower()

    # 1. UPI Payment QR codes — never treat as medicine
    if lower.startswith("upi://"):
        return ParsedBarcode(
            raw=raw,
            classification="upi_payment",
            barcode_format=format_hint or "QR_CODE",
            reason="UPI payment QR code detected. Not a medicine barcode.",
        )

    # 2. Mediverse Pairing QR codes
    if "mobile-scanner" in lower and ("session=" in lower or "code=" in lower):
        return ParsedBarcode(
            raw=raw,
            classification="pairing_qr",
            barcode_format=format_hint or "QR_CODE",
            reason="Mediverse device pairing QR code.",
        )
    if lower.startswith("mediverse://pair"):
        return ParsedBarcode(
            raw=raw,
            classification="pairing_qr",
            barcode_format=format_hint or "QR_CODE",
            reason="Mediverse device pairing QR code.",
        )

    # 3. URLs (check for GS1 Digital Link vs arbitrary website/marketing URL)
    if lower.startswith(("http://", "https://", "www.")):
        parsed_url = urlparse(raw if "://" in raw else f"https://{raw}")
        parts = [p for p in parsed_url.path.split("/") if p]
        # GS1 Digital Link pattern: /01/<gtin>(/10/<batch>)?(/17/<yymmdd>)?(/21/<serial>)?
        if len(parts) >= 2 and parts[0] == "01" and parts[1].isdigit() and len(parts[1]) in (8, 12, 13, 14):
            ais: dict[str, str] = {}
            for idx in range(0, len(parts) - 1, 2):
                ais[parts[idx]] = parts[idx + 1]
            qs = parse_qs(parsed_url.query)
            for k in ("10", "11", "17", "21"):
                if k in qs and qs[k]:
                    ais[k] = qs[k][0]
            gtin = ais.get("01", "").zfill(14) if len(ais.get("01", "")) < 14 else ais.get("01")
            return ParsedBarcode(
                raw=raw,
                classification="gs1_pharma",
                barcode_format=format_hint or "QR_CODE",
                lookup_candidates=_gtin_candidates(gtin) + ([ais["01"]] if ais.get("01") not in _gtin_candidates(gtin) else []),
                gtin=gtin,
                product_code=ais.get("240") or gtin,
                batch_no=ais.get("10"),
                mfg_date=_parse_gs1_yymmdd(ais.get("11", "")),
                expiry_date=_parse_gs1_yymmdd(ais.get("17", "")),
                serial_no=ais.get("21"),
                ais=ais,
            )
        return ParsedBarcode(
            raw=raw,
            classification="url",
            barcode_format=format_hint or "QR_CODE",
            reason="Website or marketing URL QR code detected. Not a medicine barcode.",
        )

    # 4. GS1 DataMatrix / GS1-128
    is_gs1_prefixed = raw.startswith(("]d2", "]C1", "]e0", "]Q3", "(01)", "(00)", "(10)")) or (GS in raw)
    is_gs1_unparenthesized = raw.startswith("01") and len(raw) > 16 and raw[2:16].isdigit()
    if is_gs1_prefixed or is_gs1_unparenthesized:
        ais = _parse_gs1_parenthesized(raw) if "(" in raw else _parse_gs1_raw(raw)
        if "01" in ais or "10" in ais or "17" in ais or "21" in ais:
            gtin = ais.get("01")
            candidates = _gtin_candidates(gtin or "")
            if ais.get("240"):
                candidates.append(ais["240"])
            if raw not in candidates:
                candidates.append(raw)
            fmt = format_hint or ("DATA_MATRIX" if raw.startswith("]d2") or GS in raw else "GS1_128")
            return ParsedBarcode(
                raw=raw,
                classification="gs1_pharma",
                barcode_format=fmt,
                lookup_candidates=candidates,
                gtin=gtin,
                product_code=ais.get("240") or gtin,
                batch_no=ais.get("10"),
                mfg_date=_parse_gs1_yymmdd(ais.get("11", "")),
                expiry_date=_parse_gs1_yymmdd(ais.get("17", "")),
                serial_no=ais.get("21"),
                ais=ais,
            )

    # 5. Reject obvious multi-line / long non-barcode text (e.g., vCard, WiFi QR, plain paragraphs)
    if lower.startswith(("wifi:", "begin:vcard", "smsto:", "mailto:", "tel:", "geo:")) or len(raw) > 80 or "\n" in raw:
        return ParsedBarcode(
            raw=raw,
            classification="rejected",
            barcode_format=format_hint or "QR_CODE",
            reason="Non-product QR payload detected.",
        )

    # 6. Standard product / manufacturer / Mediverse barcode
    candidates = [raw]
    if raw.isdigit() and len(raw) == 12:
        # UPC-A can also be stored as EAN-13 with leading 0
        candidates.append("0" + raw)
    elif raw.isdigit() and len(raw) == 13 and raw.startswith("0"):
        candidates.append(raw[1:])

    return ParsedBarcode(
        raw=raw,
        classification="product",
        barcode_format=_detect_1d_format(raw, format_hint),
        lookup_candidates=candidates,
        product_code=raw,
    )
