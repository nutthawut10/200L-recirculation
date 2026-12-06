"""Read a Thanakorn delivery order into the fields the yard form needs.

The photo is enlarged first. Labels such as DO, DATE, REGISTER, Quantity
and Vehicle sit in fixed places, so each value is taken from the cell
beside or under that label instead of from the first number on the page.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

DO_RE = re.compile(r"^[A-Za-z]\d{6,}$")
DATE_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{4})$")
REF_RE = re.compile(r"\(?\s*([A-Za-z]{0,3}\d{5,}/\d+/\d+)\s*\)?")

_ENGINE = None
_OCR_LOCK = threading.Lock()
_THAI_LETTERS = "กขฃคฅฆงจฉชซฌญฎฏฐฑฒณดตถทธนบปผฝพฟภมยรลวศษสหฬอฮ"
_LETTER_FONTS = (
    r"C:\Windows\Fonts\tahomabd.ttf",
    r"C:\Windows\Fonts\leelawdb.ttf",
)
_LETTER_BANKS = None
_DIGIT_BANK = None


def read_plate(path):
    """Read a close-up Thai vehicle plate. Letters are matched as Thai shapes."""
    with _OCR_LOCK:
        return _read_plate_unlocked(path)


def _read_plate_unlocked(path):
    prepared = _prepare(path)
    warnings = []
    engine = "rapidocr"
    text = ""
    try:
        source = ""
        try:
            source = " ".join(word["t"] for word in _rapid_words(path))
        except Exception:
            source = ""
        try:
            text = " ".join(word["t"] for word in _rapid_words(prepared))
        except Exception:
            try:
                recognized = recognize_image(prepared)
                text = " ".join(recognized.get("lines") or [])
                engine = (recognized.get("lang") or "windows")[:40]
            except Exception as exc:
                text = source
                warnings.append(str(exc) or "อ่านภาพไม่ได้")
        plate = _extract_plate(source) or _extract_plate(text)
        with Image.open(prepared) as prep_img:
            band = _ink_band(prep_img)
        try:
            letters = _thai_letters(band)
        except Exception:
            letters = ""
        digits = _best_digits(source) or _best_digits(text) or _plate_digits(plate)
        if not digits:
            crop = _digit_crop(band)
            if crop is not None:
                digits = _ocr_digits(crop)
        if letters and len(digits) > 4:
            digits = digits[-4:]
        if letters and digits:
            plate = (letters + digits)[:20]
        elif digits and not re.search(r"[ก-๙]", plate or ""):
            plate = digits[:20]
        elif not plate and letters:
            plate = letters
    finally:
        if prepared != Path(path):
            prepared.unlink(missing_ok=True)
    if not plate:
        warnings.append("อ่านทะเบียนไม่เจอ ดูรูปแล้วพิมพ์ในช่องด้านล่าง")
    elif not re.search(r"[ก-๙]", plate):
        warnings.append("ตัวอักษรไทยอ่านไม่ได้ พิมพ์ตัวอักษรหน้าทะเบียนให้ครบ")
    elif not _plate_digits(plate):
        warnings.append("อ่านตัวเลขท้ายทะเบียนไม่ชัด พิมพ์ตัวเลขให้ครบ")
    return {"plate": plate, "warnings": warnings, "engine": engine}


def _extract_plate(text):
    compact = re.sub(r"[\s\-–—._]", "", text or "")
    found = re.findall(r"(?:\d[ก-ฮ]{2}|[ก-ฮ]{1,2})\d{1,4}", compact)
    if not found:
        return ""

    def rank(token):
        digits = re.sub(r"\D", "", token)
        letters = re.findall(r"[ก-ฮ]", token)
        return (len(letters) == 2, len(digits) == 4, len(token))

    return max(found, key=rank)


def _best_digits(text):
    compact = re.sub(r"\s+", "", text or "")
    runs = re.findall(r"\d+", compact)
    exact = [run for run in runs if 1 <= len(run) <= 4]
    if exact:
        return max(exact, key=len)
    if runs:
        return runs[-1][-4:]
    return ""


def _ocr_digits(image):
    gray = image.convert("L")
    mask = gray.point(lambda pixel: 255 if pixel < 180 else 0)
    box = mask.getbbox()
    if box:
        pad = 8
        gray = gray.crop((
            max(0, box[0] - pad),
            max(0, box[1] - pad),
            min(gray.width, box[2] + pad),
            min(gray.height, box[3] + pad),
        ))
    if gray.height < 8 or gray.width < 8:
        return ""
    scale = 80 / gray.height
    gray = gray.resize((max(1, int(gray.width * scale)), 80), Image.Resampling.LANCZOS)
    enlarged = ImageOps.expand(gray.convert("RGB"), border=36, fill="white")
    handle, name = tempfile.mkstemp(prefix="plate-num-", suffix=".png")
    os.close(handle)
    crop_path = Path(name)
    try:
        enlarged.save(crop_path)
        try:
            words = _rapid_words(crop_path)
        except Exception:
            words = []
    finally:
        crop_path.unlink(missing_ok=True)
    return _best_digits(" ".join(item["t"] for item in words))


def _digit_crop(image):
    gap = _letter_gap(image)
    if gap is None:
        return None
    gray, _columns, _ink0, split, _height = gap
    right = gray.crop((split, 0, gray.width, gray.height))
    if right.width < 8:
        return None
    return right


def _ink_band(image):
    gray = ImageOps.autocontrast(image.convert("L"))
    width, height = gray.size
    mask = gray.point(lambda pixel: 0 if pixel < 145 else 255)
    rows = [sum(1 for x in range(0, width, 2) if mask.getpixel((x, y)) == 0) for y in range(height)]
    peak = max(rows) if rows else 0
    if peak < 4:
        return gray
    threshold = peak * 0.35
    best = (0, 0, height)
    start = None
    for y, value in enumerate(rows + [0]):
        if value >= threshold:
            if start is None:
                start = y
        elif start is not None:
            score = sum(rows[start:y])
            if score > best[0]:
                best = (score, start, y)
            start = None
    pad = max(4, (best[2] - best[1]) // 5)
    top = max(0, best[1] - pad)
    bottom = min(height, best[2] + pad)
    return gray.crop((0, top, width, bottom))


def read_slip(path):
    with _OCR_LOCK:
        return _read_slip_unlocked(path)


def _read_slip_unlocked(path):
    prepared = _prepare(path)
    try:
        words = _rapid_words(prepared)
        fields = parse_slip_words(words)
        fields["engine"] = "rapidocr"
        if fields.get("plate") and not re.search(r"[ก-๙]", fields["plate"]):
            try:
                fields["plate"] = _refine_plate(prepared, words, fields["plate"])
            except Exception:
                fields["plate"] = _plate_digits(fields["plate"]) or fields["plate"]
    except Exception:
        from_windows = _windows_fields(prepared)
        fields = from_windows
    finally:
        if prepared != Path(path):
            prepared.unlink(missing_ok=True)
    if fields.get("plate") and not re.search(r"[ก-๙]", fields["plate"]):
        fields["warnings"].append(
            f"อ่านได้เลขทะเบียน {fields['plate']} ตัวอักษรไทยหน้าทะเบียนอ่านไม่ได้ พิมพ์ให้ครบในช่องด้านล่างก่อนกดใส่ในฟอร์ม"
        )
    if not fields.get("do_number") and fields.get("quantity") is None:
        fields["warnings"].append("อ่านเลขที่ DO และจำนวนไม่เจอ ดูรูปแล้วกรอกในช่องด้านล่าง")
    return fields


def parse_slip_words(words):
    fields = _blank()
    if not words:
        return fields
    ordered = sorted(words, key=lambda word: (word["y"], word["x"]))
    _header_column(ordered, fields)
    fields["reference_no"] = _as_reference(_value_text(_below(_label(ordered, lambda text: "REFERENCE" in text and "DOCUMENT" not in text), ordered)))
    fields["plate"] = _as_plate(_value_text(_below(_label(ordered, lambda text: "VEHICLE" in text), ordered)))
    fields["item_code"] = _as_item(_value_text(_below(_label(ordered, lambda text: text.startswith("ITEM")), ordered)))
    fields["quantity"] = _as_qty(_value_text(_below(_label(ordered, lambda text: "QUANTITY" in text or text == "QTY"), ordered)))
    fields["ref_document"] = _as_document(_value_text(_below(_label(ordered, lambda text: "DOCUMENT" in text), ordered)))
    unit = _value_text(_below(_label(ordered, lambda text: text == "UNIT"), ordered))
    fields["unit"] = unit if unit and len(unit) <= 6 else ""
    if not fields["do_number"]:
        fields["do_number"] = _as_do(_nearest_token(ordered, DO_RE))
    if fields["doc_date"] is None:
        fields["doc_date"] = _common_date(ordered)
    if not fields["reference_no"]:
        found = REF_RE.search(" ".join(word["t"] for word in ordered))
        if found:
            fields["reference_no"] = found.group(1).upper()
    return fields


def _header_column(words, fields):
    width = max(word["x"] + word["w"] for word in words)
    height = max(word["y"] + word["h"] for word in words)
    column = [
        word
        for word in words
        if word["x"] > width * 0.68 and word["y"] < height * 0.24
    ]
    column.sort(key=lambda word: word["y"])
    for word in column:
        if not fields["do_number"]:
            found = _as_do(word["t"])
            if found:
                fields["do_number"] = found
                continue
        if fields["doc_date"] is None:
            found = _as_date(word["t"])
            if found:
                fields["doc_date"] = found
                continue
        if not fields["register_no"]:
            found = _as_register(word["t"])
            if found and _as_date(word["t"]) is None:
                fields["register_no"] = found


def _blank():
    return {
        "do_number": "",
        "doc_date": None,
        "register_no": "",
        "plate": "",
        "reference_no": "",
        "item_code": "",
        "quantity": None,
        "ref_document": "",
        "unit": "",
        "ship_hint": "",
        "warnings": [],
    }


def _prepare(path):
    with Image.open(path) as raw_img:
        image = raw_img.convert("RGB")
    image = ImageOps.autocontrast(image)
    if image.width < 1600:
        scale = 1700 / image.width
        image = image.resize((int(image.width * scale), int(image.height * scale)), Image.Resampling.LANCZOS)
    handle, name = tempfile.mkstemp(prefix="slip-", suffix=".png")
    os.close(handle)
    image.save(name)
    return Path(name)


def _rapid_words(path):
    global _ENGINE
    from rapidocr_onnxruntime import RapidOCR

    if _ENGINE is None:
        _ENGINE = RapidOCR()
    result, _elapsed = _ENGINE(str(path))
    words = []
    for item in result or []:
        box, text, score = item[0], str(item[1]).strip(), float(item[2])
        if not text or score < 0.45:
            continue
        xs = [point[0] for point in box]
        ys = [point[1] for point in box]
        words.append(
            {
                "t": text,
                "x": min(xs),
                "y": min(ys),
                "w": max(xs) - min(xs),
                "h": max(ys) - min(ys),
            }
        )
    if not words:
        raise RuntimeError("อ่านตัวอักษรบนใบไม่เจอ")
    return words


def _label(words, test):
    found = [word for word in words if test(_fold(word["t"]))]
    if not found:
        return None
    return min(found, key=lambda word: (word["y"], word["x"]))


def _right_of(label, words):
    if not label:
        return None
    mid = label["y"] + label["h"] / 2
    band = label["h"] * 1.8 + 12
    candidates = [
        word
        for word in words
        if word is not label and word["x"] > label["x"] + min(label["w"] * 0.35, 80) and abs((word["y"] + word["h"] / 2) - mid) <= band
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda word: (abs((word["y"] + word["h"] / 2) - mid), word["x"]))


def _below(label, words):
    if not label:
        return None
    center = label["x"] + label["w"] / 2
    floor = label["y"] + label["h"] * 0.55
    ceiling = label["y"] + max(label["h"] * 5, 90)
    candidates = [word for word in words if word is not label and floor < word["y"] < ceiling]
    if not candidates:
        return None
    return min(candidates, key=lambda word: (abs((word["x"] + word["w"] / 2) - center), word["y"]))


def _value_text(word):
    return "" if not word else _squash(word["t"])


def _fold(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _as_do(text):
    raw = _fold(text)
    if not raw:
        return ""
    match = re.search(r"[A-Z]\d{6,}", _digits(raw, keep_letter=True))
    if not match:
        return ""
    return match.group(0)


def _as_date(text):
    match = re.search(r"(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4})", text or "")
    if not match:
        return None
    day, month, year = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    if not (2015 <= year <= 2040 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _common_date(words):
    found = []
    for word in words:
        parsed = _as_date(word["t"])
        if parsed:
            found.append(parsed)
    if not found:
        return None
    return max(set(found), key=found.count)


def _as_register(text):
    digits = re.sub(r"\D", "", _digits(text or "", keep_letter=False))
    if 5 <= len(digits) <= 8:
        return digits
    return ""


def _as_reference(text):
    match = REF_RE.search(text or "")
    if not match:
        return ""
    return match.group(1).upper()


def _refine_plate(path, words, page_plate):
    word = next((item for item in words if _squash(item["t"]) == _squash(page_plate)), None)
    if word is None:
        word = _below(_label(words, lambda text: "VEHICLE" in text), words)
    if word is None:
        return _plate_digits(page_plate) or page_plate
    with Image.open(path) as image:
        box = (
            max(0, int(word["x"]) - 10),
            max(0, int(word["y"]) - 8),
            min(image.width, int(word["x"] + word["w"]) + 10),
            min(image.height, int(word["y"] + word["h"]) + 8),
        )
        crop = image.crop(box).convert("RGB")
    crop = crop.resize((crop.width * 4, crop.height * 4), Image.Resampling.LANCZOS)
    handle, name = tempfile.mkstemp(prefix="plate-", suffix=".png")
    os.close(handle)
    crop_path = Path(name)
    try:
        crop.save(crop_path)
        try:
            crop_words = _rapid_words(crop_path)
        except Exception:
            crop_words = []
        letters = _thai_letters(crop)
    finally:
        crop_path.unlink(missing_ok=True)
    crop_text = " ".join(item["t"] for item in crop_words)
    plate = _prefer_plate(page_plate, crop_text)
    if letters and plate and not re.search(r"[ก-๙]", plate):
        return (letters + plate)[:20]
    return plate


def _letter_gap(image):
    gray = ImageOps.autocontrast(image.convert("L"))
    mask = gray.point(lambda pixel: 0 if pixel < 150 else 255)
    width, height = mask.size
    columns = [sum(1 for y in range(height) if mask.getpixel((x, y)) == 0) for x in range(width)]
    ink = [index for index, value in enumerate(columns) if value > 3]
    if len(ink) < 8:
        return None
    gap_at = None
    gap_run = 0
    run = 0
    for x in range(ink[0], ink[-1]):
        if columns[x] <= 1:
            run += 1
            if run > gap_run:
                gap_run = run
                gap_at = x - run + 1
        else:
            run = 0
    if gap_at is None or gap_run < 4:
        return None
    split = gap_at + gap_run // 2
    return gray, columns, ink[0], split, height


def _thai_letters(image):
    banks = _letter_banks()
    if not banks:
        return ""
    gap = _letter_gap(image)
    if gap is None:
        return ""
    gray, columns, ink0, split, height = gap
    letter_span = split - ink0
    pieces = 2 if letter_span > height else 1
    found, _leading = _match_letter_span(gray, columns, ink0, split, height, pieces, banks)
    if not found and letter_span > height * 0.7:
        found, _leading = _match_letter_span(gray, columns, ink0, split, height, 2, banks)
    prefix = ""
    if len(found) < 2 and letter_span > height * 1.3:
        wider, leading = _match_letter_span(gray, columns, ink0, split, height, 3, banks)
        if len(wider) > len(found):
            found = wider
            if leading:
                prefix = _one_digit(leading)
    return prefix + "".join(found)


def _match_letter_span(gray, columns, start, end, height, pieces, banks):
    matched = []
    glyphs = []
    for left, right in _chunks(columns, start, end, pieces):
        glyph = gray.crop((left, 0, right, height))
        glyphs.append(glyph)
        matched.append(_match_letter(glyph, banks))
    leading = None
    if matched and not matched[0] and any(matched[1:]):
        leading = glyphs[0]
        matched = matched[1:]
    found = []
    for letter in matched:
        if not letter:
            break
        found.append(letter)
        if len(found) == 2:
            break
    return found, leading


def _one_digit(image):
    bank = _digit_bank()
    if not bank:
        return ""
    sample = _glyph_norm(image)
    ranked = sorted(((_glyph_corr(sample, vector), char) for char, vector in bank.items()), reverse=True)
    if ranked and ranked[0][0] >= 0.75:
        return ranked[0][1]
    return ""


def _digit_bank():
    global _DIGIT_BANK
    if _DIGIT_BANK is not None:
        return _DIGIT_BANK
    path = _LETTER_FONTS[0]
    if not Path(path).is_file():
        _DIGIT_BANK = {}
        return _DIGIT_BANK
    font = ImageFont.truetype(path, 72)
    bank = {}
    for char in "0123456789":
        rendered = Image.new("L", (110, 110), 255)
        ImageDraw.Draw(rendered).text((28, 8), char, fill=0, font=font)
        bank[char] = _glyph_norm(rendered)
    _DIGIT_BANK = bank
    return bank


def _chunks(columns, start, end, parts):
    if parts < 2 or end - start < 12:
        return [(start, end)]
    width = (end - start) / parts
    cuts = [start]
    for index in range(1, parts):
        center = int(start + width * index)
        window = range(max(start + 4, center - int(width * 0.35)), min(end - 4, center + int(width * 0.35)))
        cuts.append(min(window, key=lambda point: columns[point]) if window else center)
    cuts.append(end)
    return list(zip(cuts, cuts[1:]))


def _letter_banks():
    global _LETTER_BANKS
    if _LETTER_BANKS is not None:
        return _LETTER_BANKS
    banks = []
    for path in _LETTER_FONTS:
        if not Path(path).is_file():
            continue
        font = ImageFont.truetype(path, 72)
        bank = {}
        for char in _THAI_LETTERS:
            rendered = Image.new("L", (110, 110), 255)
            ImageDraw.Draw(rendered).text((10, 8), char, fill=0, font=font)
            bank[char] = _glyph_norm(rendered)
        banks.append(bank)
    _LETTER_BANKS = banks
    return banks


def _match_letter(glyph, banks):
    sample = _glyph_norm(glyph)
    picks = []
    for bank in banks:
        ranked = sorted(((_glyph_corr(sample, vector), char) for char, vector in bank.items()), reverse=True)
        if ranked and ranked[0][0] >= 0.62:
            picks.append(ranked[0])
    if len(picks) < 1:
        return ""
    if len({char for _score, char in picks}) == 1:
        return picks[0][1]
    winner = max(picks)
    if winner[0] >= 0.7:
        return winner[1]
    return ""


def _glyph_norm(image):
    mask = image.point(lambda pixel: 255 if pixel < 180 else 0)
    box = mask.getbbox()
    trimmed = image.crop(box) if box else image
    canvas = Image.new("L", (40, 48), 255)
    fitted = ImageOps.contain(trimmed, (36, 44))
    canvas.paste(fitted, ((40 - fitted.width) // 2, (48 - fitted.height) // 2))
    return list(canvas.getdata())


def _glyph_corr(left, right):
    count = len(left)
    sum_left = sum(left)
    sum_right = sum(right)
    sum_left_sq = sum(value * value for value in left)
    sum_right_sq = sum(value * value for value in right)
    mixed = sum(a * b for a, b in zip(left, right))
    numerator = count * mixed - sum_left * sum_right
    denominator = ((count * sum_left_sq - sum_left * sum_left) * (count * sum_right_sq - sum_right * sum_right)) ** 0.5
    if denominator == 0:
        return 0
    return numerator / denominator


def _plate_digits(text):
    return re.sub(r"\D", "", text or "")


def _prefer_plate(page_plate, crop_text):
    if crop_text and re.search(r"[ก-๙]", crop_text):
        return _squash(crop_text)[:20]
    page_digits = _plate_digits(page_plate)
    crop_digits = _plate_digits(crop_text)
    if crop_digits and len(crop_digits) >= 4 and page_digits.endswith(crop_digits) and len(crop_digits) < len(page_digits):
        return crop_digits
    if crop_digits and 4 <= len(crop_digits) <= len(page_digits or crop_digits):
        return crop_digits
    return page_digits or page_plate


def _as_plate(text):
    cleaned = _squash(text).strip("()[]")
    if not cleaned or _is_label(cleaned):
        return ""
    if DATE_RE.match(cleaned):
        return ""
    return cleaned[:20]


def _as_item(text):
    digits = re.sub(r"\D", "", text or "")
    if 5 <= len(digits) <= 8:
        return digits
    return ""


def _as_qty(text):
    digits = re.sub(r"\D", "", text or "")
    if not digits or len(digits) > 4:
        return None
    return int(digits)


def _as_document(text):
    digits = re.sub(r"\D", "", _digits(text or "", keep_letter=False))
    if len(digits) >= 8:
        return digits
    return ""


def _nearest_token(words, pattern):
    for word in words:
        token = _as_do(word["t"])
        if token and pattern.match(token):
            return token
    return ""


def _digits(text, keep_letter):
    out = []
    for char in text or "":
        if char in "Il|!":
            out.append("1")
        elif char in "Oo":
            out.append("0" if not keep_letter else "O")
        elif char in "Ss" and not keep_letter:
            out.append("5")
        else:
            out.append(char)
    return "".join(out)


def _is_label(text):
    folded = _fold(text)
    return any(part in folded for part in ("ITEM", "QUANTITY", "UNIT", "REFERENCE", "VEHICLE", "DOCUMENT", "REGISTER", "DATE"))


def _squash(value):
    return re.sub(r"\s+", " ", (value or "").replace("\u00a0", " ")).strip()


def _windows_fields(path):
    recognized = recognize_image(path)
    fields = parse_slip_lines(recognized.get("lines") or [])
    fields["engine"] = (recognized.get("lang") or "")[:40]
    return fields


def recognize_image(path):
    import json
    import subprocess

    script = Path(__file__).resolve().parent / "ocr_win.ps1"
    if os.name != "nt" or not script.is_file():
        raise RuntimeError("เครื่องนี้ยังอ่านตัวอักษรจากภาพไม่ได้")
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Path", str(path)],
        capture_output=True,
        timeout=45,
    )
    raw = _decode(completed.stdout)
    start = raw.find("{")
    end = raw.rfind("}")
    if completed.returncode != 0 or start < 0 or end < start:
        detail = _decode(completed.stderr).strip()[-240:]
        raise RuntimeError(detail or "อ่านภาพไม่ได้")
    payload = json.loads(raw[start : end + 1])
    if isinstance(payload, dict):
        return payload
    raise RuntimeError("ผลอ่านภาพไม่ถูกต้อง")


def parse_slip_lines(lines):
    fields = _blank()
    cleaned = [_squash(line) for line in lines]
    cleaned = [line for line in cleaned if line]
    for line in cleaned:
        if not fields["do_number"]:
            fields["do_number"] = _as_do(line)
        if fields["doc_date"] is None:
            fields["doc_date"] = _as_date(line)
        if not fields["quantity"]:
            if _fold(line) in {"QUANTITY", "QTY"}:
                continue
        reference = _as_reference(line)
        if reference and not fields["reference_no"]:
            fields["reference_no"] = reference
    return fields


def _decode(blob):
    if not blob:
        return ""
    if blob.startswith(b"\xff\xfe") or blob.startswith(b"\xfe\xff"):
        return blob.decode("utf-16", errors="replace")
    return blob.decode("utf-8", errors="replace")
