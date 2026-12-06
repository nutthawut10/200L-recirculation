"""Read the drum-at-customer report (8.1.1) into opening rows.

The sheet is the stock-on-hand export: a title line with the as-of
timestamp, then Code, Customer Name, Address, Branch, Qty (Drum)
and Last Transaction.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO


def parse_opening_workbook(source, original_name=""):
    from openpyxl import load_workbook

    if isinstance(source, (bytes, bytearray)):
        workbook = load_workbook(BytesIO(source), data_only=True)
    else:
        workbook = load_workbook(source, data_only=True)
    try:
        if not workbook.sheetnames:
            raise ValueError("ไฟล์นี้ไม่มีชีตข้อมูล")
        sheet = workbook[workbook.sheetnames[0]]
        as_of = _as_of(sheet) or _as_of_name(original_name)
        header_row, columns = _header(sheet)
        if "code" not in columns or "qty" not in columns:
            raise ValueError("ไฟล์นี้ไม่ใช่รายงานยอดถังคงค้าง ต้องมีคอลัมน์ Code และ Qty (Drum)")
        if as_of is None:
            raise ValueError("หาวันที่ของรายงานไม่เจอ ต้องมีวันที่ในหัวตาราง หรือชื่อไฟล์แบบ YYMMDD")

        rows = []
        warnings = []
        seen = {}
        for index, raw in enumerate(sheet.iter_rows(min_row=header_row + 1, values_only=True), header_row + 1):
            bp_code = _bp(_cell(raw, columns.get("code")))
            if not bp_code:
                continue
            if not bp_code.isdigit() or len(bp_code) < 5:
                warnings.append(f"แถว {index} ข้ามรหัส {bp_code}")
                continue
            qty = _qty(_cell(raw, columns.get("qty")))
            if qty is None:
                warnings.append(f"แถว {index} {bp_code} ไม่มีจำนวนถัง")
                continue
            if qty < 0:
                warnings.append(f"แถว {index} {bp_code} จำนวนติดลบ")
                continue
            row = {
                "excel_row": index,
                "bp_code": bp_code,
                "customer_name": _clip(_cell(raw, columns.get("name")), 255),
                "address1": _clip(_cell(raw, columns.get("address1")), 255),
                "address2": _clip(_cell(raw, columns.get("address2")), 255),
                "branch": _clip(_cell(raw, columns.get("branch")), 120),
                "qty": qty,
                "last_txn": _day(_cell(raw, columns.get("last"))),
            }
            if bp_code in seen:
                warnings.append(f"รหัส {bp_code} ซ้ำ ใช้แถว {index}")
                rows[seen[bp_code]] = row
                continue
            seen[bp_code] = len(rows)
            rows.append(row)
        if not rows:
            raise ValueError("ไม่พบแถวลูกค้าในไฟล์นี้")
        total = sum((row["qty"] for row in rows), Decimal("0"))
        return {
            "sheet": sheet.title,
            "as_of": as_of,
            "rows": rows,
            "warnings": warnings,
            "total": total,
        }
    finally:
        workbook.close()


def _header(sheet):
    for index, raw in enumerate(sheet.iter_rows(max_row=12, values_only=True), 1):
        columns = {}
        for position, value in enumerate(raw):
            key = _header_key(value)
            if key and key not in columns:
                columns[key] = position
        if "code" in columns and "qty" in columns:
            return index, columns
    return 0, {}


def _header_key(value):
    text = _plain(value).lower().replace(" ", "")
    if not text:
        return None
    if text == "code":
        return "code"
    if "customer" in text or text in {"name", "ชื่อลูกค้า"}:
        return "name"
    if text.startswith("address1") or text in {"address", "ที่อยู่"}:
        return "address1"
    if text.startswith("address2"):
        return "address2"
    if "branch" in text or "สาขา" in text:
        return "branch"
    if "qty" in text or "จำนวน" in text:
        return "qty"
    if "last" in text or "transaction" in text:
        return "last"
    return None


def _as_of(sheet):
    for raw in sheet.iter_rows(max_row=6, values_only=True):
        for value in raw:
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, date):
                return value
    return None


def _as_of_name(name):
    match = re.search(r"(?<!\d)(\d{2})(\d{2})(\d{2})(?!\d)", name or "")
    if not match:
        return None
    year, month, day = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    year += 2000 if year < 100 else 0
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _cell(raw, position):
    if position is None or position >= len(raw):
        return None
    return raw[position]


def _bp(value):
    if value is None or value == "" or isinstance(value, bool):
        return ""
    if isinstance(value, float):
        if not value.is_integer():
            return str(value).strip()
        value = int(value)
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text


def _qty(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _day(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _plain(value)
    if not text:
        return None
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _plain(value):
    if value is None:
        return ""
    return str(value).strip()


def _clip(value, limit):
    text = _plain(value)
    if not text:
        return None
    return text[:limit]
