"""Read ERP delivery-plan workbooks and reference workbooks.

The export is not a flat table. Each sheet stacks product sections
("Oil (Drum 190 Kg) Unit : DRUM"), repeats a Thai header, then mixes
real order lines with subtotal formulas. Continuation lines often leave
the customer and item blank. This parser accepts that layout and the
shifted column layout of a manually trimmed file.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

HEADER_ALIASES = {
    "product_group": ("ชนิดสินค้า", "producttype", "productgroup"),
    "delivery_date": ("วันที่ถึงลูกค้า", "วันที่ส่ง", "วันที่จัดส่ง", "deliverydate", "date"),
    "delivery_time": ("เวลา", "เวลาส่ง", "time"),
    "item": ("สินค้า", "ชื่อสินค้า", "รายการสินค้า", "item", "productname", "product"),
    "customer": ("ลูกค้า", "ชื่อลูกค้า", "customer"),
    "qty": ("จำนวน", "จำนวนสินค้า", "จำนวนสั่ง", "qty", "quantity"),
    "ship_mode": ("จัดส่ง", "วิธีจัดส่ง", "shipmode", "deliverytype"),
    "province": ("จังหวัด", "จังหวัดจัดส่ง", "province"),
    "quotation": ("quotation", "qt", "ใบเสนอราคา"),
    "order": ("order(po.)", "order(po)", "order", "po", "เลขที่สั่ง", "เลขที่ใบสั่ง", "เลขที่ออเดอร์"),
    "erp_status": ("status", "สถานะ"),
    "tms_status": ("tmsstatus", "tms"),
}

COLUMN_TH = {
    "product_group": "ชนิดสินค้า",
    "delivery_date": "วันที่ถึงลูกค้า",
    "delivery_time": "เวลา",
    "item": "สินค้า",
    "customer": "ลูกค้า",
    "qty": "จำนวน",
    "ship_mode": "จัดส่ง",
    "province": "จังหวัด",
    "quotation": "Quotation",
    "order": "Order(PO.)",
    "erp_status": "Status",
    "tms_status": "TMS Status",
}
REQUIRED_COLUMNS = ("customer", "item", "qty", "order")

# Longer aliases win so "tms status" is not read as "status".
_ALIAS_ORDER = sorted(
    ((key, alias) for key, aliases in HEADER_ALIASES.items() for alias in aliases),
    key=lambda pair: len(pair[1]),
    reverse=True,
)

SECTION_RE = re.compile(r"unit\s*:\s*([A-Za-z]+)", re.I)
BP_RE = re.compile(r"^(\d{6,12})\s*[:：]\s*(.+)$")
ITEM_RE = re.compile(r"^(\d{4,10})[_\-\s]+(.+)$")
ORDER_RE = re.compile(
    r"^([A-Za-z]{1,4}\d+)\s*(?:/\s*(\d+))?\s*(?:\(([^)]*)\))?\s*$"
)


def parse_workbook(path, progress=None):
    """Return sheets, delivery lines, images, and warnings for one file."""
    import openpyxl

    path = Path(path)
    wb_formula = openpyxl.load_workbook(path, data_only=False)
    wb_cached = openpyxl.load_workbook(path, data_only=True)
    warnings = []
    sheets = []
    names = list(wb_formula.sheetnames)
    try:
        for index, name in enumerate(names):
            ws_f = wb_formula[name]
            ws_v = wb_cached[name] if name in wb_cached.sheetnames else ws_f

            def on_rows(row, max_row, index=index, name=name):
                if progress:
                    progress({
                        "step": "read",
                        "label": "อ่านชีต " + name,
                        "done": row,
                        "total": max_row,
                        "sheet": index + 1,
                        "sheets": len(names),
                    })

            parsed = _parse_sheet(ws_f, ws_v, index, on_rows=on_rows if progress else None)
            sheets.append(parsed)
            warnings.extend(parsed["warnings"])
    finally:
        wb_formula.close()
        wb_cached.close()

    lines = [line for sheet in sheets for line in sheet["lines"]]
    dates = [line["delivery_date"] for line in lines if line["delivery_date"]]
    report_from, report_to = _report_window(sheets, dates)
    return {
        "report_from": report_from,
        "report_to": report_to,
        "sheets": sheets,
        "lines": lines,
        "warnings": warnings,
    }


def _parse_sheet(ws_f, ws_v, index, on_rows=None):
    merges_f = _merge_map(ws_f)
    merges_v = _merge_map(ws_v)
    max_r = min(ws_f.max_row or 1, 3000)
    max_c = min(ws_f.max_column or 1, 40)
    warnings = []
    if (ws_f.max_row or 1) > 3000:
        warnings.append(f"ชีต {ws_f.title} ยาวเกิน 3,000 แถว ส่วนที่เกินไม่ได้ถูกนำเข้า")

    def val(r, c):
        return _cell(ws_f, ws_v, merges_f, merges_v, r, c)

    grid = []
    formula_rows = []
    text_bits = []
    for r in range(1, max_r + 1):
        row = []
        formula_row = []
        for c in range(1, max_c + 1):
            raw = ws_f.cell(r, c).value
            if raw is None:
                raw = merges_f.get((r, c))
            formula_row.append(isinstance(raw, str) and raw.startswith("="))
            row.append(val(r, c))
        grid.append(row)
        formula_rows.append(formula_row)
        if on_rows and (r == 1 or r % 40 == 0 or r == max_r):
            on_rows(r, max_r)
        if len(text_bits) < 80:
            bits = [str(v).strip() for v in row if v not in (None, "")]
            if bits:
                text_bits.append(" | ".join(bits)[:240])

    headers = None
    found_columns = set()
    section_title = None
    unit = None
    fill = {}
    lines = []
    formula_count = 0
    filled = []
    suspicious = []

    for offset, row in enumerate(grid):
        excel_row = offset + 1
        section = _section(row)
        if section:
            section_title, unit = section
            fill = {}
            continue
        header = _header_map(row)
        if header and "qty" in header and "customer" in header:
            headers = header
            found_columns.update(header)
            fill = {}
            continue
        if not headers:
            continue
        qty_index = headers.get("qty")
        qty_is_formula = (
            qty_index is not None
            and qty_index < len(formula_rows[offset])
            and formula_rows[offset][qty_index]
        )
        if qty_is_formula and _decimal(_at(row, qty_index)) is None:
            formula_count += 1
            continue
        parsed = _line_from_row(
            row, headers, fill, section_title, unit, ws_f.title, excel_row
        )
        if parsed:
            lines.append(parsed)
            if parsed["flags"]:
                filled.append(
                    {
                        "row": excel_row,
                        "order": parsed["order_raw"],
                        "flags": parsed["flags"],
                    }
                )
            continue
        qty = _decimal(_at(row, qty_index))
        documented = any(
            _text(_at(row, headers.get(key)))
            for key in ("order", "quotation", "ship_mode")
        )
        if qty not in (None, 0) and not documented:
            suspicious.append(f"แถว {excel_row} มีจำนวน {qty} แต่ไม่มีเลขที่สั่ง ใบเสนอราคา หรือวิธีจัดส่ง")

    if formula_count:
        warnings.append(
            f"ชีต {ws_f.title} ข้าม {formula_count} แถวที่เป็นสูตรและไม่มีค่าจำนวนที่คำนวณไว้ในไฟล์"
        )
    if headers is None:
        warnings.append(f"ชีต {ws_f.title} ไม่พบตารางแผนส่ง")
    missing = [COLUMN_TH[key] for key in REQUIRED_COLUMNS if key not in found_columns]
    if missing and headers is not None:
        warnings.append("ชีต " + ws_f.title + " ขาดคอลัมน์ " + ", ".join(missing))
    audit = {
        "columns": [COLUMN_TH[key] for key in COLUMN_TH if key in found_columns],
        "absent": [COLUMN_TH[key] for key in COLUMN_TH if key not in found_columns],
        "imported": len(lines),
        "formula": formula_count,
        "filled": filled,
        "suspicious": suspicious,
    }

    images = _images(ws_f)
    return {
        "name": ws_f.title,
        "index": index,
        "text_preview": "\n".join(text_bits)[:2000],
        "images": images,
        "lines": lines,
        "warnings": warnings,
        "audit": audit,
    }


def _line_from_row(row, headers, fill, section_title, unit, sheet_name, excel_row):
    raw = {key: _at(row, col) for key, col in headers.items()}
    qty = _decimal(raw.get("qty"))
    if qty is None:
        return None

    order_raw = _text(raw.get("order"))
    quotation = _text(raw.get("quotation"))
    ship_mode = _text(raw.get("ship_mode"))
    # Subtotals and the From/To date footer also contain numbers.
    # A real ERP line always carries an order, a quotation, or a ship mode.
    if not (order_raw or quotation or ship_mode):
        return None

    customer_raw = _flatten(raw.get("customer"))
    item_raw = _flatten(raw.get("item"))
    province = _text(raw.get("province"))

    product_group = _text(raw.get("product_group")) or fill.get("product_group")
    delivery_date = _as_date(raw.get("delivery_date")) or fill.get("delivery_date")
    delivery_time = _as_time(raw.get("delivery_time")) or fill.get("delivery_time")
    if not item_raw:
        item_raw = fill.get("item")
    if not customer_raw:
        customer_raw = fill.get("customer")
    if not province:
        province = fill.get("province")

    flags = []
    if customer_raw and not _text(raw.get("customer")):
        flags.append("filled_customer")
    if item_raw and not _text(raw.get("item")):
        flags.append("filled_item")

    bp_code, customer_name, ship_note = _split_customer(customer_raw)
    if customer_raw and not bp_code:
        flags.append("missing_bp")
    if ship_note:
        flags.append("embedded_note")
        if "เก็บถัง" in ship_note:
            flags.append("collect_empty")

    item_code, item_name = _split_item(item_raw)
    order_doc, order_line, customer_po = _split_order(order_raw)
    drum_class, is_recirc = classify_drum(section_title, unit, item_name, item_raw)

    fill.update(
        {
            "product_group": product_group,
            "delivery_date": delivery_date,
            "delivery_time": delivery_time,
            "item": item_raw,
            "customer": customer_raw,
            "province": province,
        }
    )

    return {
        "sheet_name": sheet_name,
        "excel_row": excel_row,
        "section_title": section_title,
        "unit": (unit or "").upper() or None,
        "drum_class": drum_class,
        "is_recirc": is_recirc,
        "product_group": product_group,
        "delivery_date": delivery_date,
        "delivery_time": delivery_time,
        "item_code": item_code,
        "item_name": item_name or item_raw,
        "bp_code": bp_code,
        "customer_name": customer_name,
        "customer_raw": customer_raw,
        "ship_note": ship_note,
        "qty": qty,
        "ship_mode": ship_mode,
        "province": province,
        "quotation": quotation,
        "order_raw": order_raw,
        "order_doc": order_doc,
        "order_line": order_line,
        "customer_po": customer_po,
        "erp_status": _text(raw.get("erp_status")),
        "tms_status": _text(raw.get("tms_status")),
        "flags": flags,
    }


def classify_drum(section_title, unit, item_name, item_raw=""):
    text = " ".join(
        part for part in (section_title, unit, item_name, item_raw) if part
    ).lower()
    unit_name = (unit or "").upper()
    looks_like_drum = unit_name == "DRUM" or "drum" in text or "ถัง" in text
    if not looks_like_drum:
        return "none", False
    if re.search(r"20\s*kg", text) and "200" not in text:
        return "lecithin_20", False
    if any(word in text for word in ("lecithin", "leci", "เลซิ", "เลซิธิน")):
        return "lecithin_200", True
    if any(token in text for token in ("200", "190", "drum")):
        return "oil_200l", True
    return "other_drum", True


def _header_map(row):
    found = {}
    for index, value in enumerate(row):
        key = _header_key(value)
        if key and key not in found:
            found[key] = index
    return found if len(found) >= 4 else None


def _header_key(value):
    if not isinstance(value, str):
        return None
    token = re.sub(r"\s+", "", value).strip().lower()
    if not token:
        return None
    for key, alias in _ALIAS_ORDER:
        if token == alias:
            return key
    return None


def _section(row):
    for value in row:
        if not isinstance(value, str):
            continue
        match = SECTION_RE.search(value)
        if match and "ชนิดสินค้า" not in value:
            return value.strip(), match.group(1).upper()
    return None


def _split_customer(raw):
    if not raw:
        return None, None, None
    match = BP_RE.match(raw.strip())
    if not match:
        return None, raw.strip(), None
    bp_code, rest = match.group(1), match.group(2).strip()
    note = None
    if "  " in rest:
        name, note = rest.split("  ", 1)
        name, note = name.strip(), note.strip() or None
    else:
        name = rest
    return bp_code, name or rest, note


def _split_item(raw):
    if not raw:
        return None, None
    match = ITEM_RE.match(raw.strip())
    if not match:
        return None, raw.strip()
    return match.group(1), match.group(2).strip()


def _split_order(raw):
    if not raw:
        return None, None, None
    match = ORDER_RE.match(raw.strip())
    if not match:
        return None, None, raw.strip()
    po = (match.group(3) or "").strip() or None
    line = int(match.group(2)) if match.group(2) else None
    return match.group(1), line, po


def _report_window(sheets, dates):
    found = []
    for sheet in sheets:
        for line in sheet["text_preview"].splitlines()[:8]:
            for token in re.findall(r"\d{1,2}/\d{1,2}/\d{4}", line):
                parsed = _as_date(token)
                if parsed:
                    found.append(parsed)
    if found:
        return min(found), max(found)
    if dates:
        return min(dates), max(dates)
    return None, None


def _images(ws):
    images = []
    for image in getattr(ws, "_images", []) or []:
        try:
            data = image._data()
        except Exception:
            continue
        if not data:
            continue
        images.append(
            {
                "data": data,
                "ext": _sniff(data),
                "width": getattr(image, "width", None),
                "height": getattr(image, "height", None),
            }
        )
    return images


def _merge_map(ws):
    mapping = {}
    try:
        ranges = list(ws.merged_cells.ranges)
    except Exception:
        return mapping
    for merged in ranges:
        value = ws.cell(merged.min_row, merged.min_col).value
        for row in range(merged.min_row, merged.max_row + 1):
            for col in range(merged.min_col, merged.max_col + 1):
                mapping[(row, col)] = value
    return mapping


def _cell(ws_f, ws_v, merges_f, merges_v, row, col):
    value = ws_f.cell(row, col).value
    if value is None:
        value = merges_f.get((row, col))
    if isinstance(value, str) and value.startswith("="):
        value = ws_v.cell(row, col).value
        if value is None:
            value = merges_v.get((row, col))
        if isinstance(value, str) and value.startswith("="):
            return None
    return value


def _at(row, index):
    if index is None or index >= len(row):
        return None
    return row[index]


def _flatten(value):
    text = _text(value)
    if not text:
        return None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]*\n[ \t]*", "  ", text)
    text = re.sub(r"[ \t]{3,}", "  ", text)
    return text.strip()


def _text(value):
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text or text.startswith("="):
            return None
        return text
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip() or None


def _decimal(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text or text.startswith("="):
            return None
        try:
            num = Decimal(text)
        except InvalidOperation:
            return None
        return num if num.is_finite() else None
    if isinstance(value, (int, float, Decimal)):
        try:
            num = Decimal(str(value))
        except InvalidOperation:
            return None
        return num if num.is_finite() else None
    return None


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Excel serial, only when it is in a plausible delivery range.
        if 40000 < float(value) < 60000:
            base = datetime(1899, 12, 30)
            return (base + timedelta(days=float(value))).date()
    if isinstance(value, str):
        token = value.strip()[:10]
        for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
            try:
                return datetime.strptime(token, fmt).date()
            except ValueError:
                continue
    return None


def _as_time(value):
    if isinstance(value, datetime):
        return value.strftime("%H:%M")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    text = _text(value)
    if not text:
        return None
    match = re.match(r"^(\d{1,2}):(\d{2})", text)
    if not match:
        return text[:8]
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def read_sheet_grid(path, sheet_name=None):
    """Return one worksheet using the file's own fonts, fills, borders, and widths."""
    import openpyxl
    from openpyxl.utils import get_column_letter

    path = Path(path)
    wb_formula = openpyxl.load_workbook(path, data_only=False)
    try:
        names = list(wb_formula.sheetnames)
        name = sheet_name if sheet_name in names else names[0]
        ws = wb_formula[name]
        max_r = min(ws.max_row or 1, 3000)
        max_c = min(ws.max_column or 1, 40)
        covered = set()
        spans = {}
        for merged in ws.merged_cells.ranges:
            spans[(merged.min_row, merged.min_col)] = (
                merged.max_row - merged.min_row + 1,
                merged.max_col - merged.min_col + 1,
            )
            for r in range(merged.min_row, merged.max_row + 1):
                for c in range(merged.min_col, merged.max_col + 1):
                    if (r, c) != (merged.min_row, merged.min_col):
                        covered.add((r, c))
        raw = {}
        meta = {}
        last_col = 1
        for r in range(1, max_r + 1):
            for c in range(1, max_c + 1):
                cell = ws.cell(r, c)
                raw[(r, c)] = cell.value
                meta[(r, c)] = cell
                if cell.value not in (None, ""):
                    last_col = max(last_col, c)
                colspan = spans.get((r, c), (1, 1))[1]
                if colspan > 1:
                    last_col = max(last_col, c + colspan - 1)
        resolved = _resolve_formulas(raw)
        rows = []
        for r in range(1, max_r + 1):
            hidden = bool(ws.row_dimensions[r].hidden)
            height = ws.row_dimensions[r].height
            cells = []
            for c in range(1, last_col + 1):
                cell = meta[(r, c)]
                value = resolved.get((r, c))
                formula = cell.value if isinstance(cell.value, str) and str(cell.value).startswith("=") else ""
                text = _present(value, cell.number_format)
                rowspan, colspan = spans.get((r, c), (1, 1))
                cells.append({
                    "text": text,
                    "formula": bool(formula),
                    "skip": (r, c) in covered,
                    "rowspan": rowspan,
                    "colspan": colspan,
                    "cls": "num" if _looks_number(value) else "",
                    "style": _cell_style(cell, height),
                })
            rows.append({"number": r, "hidden": hidden, "cells": cells})
        while rows and not rows[-1]["hidden"] and not any(cell["text"] for cell in rows[-1]["cells"]):
            rows.pop()
        widths = []
        for index in range(1, last_col + 1):
            dim = ws.column_dimensions.get(get_column_letter(index))
            widths.append(_col_px(None if dim is None else dim.width))
        return {
            "names": names,
            "name": name,
            "letters": [get_column_letter(index) for index in range(1, last_col + 1)],
            "widths": widths,
            "rows": rows,
        }
    finally:
        wb_formula.close()


def _excel_text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        if value.hour == 0 and value.minute == 0 and value.second == 0:
            return value.strftime("%d/%m/%Y")
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}"
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return str(int(value))
        return f"{value:f}".rstrip("0").rstrip(".")
    return str(value).replace("\n", " ").strip()


def _looks_number(value):
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


_PENDING = object()
_CELL_REF = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+)$", re.I)
_MID = re.compile(r'^=MID\("([^"]*)",\s*(\d+)\s*,\s*(\d+)\s*\)$', re.I)


def _present(value, fmt):
    if isinstance(value, str) and value.startswith("="):
        return value
    if _looks_number(value):
        number = Decimal(str(value))
        if fmt and "0.00" in fmt:
            return f"{number:,.2f}"
        if number == number.to_integral_value():
            return f"{int(number):,}" if abs(number) >= 1000 else str(int(number))
        return f"{number:,.2f}"
    return _excel_text(value)


def _col_px(width):
    if width is None:
        width = 8.43
    if width < 1:
        return max(8, int(round(width * 12)))
    return int(round(width * 7 + 5))


def _css_color(color, keep_white=False):
    if color is None:
        return None
    try:
        rgb = color.rgb
    except Exception:
        return None
    if not isinstance(rgb, str) or not re.fullmatch(r"[0-9A-Fa-f]{6,8}", rgb):
        return None
    hex_color = rgb[-6:]
    if hex_color.upper() == "000000":
        return None
    if hex_color.upper() == "FFFFFF" and not keep_white:
        return None
    return "#" + hex_color


def _cell_style(cell, row_height):
    bits = []
    fill = cell.fill
    if fill is not None and fill.patternType == "solid":
        paint = _css_color(fill.fgColor, keep_white=True)
        if paint and paint.upper() != "#FFFFFF":
            bits.append(f"background:{paint}")
    font = cell.font
    if font is not None:
        ink = _css_color(font.color, keep_white=True)
        if ink:
            bits.append(f"color:{ink}")
        if font.bold:
            bits.append("font-weight:700")
        if font.italic:
            bits.append("font-style:italic")
        if font.size and float(font.size) != 10:
            bits.append(f"font-size:{round(float(font.size) * 1.33)}px")
        if font.name and font.name != "Tahoma":
            bits.append(f"font-family:{font.name}, Tahoma, sans-serif")
    align = cell.alignment.horizontal if cell.alignment is not None else None
    if align in {"left", "center", "right"}:
        bits.append(f"text-align:{align}")
    border = cell.border
    if border is not None:
        for edge, side in (("left", border.left), ("right", border.right), ("top", border.top), ("bottom", border.bottom)):
            if side is not None and side.style:
                bits.append(f"border-{edge}:1px solid #000")
    if row_height and row_height > 15:
        bits.append(f"height:{round(row_height * 1.33)}px")
    return ";".join(bits)


def _resolve_formulas(raw):
    resolved = {}
    pending = {}
    for key, value in raw.items():
        if isinstance(value, str) and value.startswith("="):
            pending[key] = value
        else:
            resolved[key] = value

    def lookup(token):
        match = _CELL_REF.match(token.strip())
        if not match:
            return _PENDING
        from openpyxl.utils import column_index_from_string

        key = (int(match.group(2)), column_index_from_string(match.group(1)))
        if key in pending:
            return _PENDING
        return resolved.get(key)

    for _round in range(8):
        if not pending:
            break
        moved = False
        for key, formula in list(pending.items()):
            value = _eval_formula(formula, lookup)
            if value is _PENDING:
                continue
            resolved[key] = value
            del pending[key]
            moved = True
        if not moved:
            break
    for key, formula in pending.items():
        resolved[key] = formula
    return resolved


def _eval_formula(formula, lookup):
    text = formula.strip()
    upper = text.upper()
    if upper == "=NOW()":
        return datetime.now()
    mid = _MID.match(text)
    if mid:
        source, start, length = mid.group(1), int(mid.group(2)), int(mid.group(3))
        return source[start - 1:start - 1 + length]
    if upper.startswith("=SUM(") and text.endswith(")"):
        total = Decimal("0")
        for part in text[5:-1].split(","):
            part = part.strip()
            if ":" in part:
                start, end = part.split(":", 1)
                keys = _range_keys(start, end)
                for key_token in keys:
                    value = lookup(key_token)
                    if value is _PENDING:
                        return _PENDING
                    total += _as_decimal(value)
            else:
                value = lookup(part)
                if value is _PENDING:
                    return _PENDING
                total += _as_decimal(value)
        return total
    if "&" in text:
        pieces = []
        for part in _split_concat(text[1:]):
            if part.startswith('"') and part.endswith('"'):
                pieces.append(part[1:-1])
                continue
            value = lookup(part)
            if value is _PENDING:
                return _PENDING
            pieces.append("" if value is None else _present(value, None))
        return "".join(pieces)
    if text.startswith("="):
        return lookup(text[1:])
    return text


def _range_keys(start, end):
    from openpyxl.utils import column_index_from_string, get_column_letter

    def point(token):
        match = _CELL_REF.match(token.strip())
        if not match:
            return None
        return int(match.group(2)), column_index_from_string(match.group(1))

    p1 = point(start)
    p2 = point(end)
    if p1 is None or p2 is None:
        return []
    r1, c1 = p1
    r2, c2 = p2
    if (abs(r2 - r1) + 1) * (abs(c2 - c1) + 1) > 5000:
        return []
    tokens = []
    for row in range(min(r1, r2), max(r1, r2) + 1):
        for col in range(min(c1, c2), max(c1, c2) + 1):
            tokens.append(f"{get_column_letter(col)}{row}")
    return tokens


def _as_decimal(value):
    if value is None or value == "":
        return Decimal("0")
    if isinstance(value, str):
        try:
            return Decimal(value.replace(",", ""))
        except InvalidOperation:
            return Decimal("0")
    if _looks_number(value):
        return Decimal(str(value))
    return Decimal("0")


def _split_concat(expr):
    parts = []
    buf = []
    quoted = False
    for char in expr:
        if char == '"':
            quoted = not quoted
            buf.append(char)
        elif char == "&" and not quoted:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(char)
    if buf:
        parts.append("".join(buf).strip())
    return [part for part in parts if part]


def _sniff(data):
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"GIF8":
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "bin"
