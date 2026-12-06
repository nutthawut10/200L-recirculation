"""Import, stock-card math, and the issue finder.

Balance at a customer:
    opening + sent − empty drums returned − full drums rejected − damaged empty drums

Empty drums that are broken or dirty are tracked separately from good returned drums.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import case, func, or_, text
from sqlalchemy.orm import selectinload

from config import ROOT
from models import (
    DeliveryLine,
    AuditLog,
    Notification,
    CustomerBranch,
    OpeningBalance,
    OpeningBatch,
    OpeningLine,
    User,
    PeriodLock,
    SheetImage,
    Ticket,
    TicketEvent,
    TicketPhoto,
    ReadMismatch,
    SlaSetting,
    RouteBand,
    UploadBatch,
    WorkbookSheet,
    now,
)
from parser import parse_workbook

STATIC = Path(ROOT) / "static"
STORAGE = Path(ROOT) / "storage" / "originals"
OPENING_DIR = Path(ROOT) / "storage" / "openings"
GUIDE_DIR = STATIC / "guide"

STEPS = [
    (1, "ดึงแผน Pack Oil", "ฝ่ายขาย"),
    (2, "ออกตั๋วอัตโนมัติ", "ระบบ"),
    (3, "คลังตรวจจำนวน", "SC"),
    (4, "พขร.ที่คลังลูกค้า", "พขร."),
    (5, "ลูกค้าตรวจรับ", "ลูกค้า"),
    (6, "คลังรับคืน", "SC"),
    (7, "แจ้งฝ่ายขาย", "ฝ่ายขาย"),
    (8, "แจ้งลูกค้า", "ลูกค้า"),
]
STEP_LABEL = {number: label for number, label, _role in STEPS}
STEP_ROLE = {number: role for number, _label, role in STEPS}

DRUM_LABEL = {
    "oil_200l": "ถังน้ำมัน 200 ลิตร",
    "lecithin_200": "ถังเลซิติน 200 กก.",
    "lecithin_20": "ถังเลซิติน 20 กก.",
    "other_drum": "ถังอื่น",
    "none": "สินค้าอื่น",
    "recirc": "ถังหมุนเวียน",
}

SHIP_LABEL = {
    "ส่งให้": "จัดส่งให้ลูกค้า",
    "ลูกค้ารับเอง": "ลูกค้ารับเอง",
}

ACTION_LABEL = {
    "import": "นำเข้า",
    "accept": "ยืนยัน",
    "reject": "ส่งกลับ",
    "save": "บันทึก",
    "correct": "แก้จำนวน",
    "refresh": "อัปเดตจากไฟล์",
    "plan": "บันทึกแผนส่ง",
    "branch": "แก้สาขา",
    "recall": "ดึงกลับฝ่ายขาย",
    "dispatch": "เปลี่ยนสถานะการส่ง",
    "ack": "รับทราบปิดงาน",
}

DISPATCH_LABEL = {
    "send": "ส่งตามแผน",
    "hold": "ระงับ",
    "skip": "ไม่ส่งวันนี้",
}

GUIDE_FILES = [
    (0, 0, "swimlane.jpg"),
    (0, 2, "delivery-note.png"),
    (2, 0, "fr-scd-020.jpg"),
    (2, 1, "stock-card.jpg"),
    (2, 2, "ship-to.png"),
]


def D(value, default=None):
    if value is None or value == "":
        return default
    return Decimal(str(value))


def thai_day(value):
    if not value:
        return "—"
    months = ["", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
    return f"{value.day} {months[value.month]} {value.year + 543}"


def qty_text(value):
    if value is None:
        return "—"
    number = Decimal(str(value))
    if number == number.to_integral_value():
        return f"{int(number):,}"
    return f"{number:,.2f}"


def ship_label(value):
    if not value:
        return "—"
    return SHIP_LABEL.get(value, value)


def line_natural_key(line):
    day = line.delivery_date.isoformat() if line.delivery_date else ""
    party = line.bp_code or (line.customer_name or "")[:40]
    if line.order_doc:
        parts = [line.order_doc, str(line.order_line or ""), day, line.item_code or "", party]
    else:
        parts = ["row", party, line.item_code or "", day, str(line.qty or ""), line.quotation or "", str(line.excel_row or "")]
    return "|".join(parts)[:180]


OUTSIDE_REASONS = (
    ("kg20", "ถัง 20 กิโลกรัม"),
    ("sub", "ถังทดแทน"),
    ("code", "รหัส 520069"),
    ("other", "ไม่นับถัง"),
)


def outside_reason(line):
    """Why this imported row stays off the drum card."""
    name = line.item_name or ""
    code = (line.item_code or "").strip()
    if code == "520069" or "520069" in name:
        return "code"
    if "ทดแทน" in name:
        return "sub"
    if line.drum_class == "lecithin_20":
        return "kg20"
    return "other"


def line_is_outside(line):
    if line.is_recirc:
        return False
    name = line.item_name or ""
    code = (line.item_code or "").strip()
    if code == "520069" or "520069" in name or "ทดแทน" in name:
        return True
    return line.drum_class in {"lecithin_20", "other_drum"}


def promote_outside_line(db, line, actor, role):
    """Treat one excluded plan row as a 200 L drum and open its ticket."""
    if line.is_recirc:
        raise ValueError("แถวนี้นับเป็นถังแล้ว")
    if not line_is_outside(line):
        raise ValueError("แถวนี้ไม่ได้อยู่ในรายการไม่นับถัง")
    batch = db.get(UploadBatch, line.batch_id) if line.batch_id else None
    if batch is None:
        raise ValueError("ไม่พบรอบไฟล์ของแถวนี้")
    line.is_recirc = True
    if line.drum_class in {None, "", "none", "lecithin_20", "other_drum"}:
        line.drum_class = "oil_200l"
    db.flush()
    key = line_natural_key(line)
    ticket = db.query(Ticket).filter(Ticket.natural_key == key).one_or_none()
    created = ticket is None
    if created:
        ticket = Ticket(
            natural_key=key,
            ticket_no=f"TMP-{batch.id}-{line.id}",
            step=1,
            status="open",
            sent_qty=line.qty or 0,
            excel_sent_qty=line.qty or 0,
            reject_product_qty=0,
            reject_empty_qty=0,
        )
        _copy_line(ticket, line, batch, overwrite_sent=True)
        db.add(ticket)
        db.flush()
        day = (line.delivery_date or date.today()).strftime("%y%m%d")
        ticket.ticket_no = f"DR-{day}-{ticket.id:04d}"
        db.add(
            TicketEvent(
                ticket_id=ticket.id,
                step=1,
                action="import",
                role=(role or "ระบบ")[:40],
                actor_name=(actor or "ให้นับถัง")[:120],
                note=f"ให้นับถังจากไฟล์แผน แถว {line.excel_row or ''}".strip(),
            )
        )
    else:
        overwrite = (not ticket.sent_adjusted) and ticket.step <= 2
        _copy_line(ticket, line, batch, overwrite_sent=overwrite)
        ticket.excel_sent_qty = line.qty
        ticket.updated_at = now()
    batch.drum_count = (
        db.query(DeliveryLine)
        .filter(DeliveryLine.batch_id == batch.id, DeliveryLine.is_recirc.is_(True))
        .count()
    )
    return ticket, created


def outside_lines_query(db, batch_id="", why=""):
    """Plan rows that stay off the drum card, optionally one round and one reason."""
    query = db.query(DeliveryLine).filter(DeliveryLine.is_recirc.is_(False)).filter(
        or_(
            DeliveryLine.drum_class.in_(["lecithin_20", "other_drum"]),
            DeliveryLine.item_code == "520069",
            DeliveryLine.item_name.like("%ทดแทน%"),
            DeliveryLine.item_name.like("%520069%"),
        )
    )
    if str(batch_id).isdigit():
        query = query.filter(DeliveryLine.batch_id == int(batch_id))
    if why == "code":
        query = query.filter(
            or_(DeliveryLine.item_code == "520069", DeliveryLine.item_name.like("%520069%"))
        )
    elif why == "sub":
        query = query.filter(
            DeliveryLine.item_name.like("%ทดแทน%"),
            or_(DeliveryLine.item_code.is_(None), DeliveryLine.item_code != "520069"),
            or_(DeliveryLine.item_name.is_(None), ~DeliveryLine.item_name.like("%520069%")),
        )
    elif why == "kg20":
        query = query.filter(
            DeliveryLine.drum_class == "lecithin_20",
            or_(DeliveryLine.item_code.is_(None), DeliveryLine.item_code != "520069"),
            or_(DeliveryLine.item_name.is_(None), ~DeliveryLine.item_name.like("%520069%")),
            or_(DeliveryLine.item_name.is_(None), ~DeliveryLine.item_name.like("%ทดแทน%")),
        )
    elif why == "other":
        query = query.filter(
            or_(DeliveryLine.drum_class.is_(None), DeliveryLine.drum_class != "lecithin_20"),
            or_(DeliveryLine.item_code.is_(None), DeliveryLine.item_code != "520069"),
            or_(DeliveryLine.item_name.is_(None), ~DeliveryLine.item_name.like("%520069%")),
            or_(DeliveryLine.item_name.is_(None), ~DeliveryLine.item_name.like("%ทดแทน%")),
        )
    return query.order_by(DeliveryLine.delivery_date.desc(), DeliveryLine.id.desc())


def admin_update_ticket(db, ticket, form, actor_name="ผู้ดูแล"):
    """Full master override for admin on any ticket transaction."""
    changes = []

    def _track(label, old_val, new_val):
        old_s = "—" if old_val in (None, "") else str(old_val)
        new_s = "—" if new_val in (None, "") else str(new_val)
        if old_s != new_s:
            changes.append(f"{label}: {old_s} → {new_s}")

    if "step" in form and str(form.get("step") or "").strip().isdigit():
        new_step = int(form.get("step"))
        if new_step in dict((n, l) for n, l, _r in STEPS):
            _track("ขั้น", ticket.step, new_step)
            ticket.step = new_step

    if "status" in form:
        new_status = (form.get("status") or "").strip()
        if new_status in {"open", "exception", "closed"}:
            _track("สถานะ", ticket.status, new_status)
            ticket.status = new_status
    elif ticket.step >= 8:
        ticket.status = "closed"

    if "dispatch" in form:
        new_disp = (form.get("dispatch") or "").strip()
        if new_disp in DISPATCH_LABEL:
            _track("การส่ง", ticket.dispatch, new_disp)
            ticket.dispatch = new_disp

    if "delivery_date" in form:
        raw_d = (form.get("delivery_date") or "").strip()
        if raw_d:
            try:
                new_d = datetime.strptime(raw_d, "%Y-%m-%d").date()
            except ValueError:
                return "รูปแบบวันที่ส่งไม่ถูกต้อง", []
            _track("วันส่ง", ticket.delivery_date, new_d)
            ticket.delivery_date = new_d

    for form_key, attr, label, max_len in (
        ("delivery_time", "delivery_time", "เวลาส่ง", 8),
        ("bp_code", "bp_code", "รหัส BP", 40),
        ("customer_name", "customer_name", "ชื่อลูกค้า", 255),
        ("province", "province", "จังหวัด", 80),
        ("order_raw", "order_raw", "เลขที่สั่ง", 120),
        ("item_name", "item_name", "สินค้า", 255),
        ("plate", "plate", "ทะเบียน", 40),
        ("do_number", "do_number", "เลข DO", 40),
        ("driver_phone", "driver_phone", "เบอร์พขร.", 40),
        ("warehouse_name", "warehouse_name", "ผู้บันทึกคลัง", 120),
        ("supervisor_name", "supervisor_name", "หัวหน้าคลัง", 120),
        ("driver_name", "driver_name", "ชื่อพขร.", 120),
        ("customer_signer", "customer_signer", "ผู้ตรวจรับลูกค้า", 120),
        ("ship_note", "ship_note", "หมายเหตุ ERP", 500),
        ("remark", "remark", "หมายเหตุพขร.", 2000),
        ("reject_product_note", "reject_product_note", "หมายเหตุตีคืนเต็มถัง", 2000),
        ("reject_empty_note", "reject_empty_note", "หมายเหตุถังเสีย", 2000),
    ):
        if form_key not in form:
            continue
        val = (form.get(form_key) or "").strip()
        val = val[:max_len] if val else None
        old_val = getattr(ticket, attr)
        if (old_val or None) != val:
            _track(label, old_val, val)
            setattr(ticket, attr, val)

    if "admin_note" in form:
        branch_text = " ".join((form.get("admin_note") or "").split())[:120]
        if branch_text != (ticket.admin_note or ""):
            _track("สาขา", ticket.admin_note, branch_text or None)
            ticket.admin_note = branch_text or None
            if branch_text and ticket.bp_code:
                br = ensure_branch(db, ticket.bp_code, branch_text, actor_name)
                ticket.branch_id = br.id if br else None
            elif not branch_text:
                ticket.branch_id = None

    for form_key, attr, label, allow_none in (
        ("sent_qty", "sent_qty", "ส่ง", False),
        ("excel_sent_qty", "excel_sent_qty", "ส่งตามแผน", False),
        ("returned_qty", "returned_qty", "รับคืน", True),
        ("reject_product_qty", "reject_product_qty", "ตีคืนเต็มถัง", False),
        ("reject_empty_qty", "reject_empty_qty", "ถังเสีย", False),
    ):
        if form_key not in form:
            continue
        raw = (form.get(form_key) or "").strip()
        if raw == "":
            if allow_none:
                if getattr(ticket, attr) is not None:
                    _track(label, qty_text(getattr(ticket, attr)), "ว่าง")
                    setattr(ticket, attr, None)
            continue
        try:
            num_val = Decimal(raw)
        except InvalidOperation:
            return f"ช่อง {label} ต้องเป็นตัวเลข", []
        if not num_val.is_finite() or num_val < 0:
            return f"ช่อง {label} ต้องไม่ติดลบ", []
        old_num = getattr(ticket, attr)
        if old_num is None or D(old_num) != num_val:
            _track(label, qty_text(old_num) if old_num is not None else "ว่าง", qty_text(num_val))
            setattr(ticket, attr, num_val)

    if D(ticket.sent_qty) != D(ticket.excel_sent_qty):
        ticket.sent_adjusted = True

    ticket.updated_at = now()
    sync_ticket_mismatches(db, ticket)
    reason = (form.get("reason") or form.get("note") or "").strip()
    summary = " · ".join(changes) if changes else "บันทึกข้อมูลโดยผู้ดูแล"
    event_note = f"{reason} ({summary})" if reason else summary
    if changes or reason:
        db.add(_event(ticket, "correct", "ผู้ดูแล", actor_name, event_note[:1000]))
    return None, changes


def admin_update_event(db, event, form):
    """Edit a TicketEvent timestamp, actor, role, or note and recompute duration."""
    if "actor_name" in form:
        event.actor_name = (form.get("actor_name") or "").strip()[:120] or None
    if "role" in form:
        event.role = (form.get("role") or "").strip()[:40] or None
    if "action" in form:
        act = (form.get("action") or "").strip()[:20]
        if act in ACTION_LABEL:
            event.action = act
    if "note" in form:
        event.note = (form.get("note") or "").strip()[:2000] or None
    if "created_at" in form:
        raw_dt = (form.get("created_at") or "").strip()
        if raw_dt:
            try:
                event.created_at = datetime.fromisoformat(raw_dt)
            except ValueError:
                return "รูปแบบวันเวลาไม่ถูกต้อง"
    if "started_at" in form:
        raw_st = (form.get("started_at") or "").strip()
        if raw_st:
            try:
                event.started_at = datetime.fromisoformat(raw_st)
            except ValueError:
                return "รูปแบบเวลาเริ่มไม่ถูกต้อง"
        else:
            event.started_at = None
    if event.started_at and event.created_at:
        event.duration_sec = max(int((event.created_at - event.started_at).total_seconds()), 0)
    return None


def admin_update_opening(db, row, form):
    """Edit an OpeningBalance record and recompute variance."""
    raw_d = (form.get("as_of_date") or "").strip()
    if raw_d:
        try:
            row.as_of_date = datetime.strptime(raw_d, "%Y-%m-%d").date()
        except ValueError:
            return "รูปแบบวันที่ไม่ถูกต้อง"
    raw_q = (form.get("qty") or "").strip()
    if raw_q != "":
        try:
            val = Decimal(raw_q)
        except InvalidOperation:
            return "กรอกจำนวนเป็นตัวเลข"
        if not val.is_finite() or val < 0:
            return "ยอดยกมาต้องไม่ติดลบ"
        row.qty = val
    if "customer_name" in form:
        row.customer_name = (form.get("customer_name") or "").strip()[:255] or row.customer_name
    if "created_by" in form:
        row.created_by = (form.get("created_by") or "").strip()[:120] or None
    if "note" in form:
        row.note = (form.get("note") or "").strip()[:1000] or None
    system_qty = balance_before(db, row.bp_code, row.as_of_date)
    row.system_qty_before = system_qty
    row.variance = None if system_qty is None else D(row.qty) - system_qty
    return None


def admin_update_lock(db, lock, form):
    raw_d = (form.get("through_date") or "").strip()
    if raw_d:
        try:
            lock.through_date = datetime.strptime(raw_d, "%Y-%m-%d").date()
        except ValueError:
            return "รูปแบบวันที่ไม่ถูกต้อง"
    if "locked_by" in form:
        locked_by = (form.get("locked_by") or "").strip()[:120]
        if not locked_by:
            return "กรอกชื่อผู้ปิดงวด"
        lock.locked_by = locked_by
    if "note" in form:
        note = (form.get("note") or "").strip()[:1000]
        if len(note) < 4:
            return "ระบุเหตุผลอย่างน้อย 4 ตัวอักษร"
        lock.note = note
    return None


def admin_update_line(db, line, form):
    raw_d = (form.get("delivery_date") or "").strip()
    if raw_d:
        try:
            line.delivery_date = datetime.strptime(raw_d, "%Y-%m-%d").date()
        except ValueError:
            return "รูปแบบวันที่ไม่ถูกต้อง"
    raw_q = (form.get("qty") or "").strip()
    if raw_q != "":
        try:
            val = Decimal(raw_q)
        except InvalidOperation:
            return "กรอกจำนวนเป็นตัวเลข"
        if not val.is_finite() or val < 0:
            return "จำนวนต้องไม่ติดลบ"
        line.qty = val
    for key, attr, length in (
        ("bp_code", "bp_code", 40),
        ("customer_name", "customer_name", 255),
        ("item_name", "item_name", 255),
        ("province", "province", 80),
        ("order_raw", "order_raw", 120),
        ("ship_note", "ship_note", 500),
    ):
        if key in form:
            v = (form.get(key) or "").strip()[:length]
            setattr(line, attr, v or None)
    if "is_recirc" in form:
        line.is_recirc = form.get("is_recirc") in {"1", "true", "yes", "on"}
    return None



def drums_left(ticket):
    """Drums that stayed at the customer on this trip. None when return is blank."""
    if ticket.returned_qty is None:
        return None
    sent = D(ticket.sent_qty, Decimal("0"))
    returned = D(ticket.returned_qty, Decimal("0"))
    rejected = D(ticket.reject_product_qty, Decimal("0"))
    damaged = D(ticket.reject_empty_qty, Decimal("0"))
    return sent - returned - rejected - damaged


def ensure_guide_images():
    if (GUIDE_DIR / "stock-card.jpg").exists() and (GUIDE_DIR / "swimlane.jpg").exists():
        return
    source = Path(ROOT) / "excel" / "improve process Drum 200 L.xlsx"
    if not source.exists():
        return
    parsed = parse_workbook(source)
    GUIDE_DIR.mkdir(parents=True, exist_ok=True)
    for sheet in parsed["sheets"]:
        for index, image in enumerate(sheet["images"]):
            for sheet_index, image_index, name in GUIDE_FILES:
                if sheet["index"] == sheet_index and index == image_index and image["ext"] != "bin":
                    (GUIDE_DIR / name).write_bytes(image["data"])


def seed_samples(db):
    locked = db.execute(text("SELECT GET_LOCK('drum200l_seed', 30)")).scalar()
    if int(locked or 0) != 1:
        return
    try:
        if db.query(UploadBatch).count():
            return
        folder = Path(ROOT) / "excel" / "raw data"
        for path in sorted(folder.glob("*.xlsx")):
            ingest_file(db, path.read_bytes(), path.name, is_sample=True, uploaded_by="ระบบ")
        db.commit()
    finally:
        db.execute(text("SELECT RELEASE_LOCK('drum200l_seed')"))


def compare_sheet(db, batch, grid):
    """Mark each Excel row against the stored lines and drum tickets."""
    lines = (
        db.query(DeliveryLine)
        .filter(DeliveryLine.batch_id == batch.id, DeliveryLine.sheet_name == grid["name"])
        .all()
    )
    by_row = defaultdict(list)
    for line in lines:
        by_row[line.excel_row].append(line)
    tickets = {}
    line_ids = [line.id for line in lines]
    if line_ids:
        for ticket in db.query(Ticket).filter(Ticket.line_id.in_(line_ids)).all():
            tickets[ticket.line_id] = ticket
    issues = []
    file_qty = Decimal("0")
    ticket_qty = Decimal("0")
    drums = 0
    for row in grid["rows"]:
        group = by_row.get(row["number"]) or []
        if group:
            _mark_imported(row, group, tickets, issues)
            for line in group:
                if not line.is_recirc:
                    continue
                drums += 1
                file_qty += D(line.qty, Decimal("0"))
                ticket = tickets.get(line.id)
                if ticket is not None:
                    ticket_qty += D(ticket.excel_sent_qty, Decimal("0"))
            continue
        kind, note = _unused_reason(row)
        row["mark"] = kind
        row["note"] = note
        row["href"] = None
    seen = {row["number"] for row in grid["rows"]}
    for number in sorted(set(by_row) - seen):
        issues.append(f"แถว {number} อยู่ในระบบ แต่ไม่มีในตารางไฟล์")
    return {
        "issues": issues,
        "file_qty": file_qty,
        "ticket_qty": ticket_qty,
        "drums": drums,
        "lines": len(lines),
        "skipped": sum(1 for row in grid["rows"] if row.get("mark") == "skip"),
    }


def _mark_imported(row, lines, tickets, issues):
    notes = []
    mark = "other"
    href = None
    bad = False
    warn = False
    for line in lines:
        if not line.is_recirc:
            notes.append(f"{_short_customer(line)} · {qty_text(line.qty)}")
            continue
        mark = "recirc"
        ticket = tickets.get(line.id)
        qty = qty_text(line.qty)
        if ticket is None:
            bad = True
            notes.append(f"ไม่มีตั๋ว {qty}")
            issues.append(f"แถว {row['number']} เป็นถังหมุนเวียนแต่ไม่มีตั๋ว")
            continue
        href = f"/tickets/{ticket.id}"
        file_qty = D(line.qty, Decimal("0"))
        if D(ticket.excel_sent_qty, Decimal("0")) != file_qty:
            bad = True
            notes.append(f"ไม่ตรง ไฟล์ {qty} ระบบ {qty_text(ticket.excel_sent_qty)}")
            issues.append(f"แถว {row['number']} จำนวนในไฟล์ {qty} แต่ระบบเก็บ {qty_text(ticket.excel_sent_qty)}")
        elif ticket.sent_adjusted and D(ticket.sent_qty, Decimal("0")) != file_qty:
            warn = True
            notes.append(f"แก้ในตั๋ว {ticket.ticket_no} เป็น {qty_text(ticket.sent_qty)}")
        elif (ticket.customer_name or "") != (line.customer_name or "") or (ticket.order_raw or "") != (line.order_raw or ""):
            bad = True
            notes.append(f"ไม่ตรง {ticket.ticket_no}")
            issues.append(f"แถว {row['number']} ชื่อลูกค้าหรือเลขที่สั่งไม่ตรงตั๋ว {ticket.ticket_no}")
        else:
            notes.append(f"ตรง {ticket.ticket_no}")
    if bad:
        mark = "bad"
    elif warn:
        mark = "warn"
    row["mark"] = mark
    row["note"] = " · ".join(notes)
    row["href"] = href


def _short_customer(line):
    name = (line.customer_name or "").strip()
    if not name:
        return "ไม่ระบุชื่อ"
    return name


def _unused_reason(row):
    texts = [cell["text"] for cell in row["cells"] if cell["text"]]
    plain = " ".join(
        cell["text"] for cell in row["cells"] if cell["text"] and not cell.get("formula")
    ).lower()
    compact = [text.replace(" ", "") for text in texts]
    if "unit :" in plain:
        return "section", "กลุ่มสินค้า"
    if "ลูกค้า" in compact and "จำนวน" in compact:
        return "head", "หัวตาราง"
    if row["hidden"]:
        return "skip", "ซ่อนในไฟล์"
    if any(cell.get("formula") for cell in row["cells"]):
        plain = [
            cell["text"]
            for cell in row["cells"]
            if cell["text"] and not cell.get("formula") and not cell["text"].startswith("=")
        ]
        if any(len(text) > 12 for text in plain):
            return "note", "หัวรายงาน"
        return "skip", "สูตรรวม"
    if not texts:
        return "blank", ""
    return "note", "ไม่นำเข้า"


def _clean_upload_name(original_name):
    name = Path(original_name or "").name.replace("\x00", "").strip()
    if not name or name in {".", ".."}:
        raise ValueError("ใส่ชื่อไฟล์")
    if len(name) > 255:
        raise ValueError("ชื่อไฟล์ยาวเกิน 255 ตัวอักษร")
    return name


def _read_upload(file_bytes, progress=None):
    if not file_bytes:
        raise ValueError("ไฟล์ว่าง")
    STORAGE.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(file_bytes).hexdigest()
    temp_path = STORAGE / f"tmp_{digest[:12]}_{os.urandom(3).hex()}.xlsx"
    temp_path.write_bytes(file_bytes)
    try:
        if progress:
            progress({"step": "read", "label": "กำลังเปิดไฟล์ Excel", "done": 0, "total": 0})
        parsed = parse_workbook(temp_path, progress=progress)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return parsed, digest, temp_path


def _store_workbook(batch, digest, temp_path):
    STORAGE.mkdir(parents=True, exist_ok=True)
    stored = STORAGE / f"{batch.id}_{digest[:8]}.xlsx"
    previous = STORAGE / batch.stored_name if batch.stored_name else None
    if not temp_path.exists():
        raise ValueError("ไม่พบไฟล์ชั่วคราว")
    if stored.exists() and stored.resolve() != temp_path.resolve():
        stored.unlink()
    shutil.move(str(temp_path), str(stored))
    batch.stored_name = stored.name
    batch.file_hash = digest
    if previous and previous.exists() and previous.resolve() != stored.resolve():
        previous.unlink()


def _clear_batch_content(db, batch):
    db.query(Ticket).filter(Ticket.batch_id == batch.id).update(
        {Ticket.line_id: None},
        synchronize_session="fetch",
    )
    db.query(SheetImage).filter(SheetImage.batch_id == batch.id).delete(synchronize_session=False)
    db.query(WorkbookSheet).filter(WorkbookSheet.batch_id == batch.id).delete(synchronize_session=False)
    db.query(DeliveryLine).filter(DeliveryLine.batch_id == batch.id).delete(synchronize_session=False)
    db.flush()


def _ticket_untouched(ticket):
    return (
        ticket.step <= 1
        and ticket.returned_qty is None
        and not ticket.sent_adjusted
        and not ticket.photos
        and all(event.action in {"import", "refresh"} for event in ticket.events)
    )


def _drop_tickets_missing_from_batch(db, batch, actor):
    keys = {line_natural_key(line) for line in batch.lines if line.is_recirc}
    removed = 0
    kept = 0
    tickets = db.query(Ticket).filter(Ticket.batch_id == batch.id).all()
    for ticket in tickets:
        if ticket.natural_key in keys:
            continue
        if _ticket_untouched(ticket):
            db.delete(ticket)
            removed += 1
            continue
        kept += 1
        db.add(
            TicketEvent(
                ticket_id=ticket.id,
                step=ticket.step,
                action="refresh",
                role="ระบบ",
                actor_name=(actor or "แก้ไฟล์")[:120],
                note=f"ไม่อยู่ในไฟล์ที่แก้ ({batch.original_name}) เที่ยวนี้มีคนทำแล้ว จึงยังไม่ลบ",
            )
        )
    return removed, kept


def _load_workbook_into_batch(db, batch, parsed, digest, actor=None, progress=None):
    batch.file_hash = digest
    _clear_batch_content(db, batch)
    image_dir = STATIC / "uploads" / f"batch_{batch.id}"
    backup = image_dir.with_name(image_dir.name + "_prev")
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    if image_dir.exists():
        image_dir.rename(backup)
    image_dir.mkdir(parents=True, exist_ok=True)
    try:
        return _fill_batch_rows(db, batch, parsed, digest, actor, image_dir, backup, progress)
    except Exception:
        if image_dir.exists():
            shutil.rmtree(image_dir, ignore_errors=True)
        if backup.exists():
            backup.rename(image_dir)
        raise


def _fill_batch_rows(db, batch, parsed, digest, actor, image_dir, backup, progress=None):
    for sheet in parsed["sheets"]:
        db.add(
            WorkbookSheet(
                batch_id=batch.id,
                name=sheet["name"][:120],
                sheet_index=sheet["index"],
                line_count=len(sheet["lines"]),
                text_preview=sheet["text_preview"],
            )
        )
        for index, image in enumerate(sheet["images"]):
            if image["ext"] == "bin":
                continue
            filename = f"{sheet['index']}_{index}.{image['ext']}"
            (image_dir / filename).write_bytes(image["data"])
            db.add(
                SheetImage(
                    batch_id=batch.id,
                    sheet_name=sheet["name"][:120],
                    rel_path=f"uploads/batch_{batch.id}/{filename}",
                    width=image.get("width"),
                    height=image.get("height"),
                )
            )

    line_total = len(parsed["lines"])
    if progress:
        progress({"step": "rows", "label": "บันทึกแถว", "done": 0, "total": line_total})
    for index, line in enumerate(parsed["lines"], start=1):
        db.add(
            DeliveryLine(
                batch_id=batch.id,
                sheet_name=(line["sheet_name"] or "")[:120],
                excel_row=line["excel_row"],
                section_title=(line["section_title"] or "")[:180] or None,
                unit=line["unit"],
                drum_class=line["drum_class"],
                is_recirc=line["is_recirc"],
                product_group=(line["product_group"] or "")[:180] or None,
                delivery_date=line["delivery_date"],
                delivery_time=line["delivery_time"],
                item_code=line["item_code"],
                item_name=(line["item_name"] or "")[:255] or None,
                bp_code=line["bp_code"],
                customer_name=(line["customer_name"] or "")[:255] or None,
                customer_raw=(line["customer_raw"] or "")[:500] or None,
                ship_note=(line["ship_note"] or "")[:500] or None,
                qty=line["qty"],
                ship_mode=line["ship_mode"],
                province=(line["province"] or "")[:80] or None,
                quotation=line["quotation"],
                order_raw=(line["order_raw"] or "")[:120] or None,
                order_doc=line["order_doc"],
                order_line=line["order_line"],
                customer_po=(line["customer_po"] or "")[:80] or None,
                erp_status=line["erp_status"],
                tms_status=line["tms_status"],
                flags=",".join(line["flags"])[:200],
            )
        )
        if progress and (index == line_total or index % 25 == 0):
            progress({"step": "rows", "label": "บันทึกแถว", "done": index, "total": line_total})
    db.flush()
    db.expire(batch, ["lines", "sheets", "images"])
    batch.report_from = parsed["report_from"]
    batch.report_to = parsed["report_to"]
    batch.sheet_count = len(parsed["sheets"])
    batch.line_count = len(parsed["lines"])
    batch.drum_count = sum(1 for line in parsed["lines"] if line["is_recirc"])
    created, refreshed = sync_tickets(db, batch, progress=progress)
    removed, kept = _drop_tickets_missing_from_batch(db, batch, actor)
    warnings = list(parsed["warnings"])
    previous = (
        db.query(UploadBatch)
        .filter(UploadBatch.file_hash == digest, UploadBatch.id != batch.id)
        .order_by(UploadBatch.id.desc())
        .first()
    )
    if previous:
        warnings.append(f"ไฟล์นี้ซ้ำกับรอบ #{previous.id} ระบบอัปเดตเที่ยวเดิม ไม่ได้สร้างเที่ยวซ้ำ")
    if batch.drum_count:
        warnings.insert(
            0,
            f"ถังหมุนเวียน {batch.drum_count} รายการ · เที่ยวใหม่ {created} · อัปเดต {refreshed}",
        )
    else:
        warnings.insert(0, "ไม่พบรายการถังหมุนเวียน ระบบเก็บแถวทั้งหมดของไฟล์ไว้แล้ว")
    if removed or kept:
        warnings.insert(1, f"รายการที่หายจากไฟล์ · ลบเที่ยวที่ยังไม่เริ่ม {removed} · คงเที่ยวที่ทำแล้ว {kept}")
    batch.warning_text = "\n".join(warnings)
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    return {"created": created, "refreshed": refreshed, "removed": removed, "kept": kept}


def ingest_file(db, file_bytes, original_name, is_sample=False, uploaded_by=None, progress=None):
    parsed, digest, temp_path = _read_upload(file_bytes, progress=progress)
    try:
        db.query(UploadBatch).update({UploadBatch.is_latest: False})
        batch = UploadBatch(
            original_name=_clean_upload_name(original_name),
            stored_name="pending",
            file_hash=digest,
            uploaded_at=now(),
            is_latest=True,
            is_sample=is_sample,
            uploaded_by=(uploaded_by or "")[:120] or None,
        )
        db.add(batch)
        db.flush()
        _load_workbook_into_batch(db, batch, parsed, digest, actor=uploaded_by, progress=progress)
        if progress:
            progress({"step": "store", "label": "เก็บไฟล์ต้นฉบับ", "done": 1, "total": 1})
        _store_workbook(batch, digest, temp_path)
        if progress:
            progress({"step": "commit", "label": "บันทึกลงฐานข้อมูล", "done": 1, "total": 1})
        return batch
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def revise_batch(db, batch, original_name, note, file_bytes=None, actor=None):
    """Rename a round, and replace its workbook when a new file is supplied."""
    name = _clean_upload_name(original_name)
    text = (note or "").strip()
    if len(text) > 2000:
        raise ValueError("หมายเหตุยาวเกิน 2,000 ตัวอักษร")
    batch.original_name = name
    batch.note = text or None
    batch.updated_at = now()
    batch.updated_by = (actor or "")[:120] or None
    stats = {"replaced": False, "created": 0, "refreshed": 0, "removed": 0, "kept": 0}
    if not file_bytes:
        return stats
    parsed, digest, temp_path = _read_upload(file_bytes)
    try:
        stats = _load_workbook_into_batch(db, batch, parsed, digest, actor=actor)
        _store_workbook(batch, digest, temp_path)
        stats["replaced"] = True
        return stats
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def sync_tickets(db, batch, progress=None):
    keys = [line_natural_key(line) for line in batch.lines if line.is_recirc]
    existing = {}
    for start in range(0, len(keys), 400):
        chunk = keys[start:start + 400]
        if not chunk:
            continue
        for ticket in db.query(Ticket).filter(Ticket.natural_key.in_(chunk)):
            existing[ticket.natural_key] = ticket
    created = 0
    refreshed = 0
    recirc_total = sum(1 for line in batch.lines if line.is_recirc)
    seen = 0
    if progress:
        progress({"step": "tickets", "label": "สร้างเที่ยว", "done": 0, "total": recirc_total})
    for line in batch.lines:
        if not line.is_recirc:
            continue
        seen += 1
        key = line_natural_key(line)
        ticket = existing.get(key)
        if ticket is None:
            ticket = Ticket(
                natural_key=key,
                ticket_no=f"TMP-{batch.id}-{line.id}",
                step=1,
                status="open",
                sent_qty=line.qty or 0,
                excel_sent_qty=line.qty or 0,
                reject_product_qty=0,
                reject_empty_qty=0,
            )
            _copy_line(ticket, line, batch, overwrite_sent=True)
            db.add(ticket)
            db.flush()
            day = (line.delivery_date or date.today()).strftime("%y%m%d")
            ticket.ticket_no = f"DR-{day}-{ticket.id:04d}"
            db.add(
                TicketEvent(
                    ticket_id=ticket.id,
                    step=2,
                    action="import",
                    role="ระบบ",
                    actor_name="นำเข้าไฟล์",
                    note=f"ออกตั๋วจากแผน Pack Oil {batch.original_name} แถว {line.excel_row}",
                )
            )
            existing[key] = ticket
            created += 1
            if progress and (seen == recirc_total or seen % 10 == 0):
                progress({"step": "tickets", "label": "สร้างเที่ยว", "done": seen, "total": recirc_total})
            continue

        previous = D(ticket.excel_sent_qty)
        incoming = D(line.qty)
        overwrite = (not ticket.sent_adjusted) and ticket.step <= 2
        _copy_line(ticket, line, batch, overwrite_sent=overwrite)
        ticket.excel_sent_qty = line.qty
        ticket.updated_at = now()
        if previous != incoming:
            db.add(
                TicketEvent(
                    ticket_id=ticket.id,
                    step=ticket.step,
                    action="refresh",
                    role="ระบบ",
                    actor_name="นำเข้าไฟล์",
                    note=f"จำนวนในแผนเปลี่ยนจาก {qty_text(previous)} เป็น {qty_text(incoming)}",
                )
            )
        refreshed += 1
        if progress and (seen == recirc_total or seen % 10 == 0):
            progress({"step": "tickets", "label": "สร้างเที่ยว", "done": seen, "total": recirc_total})
    return created, refreshed


def _copy_line(ticket, line, batch, overwrite_sent):
    ticket.batch_id = batch.id
    ticket.line_id = line.id
    ticket.bp_code = line.bp_code or f"name:{(line.customer_name or 'unknown')[:24]}"
    ticket.customer_name = line.customer_name
    ticket.ship_note = line.ship_note
    ticket.province = line.province
    ticket.delivery_date = line.delivery_date
    ticket.delivery_time = line.delivery_time
    ticket.item_code = line.item_code
    ticket.item_name = line.item_name
    ticket.drum_class = line.drum_class
    ticket.product_group = line.product_group
    ticket.section_title = line.section_title
    ticket.quotation = line.quotation
    ticket.order_doc = line.order_doc
    ticket.order_line = line.order_line
    ticket.customer_po = line.customer_po
    ticket.order_raw = line.order_raw
    ticket.ship_mode = line.ship_mode
    ticket.erp_status = line.erp_status
    ticket.tms_status = line.tms_status
    ticket.excel_sent_qty = line.qty
    if overwrite_sent:
        ticket.sent_qty = line.qty or 0


def return_unreleased_to_sale(db):
    """Trips jumped to the warehouse queue at import. Sale still owns them until they send the plan on."""
    moved = 0
    for ticket in db.query(Ticket).filter(Ticket.step == 3).all():
        if ticket.returned_qty is not None or ticket.sent_adjusted or ticket.warehouse_name or ticket.driver_name or ticket.photos:
            continue
        if any(event.action not in {"import", "refresh"} for event in ticket.events):
            continue
        ticket.step = 1
        moved += 1
    return moved


def _unlink_photo(photo):
    path = (STATIC / photo.rel_path).resolve()
    root = STATIC.resolve()
    if not path.is_file() or root not in path.parents:
        return
    try:
        path.unlink()
    except OSError:
        return


def delete_batch(db, batch):
    """Remove the upload and every trip that came from it, including ones already worked."""
    tickets = (
        db.query(Ticket)
        .options(selectinload(Ticket.photos))
        .filter(Ticket.batch_id == batch.id)
        .all()
    )
    removed = 0
    for ticket in tickets:
        for photo in list(ticket.photos or []):
            _unlink_photo(photo)
        db.delete(ticket)
        removed += 1
    db.flush()
    image_dir = STATIC / "uploads" / f"batch_{batch.id}"
    if image_dir.exists():
        shutil.rmtree(image_dir, ignore_errors=True)
    stored = STORAGE / (batch.stored_name or "")
    if stored.is_file():
        stored.unlink()
    was_latest = batch.is_latest
    db.delete(batch)
    db.flush()
    if was_latest:
        newest = db.query(UploadBatch).order_by(UploadBatch.uploaded_at.desc(), UploadBatch.id.desc()).first()
        if newest:
            newest.is_latest = True
    return removed


def _opening_rank(row):
    source = getattr(row, "source", None) or "count"
    return (row.as_of_date, 0 if source == "excel" else 1, row.id or 0)


def trip_is_before_opening(opening, day):
    """A count is the start of that day. An imported report is the close of that day."""
    if not opening or not day:
        return False
    source = getattr(opening, "source", None) or "count"
    if source == "excel":
        return day <= opening.as_of_date
    return day < opening.as_of_date


def opening_map(db):
    grouped = defaultdict(list)
    rows = db.query(OpeningBalance).all()
    rows.sort(key=_opening_rank)
    for row in rows:
        grouped[row.bp_code].append(row)
    return grouped


def opening_on(grouped, bp_code, on_date):
    chosen = None
    for row in grouped.get(bp_code, []):
        if on_date is None or not trip_is_before_opening(row, on_date):
            chosen = row
    return chosen


def latest_opening(grouped, bp_code):
    rows = grouped.get(bp_code) or []
    return rows[-1] if rows else None


def filtered_tickets(db, filters):
    query = db.query(Ticket)
    drum = filters.get("drum") or "recirc"
    if drum in {"oil_200l", "lecithin_200"}:
        query = query.filter(Ticket.drum_class == drum)
    batch = filters.get("batch") or "all"
    if batch == "latest":
        latest = db.query(UploadBatch).filter_by(is_latest=True).first()
        if latest:
            query = query.filter(Ticket.batch_id == latest.id)
        else:
            query = query.filter(Ticket.id == -1)
    elif batch not in ("all", "", None):
        query = query.filter(Ticket.batch_id == int(batch))
    if filters.get("province"):
        query = query.filter(Ticket.province == filters["province"])
    if filters.get("bp"):
        query = query.filter(Ticket.bp_code == filters["bp"])
    if filters.get("family"):
        query = query.filter(Ticket.product_group == filters["family"])
    if filters.get("step"):
        query = query.filter(Ticket.step == int(filters["step"]))
    if filters.get("date_from"):
        query = query.filter(Ticket.delivery_date >= filters["date_from"])
    if filters.get("date_to"):
        query = query.filter(Ticket.delivery_date <= filters["date_to"])
    if filters.get("q"):
        like = f"%{filters['q'].strip()}%"
        query = query.filter(
            (Ticket.customer_name.like(like))
            | (Ticket.ticket_no.like(like))
            | (Ticket.order_doc.like(like))
            | (Ticket.order_raw.like(like))
            | (Ticket.bp_code.like(like))
            | (Ticket.customer_po.like(like))
            | (Ticket.plate.like(like))
            | (Ticket.admin_note.like(like))
            | (Ticket.item_name.like(like))
            | (Ticket.do_number.like(like))
        )
    spot = filters.get("spot") or ""
    if spot == "waiting":
        query = query.filter(Ticket.returned_qty.is_(None))
    elif spot == "still_out":
        query = query.filter(
            Ticket.returned_qty.isnot(None),
            (
                func.coalesce(Ticket.sent_qty, 0)
                - func.coalesce(Ticket.returned_qty, 0)
                - func.coalesce(Ticket.reject_product_qty, 0)
                - func.coalesce(Ticket.reject_empty_qty, 0)
            )
            > 0,
        )
    elif spot == "returned":
        query = query.filter(Ticket.returned_qty.isnot(None), Ticket.returned_qty > 0)
    elif spot == "reject":
        query = query.filter(func.coalesce(Ticket.reject_product_qty, 0) > 0)
    return query.order_by(Ticket.delivery_date.desc(), Ticket.id.desc())


def build_analytics(db, filters, tickets=None, openings=None):
    if tickets is None:
        tickets = filtered_tickets(db, filters).all()
    if openings is None:
        openings = opening_map(db)
    sent = sum((D(t.sent_qty, Decimal("0")) for t in tickets), Decimal("0"))
    returned = sum((D(t.returned_qty, Decimal("0")) for t in tickets if t.returned_qty is not None), Decimal("0"))
    full_reject = sum((D(t.reject_product_qty, Decimal("0")) for t in tickets), Decimal("0"))
    damaged = sum((D(t.reject_empty_qty, Decimal("0")) for t in tickets), Decimal("0"))
    waiting = sum((D(t.sent_qty, Decimal("0")) for t in tickets if t.returned_qty is None), Decimal("0"))
    waiting_due = sum(
        (D(t.sent_qty, Decimal("0")) for t in tickets if t.returned_qty is None and t.step >= 4 and t.dispatch == "send"),
        Decimal("0"),
    )
    still_out = sum((drums_left(t) or Decimal("0") for t in tickets if t.returned_qty is not None), Decimal("0"))
    customers = {t.bp_code for t in tickets if t.bp_code}
    ready = 0
    for ticket in tickets:
        has_opening = opening_on(openings, ticket.bp_code, ticket.delivery_date) is not None
        if has_opening and ticket.returned_qty is not None:
            ready += 1
    trust = round(100 * ready / len(tickets)) if tickets else 100

    by_date = defaultdict(lambda: {"sent": Decimal("0"), "returned": Decimal("0")})
    by_customer = {}
    by_province = defaultdict(lambda: {"sent": Decimal("0"), "returned": Decimal("0"), "still_out": Decimal("0"), "waiting": Decimal("0")})
    by_family = defaultdict(lambda: {"sent": Decimal("0"), "returned": Decimal("0"), "still_out": Decimal("0"), "waiting": Decimal("0")})
    funnel = {number: 0 for number, _label, _role in STEPS}
    flow_waiting = flow_at = flow_back = flow_reject = Decimal("0")

    def _parts(ticket):
        """Split one trip's sent drums into waiting, still at customer, returned, and full reject."""
        sent_qty = D(ticket.sent_qty, Decimal("0"))
        if ticket.returned_qty is None:
            return sent_qty, Decimal("0"), Decimal("0"), Decimal("0")
        back = D(ticket.returned_qty, Decimal("0"))
        reject = D(ticket.reject_product_qty, Decimal("0"))
        damaged = D(ticket.reject_empty_qty, Decimal("0"))
        left = sent_qty - back - reject - damaged
        if left >= 0:
            return Decimal("0"), left, back, reject
        room = sent_qty
        take_reject = min(reject, room)
        return Decimal("0"), Decimal("0"), room - take_reject, take_reject

    for ticket in tickets:
        day = ticket.delivery_date.isoformat() if ticket.delivery_date else "ไม่มีวันที่"
        sent_qty = D(ticket.sent_qty, Decimal("0"))
        by_date[day]["sent"] += sent_qty
        if ticket.returned_qty is not None:
            by_date[day]["returned"] += D(ticket.returned_qty, Decimal("0"))
        key = ticket.bp_code or "unknown"
        bucket = by_customer.setdefault(
            key,
            {
                "bp": key,
                "name": ticket.customer_name or "ไม่ระบุลูกค้า",
                "province": ticket.province or "",
                "trips": 0,
                "open_trips": 0,
                "sent": Decimal("0"),
                "returned": Decimal("0"),
                "still_out": Decimal("0"),
                "waiting": Decimal("0"),
            },
        )
        bucket["trips"] += 1
        if (ticket.step or 1) < 8:
            bucket["open_trips"] += 1
        if ticket.province and not bucket["province"]:
            bucket["province"] = ticket.province
        bucket["sent"] += sent_qty
        if ticket.returned_qty is None:
            bucket["waiting"] += sent_qty
        else:
            bucket["returned"] += D(ticket.returned_qty, Decimal("0"))
            bucket["still_out"] += drums_left(ticket) or Decimal("0")
        waiting_part, at_customer, back, reject = _parts(ticket)
        flow_waiting += waiting_part
        flow_at += at_customer
        flow_back += back
        flow_reject += reject
        for board in (
            by_province[ticket.province or "ไม่ระบุจังหวัด"],
            by_family[ticket.product_group or "ไม่ระบุกลุ่ม"],
        ):
            board["sent"] += sent_qty
            board["returned"] += back
            board["still_out"] += at_customer
            board["waiting"] += waiting_part
        funnel[ticket.step] = funnel.get(ticket.step, 0) + 1

    customer_rows = sorted(by_customer.values(), key=lambda row: (row["still_out"] + row["waiting"], row["sent"]), reverse=True)
    orders = []
    if filters.get("bp"):
        for ticket in tickets:
            sent_qty = D(ticket.sent_qty, 0)
            if ticket.returned_qty is None:
                returned_qty = Decimal("0")
                still_qty = Decimal("0")
                waiting_qty = sent_qty
            else:
                returned_qty = D(ticket.returned_qty, 0)
                still_qty = max(drums_left(ticket) or Decimal("0"), Decimal("0"))
                waiting_qty = Decimal("0")
            orders.append(
                {
                    "id": ticket.id,
                    "ticket_no": ticket.ticket_no,
                    "name": ticket.order_raw or ticket.order_doc or ticket.ticket_no,
                    "province": ticket.province or "",
                    "date_text": thai_day(ticket.delivery_date) if ticket.delivery_date else "",
                    "step": ticket.step or 1,
                    "step_label": STEP_LABEL.get(ticket.step, ""),
                    "sent": float(sent_qty),
                    "returned": float(returned_qty),
                    "still_out": float(still_qty),
                    "waiting": float(waiting_qty),
                }
            )

    def fnum(value):
        return float(value or 0)

    trend = [
        {"date": day, "sent": fnum(values["sent"]), "returned": fnum(values["returned"])}
        for day, values in sorted(by_date.items())
    ]
    return {
        "count": len(tickets),
        "kpis": {
            "sent": fnum(sent),
            "returned": fnum(returned),
            "still_out": fnum(still_out),
            "waiting": fnum(waiting),
            "waiting_due": fnum(waiting_due),
            "full_reject": fnum(full_reject),
            "damaged": fnum(damaged),
            "customers": len(customers),
            "open_tickets": sum(1 for t in tickets if t.step < 7),
            "trust": trust,
        },
        "trend": trend,
        "customers": [
            {
                "bp": row["bp"],
                "name": row["name"],
                "province": row.get("province") or "",
                "trips": int(row.get("trips") or 0),
                "open_trips": int(row.get("open_trips") or 0),
                "sent": fnum(row["sent"]),
                "returned": fnum(row["returned"]),
                "still_out": fnum(row["still_out"]),
                "waiting": fnum(row["waiting"]),
            }
            for row in customer_rows
        ],
        "provinces": [
            {
                "name": name,
                "sent": fnum(row["sent"]),
                "returned": fnum(row["returned"]),
                "still_out": fnum(row["still_out"]),
                "waiting": fnum(row["waiting"]),
            }
            for name, row in sorted(
                by_province.items(),
                key=lambda item: (item[1]["still_out"] + item[1]["waiting"], item[1]["sent"]),
                reverse=True,
            )
        ],
        "families": [
            {
                "name": name,
                "sent": fnum(row["sent"]),
                "returned": fnum(row["returned"]),
                "still_out": fnum(row["still_out"]),
                "waiting": fnum(row["waiting"]),
            }
            for name, row in sorted(
                by_family.items(),
                key=lambda item: (item[1]["still_out"] + item[1]["waiting"], item[1]["sent"]),
                reverse=True,
            )
        ],
        "funnel": [
            {"step": number, "label": label, "count": funnel.get(number, 0)}
            for number, label, _role in STEPS
        ],
        "orders": orders,
        "location": {
            "still_out": fnum(flow_at),
            "waiting": fnum(flow_waiting),
            "returned": fnum(flow_back),
            "full_reject": fnum(flow_reject),
            "sent": fnum(sent),
        },
    }


def build_insights(db, filters, tickets=None, openings=None):
    if tickets is None:
        tickets = filtered_tickets(db, filters).all()
    if openings is None:
        openings = opening_map(db)
    latest = db.query(UploadBatch).filter_by(is_latest=True).first()
    latest_keys = set()
    if latest:
        for line in latest.lines:
            if line.is_recirc:
                latest_keys.add(line_natural_key(line))

    groups = {
        "no_opening": _issue("high", "ยังไม่มียอดยกมา", "ยังไม่มีการนับถังจริงที่ลูกค้า จึงยังคำนวณยอดคงค้างทั้งใบไม่ได้"),
        "return_blank": _issue("high", "ยังไม่กรอกจำนวนรับคืน", "ถึงวันส่งแล้ว แต่ช่องถังเปล่าที่รับคืนยังว่าง ยอดคงค้างจะหยุดที่เที่ยวนี้"),
        "impossible": _issue("high", "ตัวเลขเป็นไปไม่ได้", "รับคืนมากกว่าถังที่มี หรือยอดติดลบ มักเกิดจากกรอกผิดช่องหรือยังไม่ใส่ยอดยกมา"),
        "damaged_blank": _issue("high", "กรอกถังเสีย แต่ยังไม่กรอกรับคืน", "มีจำนวนถังแตกหรือสกปรก แต่ยังไม่กรอกถังสมบูรณ์ที่รับคืน ถ้าไม่มีให้ใส่ 0"),
        "excel_diff": _issue("medium", "จำนวนส่งไม่ตรงไฟล์ Excel", "มีคนแก้จำนวนส่งหลังนำเข้าไฟล์ ให้คลังตรวจว่านับได้เท่าไร"),
        "exception": _issue("high", "มีการส่งกลับ", "เที่ยวนี้ถูกส่งกลับไปแก้จำนวน อ่านหมายเหตุแล้วตรวจนับใหม่"),
        "blocked_plan": _issue("medium", "สถานะในแผนส่งผิดปกติ", "แผนส่งระบุ Blocked หรือยังเป็น In Process"),
        "sale_hold": _issue("medium", "ฝ่ายขายระงับเที่ยวนี้", "ไม่ได้เอาออกจากไฟล์ ERP แต่ระบุในแอปว่าไม่ส่งหรือระงับ หน้างานจะไม่แสดงเที่ยวนี้"),
        "tms_new": _issue("low", "TMS ยังเป็น New", "ถึงวันส่งแล้วแต่สถานะ TMS ยังเป็น New ช่วงนี้ระบบอ่านจากไฟล์อย่างเดียว"),
        "at_customer": _issue("medium", "ถังอยู่ที่ลูกค้าเกิน 7 วัน", "กรอกจำนวนรับคืนแล้ว แต่ยังมีถังค้างที่บริษัทนี้"),
        "stuck": _issue("high", "เที่ยวเลยวันส่งแล้วยังไม่เดิน", "ค้างที่คลัง คนขับ หรือลูกค้า ให้เปิดเที่ยวนั้นทำขั้นที่ค้าง"),
        "collect": _issue("medium", "แผนระบุให้เก็บถังเปล่า", "หมายเหตุใน Excel บอกให้พนักงานขับรถนำถังเปล่ากลับ"),
        "fractional": _issue("medium", "จำนวนถังไม่เป็นจำนวนเต็ม", "ถัง 200 ลิตรควรเป็นจำนวนเต็ม เซลล์นี้อาจอ่านผิดคอลัมน์"),
        "variance": _issue("medium", "ยอดนับจริงไม่ตรงการ์ด", "ครั้งล่าสุดที่นับถังจริง ผลต่างจากยอดในการ์ด"),
        "no_plate": _issue("low", "ยังไม่กรอกทะเบียนรถ", "งานเลยขั้นพนักงานขับรถแล้ว แต่ยังไม่มีทะเบียน"),
        "dropped": _issue("medium", "รายการหายจากไฟล์ล่าสุด", "ออเดอร์นี้อยู่ในช่วงวันที่ของแผนล่าสุด แต่ไฟล์ใหม่ไม่มีรายการนี้แล้ว"),
        "reject_over": _issue("high", "ตีคืนเต็มถังมากกว่าที่ส่ง", "จำนวนตีคืนเต็มถังเกินจำนวนที่ส่งไป ยอดคงค้างจะติดลบหรือผิด"),
        "damaged_over": _issue("high", "รับคืนรวมตีคืนเกินจำนวนที่ส่ง", "ถังสมบูรณ์ ตีคืนเต็มถัง และถังเสียเป็นคนละกอง ถ้ารวมกันมากกว่าจำนวนที่ส่ง ยอดคงค้างของเที่ยวนี้จะติดลบ"),
        "no_bp": _issue("high", "ไม่มีรหัสลูกค้า", "ไฟล์ไม่มีรหัส BP เที่ยวนี้จึงผูกการ์ดถังไม่ได้"),
        "zero_sent": _issue("medium", "จำนวนส่งเป็นศูนย์", "ทั้งในไฟล์และในเที่ยวนี้ส่ง 0 ใบ ตรวจว่าแถวนี้ควรนับเป็นถังหรือไม่"),
        "early_out": _issue("medium", "ออกจากคลังก่อนวันในแผน", "วันส่งยังไม่ถึง แต่เที่ยวนี้เลยขั้นคลังแล้ว"),
        "return_fraction": _issue("medium", "จำนวนรับคืนไม่เป็นจำนวนเต็ม", "ถัง 200 ลิตรที่รับคืนควรเป็นจำนวนเต็ม อาจกรอกผิดหน่วย"),
        "name_split": _issue("medium", "รหัสลูกค้าเดียวกันแต่คนละชื่อ", "รหัส BP นี้มีมากกว่าหนึ่งชื่อในแผน ยอดอาจไปรวมการ์ดผิดบริษัท"),
    }

    today = date.today()
    seen_opening = set()
    seen_variance = set()
    names_by_bp = defaultdict(set)
    for ticket in tickets:
        label = f"{ticket.customer_name or 'ไม่ระบุลูกค้า'} · {ticket.ticket_no}"
        href = f"/tickets/{ticket.id}"
        meta = f"ส่ง {qty_text(ticket.sent_qty)} · {ticket.delivery_date or 'ไม่มีวันที่'}"
        opening = opening_on(openings, ticket.bp_code, ticket.delivery_date)
        if ticket.bp_code not in seen_opening and latest_opening(openings, ticket.bp_code) is None:
            seen_opening.add(ticket.bp_code)
            groups["no_opening"]["items"].append(
                {"label": ticket.customer_name or ticket.bp_code, "href": f"/stock/{ticket.bp_code}", "meta": "ยังไม่นับยอดยกมา"}
            )
        if (
            ticket.returned_qty is None
            and ticket.dispatch == "send"
            and ticket.delivery_date
            and ticket.delivery_date <= today
            and (ticket.step >= 5 or (ticket.step == 4 and ticket.delivery_date < today))
        ):
            groups["return_blank"]["items"].append({"label": label, "href": href, "meta": meta})
        left = drums_left(ticket)
        balance = _balance_after(ticket, openings)
        if balance is not None and balance < 0:
            groups["impossible"]["items"].append(
                {"label": label, "href": href, "meta": f"ยอดจะติดลบที่ {qty_text(balance)}"}
            )
        elif left is not None and left < 0 and opening is None:
            groups["impossible"]["items"].append(
                {"label": label, "href": href, "meta": f"รับคืน {qty_text(ticket.returned_qty)} จากที่ส่ง {qty_text(ticket.sent_qty)} และยังไม่มียอดยกมา"}
            )
        damaged = D(ticket.reject_empty_qty, Decimal("0"))
        if damaged > 0 and ticket.returned_qty is None:
            groups["damaged_blank"]["items"].append(
                {"label": label, "href": href, "meta": f"ถังเสีย {qty_text(damaged)}"}
            )
        if D(ticket.sent_qty) != D(ticket.excel_sent_qty) and (ticket.sent_adjusted or ticket.step >= 3):
            groups["excel_diff"]["items"].append(
                {
                    "label": label,
                    "href": href,
                    "meta": f"ในไฟล์ {qty_text(ticket.excel_sent_qty)} · นับได้ {qty_text(ticket.sent_qty)}",
                }
            )
        if ticket.status == "exception":
            groups["exception"]["items"].append({"label": label, "href": href, "meta": STEP_LABEL.get(ticket.step, "")})
        if (ticket.erp_status or "").lower() in {"blocked", "block"}:
            groups["blocked_plan"]["items"].append({"label": label, "href": href, "meta": ticket.erp_status})
        elif (ticket.erp_status or "").lower() == "in process":
            groups["blocked_plan"]["items"].append({"label": label, "href": href, "meta": "กำลังดำเนินการ"})
        if (ticket.tms_status or "").lower() == "new" and ticket.delivery_date and ticket.delivery_date <= today:
            groups["tms_new"]["items"].append({"label": label, "href": href, "meta": "สถานะยังเป็น New"})
        age_days = (today - ticket.delivery_date).days if ticket.delivery_date else None
        if left is not None and left > 0 and age_days is not None and age_days > 7:
            groups["at_customer"]["items"].append(
                {"label": label, "href": href, "meta": f"ค้าง {qty_text(left)} ใบ · {age_days} วัน"}
            )
        if ticket.step in {3, 4, 5, 6} and age_days is not None and age_days > 0 and ticket.dispatch == "send":
            groups["stuck"]["items"].append(
                {
                    "label": label,
                    "href": href,
                    "meta": f"{STEP_LABEL.get(ticket.step, '')} · เลยวันส่ง {age_days} วัน",
                }
            )
        sale_note = " ".join(part for part in (ticket.ship_note, ticket.admin_note) if part)
        if "เก็บถัง" in sale_note:
            groups["collect"]["items"].append({"label": label, "href": href, "meta": sale_note[:80]})
        if ticket.dispatch in {"hold", "skip"}:
            groups["sale_hold"]["items"].append(
                {"label": label, "href": href, "meta": DISPATCH_LABEL.get(ticket.dispatch, ticket.dispatch)}
            )
        if ticket.drum_class == "oil_200l" and ticket.sent_qty is not None and D(ticket.sent_qty) != D(ticket.sent_qty).to_integral_value():
            groups["fractional"]["items"].append({"label": label, "href": href, "meta": qty_text(ticket.sent_qty)})
        if ticket.step >= 5 and not (ticket.plate or "").strip():
            groups["no_plate"]["items"].append({"label": label, "href": href, "meta": "ไม่มีทะเบียน"})
        if (
            latest
            and latest.report_from
            and latest.report_to
            and ticket.delivery_date
            and latest.report_from <= ticket.delivery_date <= latest.report_to
            and ticket.natural_key not in latest_keys
        ):
            groups["dropped"]["items"].append({"label": label, "href": href, "meta": "ไม่อยู่ในไฟล์ล่าสุด"})
        full_reject = D(ticket.reject_product_qty, Decimal("0"))
        sent_now = D(ticket.sent_qty, Decimal("0"))
        if full_reject > sent_now:
            groups["reject_over"]["items"].append(
                {"label": label, "href": href, "meta": f"ตีคืน {qty_text(full_reject)} จากที่ส่ง {qty_text(sent_now)}"}
            )
        if ticket.returned_qty is not None and damaged + full_reject + D(ticket.returned_qty, Decimal("0")) > sent_now and sent_now > 0:
            groups["damaged_over"]["items"].append(
                {"label": label, "href": href, "meta": f"คืน {qty_text(ticket.returned_qty)} · ตีคืน {qty_text(full_reject)} · ถังเสีย {qty_text(damaged)} · ส่ง {qty_text(sent_now)}"}
            )
        bp = (ticket.bp_code or "").strip()
        if not bp or bp.startswith("name:"):
            groups["no_bp"]["items"].append({"label": label, "href": href, "meta": "ไม่มีรหัส BP"})
        elif (ticket.customer_name or "").strip():
            names_by_bp[bp].add(ticket.customer_name.strip())
        if ticket.dispatch == "send" and sent_now == 0 and D(ticket.excel_sent_qty, Decimal("0")) == 0:
            groups["zero_sent"]["items"].append({"label": label, "href": href, "meta": meta})
        if ticket.dispatch == "send" and ticket.delivery_date and ticket.delivery_date > today and ticket.step >= 4:
            groups["early_out"]["items"].append(
                {"label": label, "href": href, "meta": f"แผนส่ง {ticket.delivery_date} · {STEP_LABEL.get(ticket.step, '')}"}
            )
        if (
            ticket.drum_class == "oil_200l"
            and ticket.returned_qty is not None
            and D(ticket.returned_qty) != D(ticket.returned_qty).to_integral_value()
        ):
            groups["return_fraction"]["items"].append(
                {"label": label, "href": href, "meta": f"รับคืน {qty_text(ticket.returned_qty)}"}
            )

    for bp, names in names_by_bp.items():
        if len(names) < 2:
            continue
        shown = " · ".join(sorted(names)[:3])
        groups["name_split"]["items"].append(
            {"label": shown, "href": f"/stock/{bp}", "meta": bp}
        )

    for bp_code, rows in openings.items():
        current = rows[-1]
        if current.variance is not None and D(current.variance) != 0 and bp_code not in seen_variance:
            seen_variance.add(bp_code)
            groups["variance"]["items"].append(
                {
                    "label": current.customer_name or bp_code,
                    "href": f"/stock/{bp_code}",
                    "meta": f"นับได้ {qty_text(current.qty)} · การ์ดเดิม {qty_text(current.system_qty_before)} · ส่วนต่าง {qty_text(current.variance)}",
                }
            )

    issues = []
    for key, issue in groups.items():
        if key in {"tms_new", "collect", "sale_hold"} or not issue["items"]:
            continue
        issue["count"] = len(issue["items"])
        issues.append(issue)
    rank = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda issue: (rank[issue["severity"]], -issue["count"]))
    return issues


def build_return_loop(db, filters, today, view="step", focus=""):
    """Where open 200 L returns are stuck: step, person, and customer."""
    tickets = filtered_tickets(db, filters).all()
    stuck = []
    waiting = 0
    closed_trips = 0
    closed_drums = Decimal("0")
    held = 0
    for ticket in tickets:
        if ticket.drum_class != "oil_200l":
            continue
        sent = D(ticket.sent_qty, Decimal("0"))
        if ticket.dispatch in {"hold", "skip"}:
            held += 1
            continue
        if ticket.dispatch != "send":
            continue
        if ticket.step >= 8 or ticket.status == "closed":
            closed_trips += 1
            closed_drums += sent
            continue
        if ticket.delivery_date and ticket.delivery_date > today:
            waiting += 1
            continue
        stuck.append(ticket)

    last_at = {}
    if stuck:
        rows = (
            db.query(TicketEvent.ticket_id, func.max(TicketEvent.created_at))
            .filter(TicketEvent.ticket_id.in_([ticket.id for ticket in stuck]))
            .group_by(TicketEvent.ticket_id)
            .all()
        )
        last_at = {ticket_id: stamp for ticket_id, stamp in rows}

    def dwell_days(ticket):
        moments = [ticket.updated_at, ticket.created_at, last_at.get(ticket.id)]
        anchor = max((item for item in moments if item), default=None)
        if anchor is None:
            return None
        day = anchor.date() if isinstance(anchor, datetime) else anchor
        return max((today - day).days, 0)

    def late_days(ticket):
        if not ticket.delivery_date:
            return None
        return max((today - ticket.delivery_date).days, 0)

    def holder(ticket):
        step = ticket.step if 1 <= ticket.step <= 7 else 1
        if step in (1, 2, 7):
            name = "ฝ่ายขาย"
        elif step == 3:
            name = (ticket.warehouse_name or ticket.supervisor_name or "").strip() or "คลังจ่าย ยังไม่ลงชื่อ"
        elif step == 4:
            name = (ticket.driver_name or "").strip() or "คนขับ ยังไม่ลงชื่อ"
        elif step == 5:
            name = (ticket.customer_name or "").strip() or "ลูกค้า ยังไม่ระบุ"
        else:
            name = (ticket.warehouse_name or ticket.supervisor_name or "").strip() or "คลังรับคืน ยังไม่ลงชื่อ"
        role = {1: "ฝ่ายขาย", 2: "ฝ่ายขาย", 3: "คลังจ่าย", 4: "คนขับ", 5: "ลูกค้า", 6: "คลังรับคืน", 7: "ฝ่ายขาย"}[step]
        return step, name, role

    records = []
    for ticket in stuck:
        step, name, role = holder(ticket)
        records.append(
            {
                "ticket": ticket,
                "step": step,
                "name": name,
                "role": role,
                "sent": D(ticket.sent_qty, Decimal("0")),
                "late": late_days(ticket),
                "dwell": dwell_days(ticket),
                "customer": (ticket.customer_name or "").strip() or "ไม่ระบุลูกค้า",
                "bp": (ticket.bp_code or "").strip(),
            }
        )

    def age_of(row):
        if row["late"] is not None:
            return row["late"]
        if row["dwell"] is not None:
            return row["dwell"]
        return 0

    def day_text(days):
        if days <= 0:
            return "วันนี้"
        return f"{days} วัน"

    def pack_group(key, title, subtitle, members, stock=""):
        drums = sum((row["sent"] for row in members), Decimal("0"))
        oldest = max((age_of(row) for row in members), default=0)
        dwell_max = max((row["dwell"] or 0 for row in members), default=0)
        return {
            "key": key,
            "title": title,
            "subtitle": subtitle,
            "drums": drums,
            "drums_text": qty_text(drums),
            "trips": len(members),
            "days": oldest,
            "days_text": day_text(oldest),
            "dwell_text": day_text(dwell_max),
            "stock": stock,
            "on": False,
            "members": members,
        }

    groups = []
    if view == "person":
        buckets = defaultdict(list)
        for row in records:
            buckets[(row["role"], row["name"])].append(row)
        for (role, name), members in buckets.items():
            steps = " · ".join(STEP_LABEL.get(number, "") for number in sorted({item["step"] for item in members}))
            groups.append(pack_group(f"{role}|{name}", name, f"{role} · {steps}", members))
    elif view == "customer":
        buckets = defaultdict(list)
        for row in records:
            buckets[row["bp"] or f"name:{row['customer']}"].append(row)
        for key, members in buckets.items():
            by_step = defaultdict(lambda: Decimal("0"))
            for row in members:
                by_step[row["step"]] += row["sent"]
            main_step = max(by_step, key=lambda number: (by_step[number], -number))
            bp = members[0]["bp"]
            where = f"ติดที่{STEP_LABEL.get(main_step, '')} {qty_text(by_step[main_step])} ถัง"
            subtitle = f"{bp} · {where}" if bp and not bp.startswith("name:") else where
            stock = f"/stock/{bp}" if bp and not bp.startswith("name:") else ""
            groups.append(pack_group(key, members[0]["customer"], subtitle, members, stock))
    else:
        buckets = defaultdict(list)
        for row in records:
            buckets[row["step"]].append(row)
        for number, label, role in STEPS:
            if number >= 8 or number not in buckets:
                continue
            groups.append(pack_group(str(number), f"{number}. {label}", role, buckets[number]))

    if view == "step":
        groups.sort(key=lambda item: int(item["key"]))
    else:
        groups.sort(key=lambda item: (-item["drums"], -item["days"], item["title"]))

    total_drums = sum((item["drums"] for item in groups), Decimal("0"))
    peak = max(groups, key=lambda item: (item["drums"], item["days"])) if groups else None
    for item in groups:
        share = 0
        if total_drums > 0:
            share = int((item["drums"] / total_drums) * 100)
            if item["drums"] > 0 and share == 0:
                share = 1
        item["share"] = share

    focus_box = None
    if focus:
        chosen = next((item for item in groups if item["key"] == focus), None)
        if chosen:
            chosen["on"] = True
            trips = sorted(chosen["members"], key=lambda row: (-age_of(row), -row["sent"], row["ticket"].id))
            shown = []
            for row in trips[:40]:
                ticket = row["ticket"]
                bits = [STEP_LABEL.get(row["step"], ""), row["name"], f"ส่ง {qty_text(row['sent'])}"]
                if row["late"] is None:
                    bits.append("ไม่มีวันส่ง")
                else:
                    bits.append("เลยวันส่งวันนี้" if row["late"] <= 0 else f"เลยวันส่ง {row['late']} วัน")
                if row["dwell"] is not None:
                    bits.append("อยู่ขั้นนี้วันนี้" if row["dwell"] <= 0 else f"อยู่ขั้นนี้ {row['dwell']} วัน")
                if ticket.returned_qty is not None:
                    bits.append(f"รับคืน {qty_text(ticket.returned_qty)}")
                shown.append(
                    {
                        "label": f"{row['customer']} · {ticket.ticket_no}",
                        "href": f"/tickets/{ticket.id}",
                        "meta": " · ".join(bits),
                    }
                )
            focus_box = {
                "title": chosen["title"],
                "subtitle": chosen["subtitle"],
                "stock": chosen["stock"],
                "dwell_text": chosen["dwell_text"],
                "more": max(len(trips) - 40, 0),
                "trips": shown,
            }

    for item in groups:
        item.pop("members", None)
        item.pop("drums", None)

    oldest = max((item["days"] for item in groups), default=None)
    return {
        "view": view if view in {"step", "person", "customer"} else "step",
        "trips": sum(item["trips"] for item in groups),
        "drums": qty_text(total_drums),
        "days_text": "—" if oldest is None else day_text(oldest),
        "closed_trips": closed_trips,
        "closed_drums": qty_text(closed_drums),
        "waiting": waiting,
        "held": held,
        "peak": f"ติดมากสุดที่ {peak['title']} {peak['drums_text']} ถัง" if peak else "",
        "rows": groups,
        "focus": focus_box,
        "focus_key": focus if focus_box else "",
    }


RANGES = ("all", "today", "7d", "30d", "month", "plan", "custom")


def resolve_range(filters, today, plan_from=None, plan_to=None):
    """Turn a range chip into concrete dates. Manual dates stay when the chip is custom."""
    key = filters.get("range") or ""
    if key not in RANGES:
        key = ""
    if key == "custom" or (not key and (filters.get("date_from") or filters.get("date_to"))):
        filters["range"] = "custom"
        return filters
    if key in ("", "all"):
        filters["range"] = "all"
        filters["date_from"] = None
        filters["date_to"] = None
        return filters
    if key == "today":
        start = end = today
    elif key == "7d":
        end, start = today, today - timedelta(days=6)
    elif key == "30d":
        end, start = today, today - timedelta(days=29)
    elif key == "month":
        start, end = today.replace(day=1), today
    else:
        start, end = plan_from, plan_to
        if not start or not end:
            filters["range"] = "all"
            filters["date_from"] = None
            filters["date_to"] = None
            return filters
    filters["range"] = key
    filters["date_from"] = start
    filters["date_to"] = end
    return filters


def previous_filters(filters):
    start, end = filters.get("date_from"), filters.get("date_to")
    if not start or not end:
        return None
    span = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=span - 1)
    copied = dict(filters)
    copied["range"] = "custom"
    copied["date_from"] = prev_start
    copied["date_to"] = prev_end
    return copied


def analyze_steps(tickets, openings, today):
    """Find what is stuck, missing, or impossible at each workflow step."""
    home = {
        number: {
            "step": number,
            "label": label,
            "role": role,
            "here": 0,
            "qty": Decimal("0"),
            "findings": {},
        }
        for number, label, role in STEPS
    }

    def add(step, key, severity, title, detail, item):
        box = home[step]["findings"].setdefault(
            key, {"severity": severity, "title": title, "detail": detail, "items": []}
        )
        box["items"].append(item)

    seen_opening = set()
    for ticket in tickets:
        step = ticket.step if ticket.step in home else 3
        sent = D(ticket.sent_qty, Decimal("0"))
        home[step]["here"] += 1
        home[step]["qty"] += sent
        item = {
            "label": f"{ticket.customer_name or 'ไม่ระบุลูกค้า'} · {ticket.ticket_no}",
            "href": f"/tickets/{ticket.id}",
            "meta": f"ส่ง {qty_text(ticket.sent_qty)} · {ticket.delivery_date or 'ไม่มีวันที่'}",
        }
        overdue = bool(ticket.delivery_date and ticket.delivery_date < today and ticket.step < 7)
        due = ticket.delivery_date == today and ticket.step < 7
        age = (today - ticket.delivery_date).days if ticket.delivery_date else None

        if ticket.bp_code and ticket.bp_code not in seen_opening and latest_opening(openings, ticket.bp_code) is None:
            seen_opening.add(ticket.bp_code)
            add(
                1,
                "no_opening",
                "high",
                "ยังไม่มียอดยกมา",
                "ไม่มีฐานนับถังจริง ยอดคงค้างของลูกค้านี้คำนวณไม่ได้",
                {
                    "label": ticket.customer_name or ticket.bp_code,
                    "href": f"/stock/{ticket.bp_code}",
                    "meta": "ยังไม่นับยอดยกมา",
                },
            )
        if ticket.dispatch in {"hold", "skip"}:
            add(1, "hold", "medium", "ฝ่ายขายระงับเที่ยว", "หน้างานไม่รับบันทึกจนกว่าจะเปลี่ยนกลับเป็นส่งวันนี้", item)
        erp = (ticket.erp_status or "").lower()
        if erp in {"blocked", "block", "in process"}:
            add(1, "blocked", "medium", "สถานะแผนใน ERP ยังไม่พร้อมส่ง", ticket.erp_status or "", item)
        if ticket.step <= 2 and ticket.delivery_date and ticket.delivery_date < today:
            add(1, "late_sale", "high", "เลยวันส่งแล้วยังอยู่ฝ่ายขาย", "ตั๋วออกแล้ว แต่ยังไม่ส่งต่อให้คลังตรวจจำนวน", {**item, "meta": f"ค้าง {age} วัน"})
        elif ticket.step <= 2 and due:
            add(1, "await_sale", "watch", "รอฝ่ายขายส่งต่อคลัง", "คิว SC ยังไม่รับเที่ยวนี้ จนกว่าฝ่ายขายจะกดส่งต่อ", item)
        if ticket.drum_class == "oil_200l" and ticket.sent_qty is not None and D(ticket.sent_qty) != D(ticket.sent_qty).to_integral_value():
            add(2, "fractional", "medium", "จำนวนถังไม่เป็นจำนวนเต็ม", "ถัง 200 ลิตรควรเป็นจำนวนเต็ม อาจอ่านผิดคอลัมน์", item)
        if D(ticket.sent_qty) != D(ticket.excel_sent_qty) and (ticket.sent_adjusted or ticket.step >= 3):
            add(
                3,
                "excel_diff",
                "medium",
                "จำนวนจ่ายไม่ตรงไฟล์",
                "ไฟล์ล่าสุดไม่ตรงกับจำนวนที่ล็อกไว้แล้ว ระบบไม่ทับจำนวนที่ส่งต่อคลัง",
                {**item, "meta": f"ในไฟล์ {qty_text(ticket.excel_sent_qty)} · นับได้ {qty_text(ticket.sent_qty)}"},
            )
        if ticket.step == 3 and overdue:
            add(3, "late_pay", "high", "เลยวันส่งแล้วยังไม่จ่าย", "คลังยังไม่ยืนยันจำนวน รถยังออกไม่ได้", {**item, "meta": f"ค้าง {age} วัน"})
        elif ticket.step == 3 and due:
            add(3, "due_pay", "watch", "ถึงคิวคลังวันนี้ ยังไม่ยืนยันจ่าย", "เที่ยวนี้ต้องให้ SC ตรวจจำนวนก่อนรถออก", item)
        if ticket.step == 4 and overdue:
            add(4, "late_drive", "high", "พขร.ยังไม่บันทึกที่ลูกค้า", "เลยวันส่งแล้ว ยังไม่มีจำนวนถังที่รับคืน", {**item, "meta": f"ค้าง {age} วัน"})
        elif ticket.step == 4 and due:
            add(4, "due_drive", "watch", "ถึงคิวขนส่งวันนี้", "รอพขร.กรอกถังคืนและเบอร์ส่งลิงก์ให้ลูกค้า", item)
        if (
            ticket.step >= 5
            and ticket.dispatch == "send"
            and ticket.returned_qty is None
            and ticket.delivery_date
            and ticket.delivery_date <= today
        ):
            owner = ticket.step if ticket.step <= 6 else 6
            add(owner, "return_blank", "high", "ขยับขั้นแล้วแต่ยังไม่กรอกจำนวนรับคืน", "ไม่มีตัวเลขนี้ ยอดคงค้างจะหยุดที่เที่ยวนี้", item)
        if ticket.step >= 5 and not (ticket.driver_phone or "").strip():
            add(4, "no_phone", "medium", "ผ่านขั้นขนส่งแล้วแต่ไม่มีเบอร์พขร.", "ลูกค้าจะไม่ได้ลิงก์ตรวจรับจากเบอร์นี้", item)
        elif ticket.step == 4 and (due or overdue) and not (ticket.driver_phone or "").strip():
            add(4, "no_phone", "watch", "ยังไม่มีเบอร์ส่งลิงก์ให้ลูกค้า", "พขร.ต้องกรอกเบอร์ก่อนยืนยันขั้นนี้", item)
        damaged = D(ticket.reject_empty_qty, Decimal("0"))
        if damaged > 0 and ticket.returned_qty is None:
            add(4, "damaged_blank", "high", "มีถังเสีย แต่ยังไม่กรอกจำนวนรับคืน", "ถ้าไม่มีถังสมบูรณ์ให้ใส่ 0 ถังเสียหักจากคงค้างแยกจากถังสมบูรณ์", {**item, "meta": f"ถังเสีย {qty_text(damaged)}"})
        sale_note = " ".join(part for part in (ticket.ship_note, ticket.admin_note) if part)
        if "เก็บถัง" in sale_note:
            add(4, "collect", "medium", "แผนระบุให้เก็บถังเปล่า", "พขร.ต้องนำถังเปล่ากลับตามหมายเหตุ", {**item, "meta": sale_note[:80]})
        if ticket.step >= 5 and not (ticket.plate or "").strip():
            add(4, "no_plate", "low", "ไม่มีทะเบียนรถ", "งานเลยขั้นขนส่งแล้วแต่ยังไม่ผูกทะเบียน", item)
        if ticket.step == 5 and overdue:
            add(5, "late_customer", "high", "ลูกค้ายังไม่ตรวจรับ", "เลยวันส่งแล้ว ขั้นตรวจรับยังค้าง", {**item, "meta": f"ค้าง {age} วัน"})
        elif ticket.step == 5 and due:
            add(5, "due_customer", "watch", "ถึงคิวลูกค้าตรวจรับวันนี้", "รอลูกค้ายืนยันจำนวนถังที่คืน", item)
        left = drums_left(ticket)
        balance = _balance_after(ticket, openings)
        if balance is not None and balance < 0:
            add(5, "impossible", "high", "ยอดคงค้างติดลบ", "รับคืนมากกว่าถังที่มี หรือฐานยกมายังไม่ถูก", {**item, "meta": f"จะติดลบที่ {qty_text(balance)}"})
        elif left is not None and left < 0:
            add(5, "impossible", "high", "รับคืนมากกว่าที่ส่งและยังไม่มีฐาน", "ตัวเลขเที่ยวนี้เป็นไปไม่ได้ถ้ายังไม่มียอดยกมา", item)
        if ticket.step == 6 and overdue:
            add(6, "late_in", "high", "คลังยังไม่รับคืน", "ลูกค้าตรวจแล้วแต่คลังยังไม่ปิดเที่ยว", {**item, "meta": f"ค้าง {age} วัน"})
        elif ticket.step == 6 and due:
            add(6, "due_in", "watch", "ถึงคิวคลังรับคืนวันนี้", "SC ต้องยืนยันยอดแล้วปิดงาน", item)
        if ticket.step == 7:
            add(7, "stuck_notice", "medium", "รอฝ่ายขายรับทราบปิดงาน", "คลังรับคืนแล้ว กดรับทราบในส่วนฝ่ายขาย", item)
        if ticket.status == "exception":
            add(step, "exception", "high", "มีการส่งกลับ", "เที่ยวนี้ถูกตีกลับให้แก้จำนวน อ่านหมายเหตุแล้วตรวจนับใหม่", item)
        if age is not None and age > 7 and ticket.step < 7 and ticket.dispatch == "send":
            add(step, "aging", "medium", "ค้างเกิน 7 วัน", "ตั๋วยังไม่ปิด ถังอาจยังอยู่ที่ลูกค้า หรือยังไม่มีคนลงชื่อ", {**item, "meta": f"{age} วัน"})
        if (ticket.tms_status or "").lower() == "new" and ticket.delivery_date and ticket.delivery_date <= today:
            add(step, "tms", "low", "สถานะ TMS ยังเป็น New", "ไฟล์ส่งออกยังไม่ขยับสถานะขนส่ง ช่วงนี้อ่านจากไฟล์อย่างเดียว", item)

    rank = {"high": 0, "medium": 1, "watch": 2, "low": 3}
    steps = []
    high_n = watch_n = 0
    busiest = None
    for number, _label, _role in STEPS:
        row = home[number]
        findings = []
        for finding in row["findings"].values():
            finding["count"] = len(finding["items"])
            finding["items"] = finding["items"][:5]
            findings.append(finding)
            if finding["severity"] == "high":
                high_n += finding["count"]
            elif finding["severity"] in {"medium", "watch"}:
                watch_n += finding["count"]
        findings.sort(key=lambda finding: (rank[finding["severity"]], -finding["count"]))
        severities = {finding["severity"] for finding in findings}
        if "high" in severities:
            tone = "problem"
        elif severities & {"medium", "watch"}:
            tone = "watch"
        else:
            tone = "ok"
        if findings:
            headline = f"{findings[0]['title']} {findings[0]['count']} รายการ"
        elif row["here"]:
            headline = f"อยู่ขั้นนี้ {row['here']} เที่ยว"
        else:
            headline = "ไม่มีเที่ยวค้างและไม่พบช่องว่าง"
        if busiest is None or row["here"] > busiest["here"]:
            busiest = row
        steps.append(
            {
                "step": number,
                "label": row["label"],
                "role": row["role"],
                "here": row["here"],
                "qty": float(row["qty"]),
                "tone": tone,
                "headline": headline,
                "findings": findings,
            }
        )
    return {
        "steps": steps,
        "high": high_n,
        "watch": watch_n,
        "busiest": busiest["label"] if busiest and busiest["here"] else "",
        "busiest_count": busiest["here"] if busiest else 0,
    }


def narrate(analytics, issues):
    kpis = analytics["kpis"]
    sentences = []
    if not analytics["count"]:
        return "ไม่มีเที่ยวถังหมุนเวียนตามตัวกรองนี้"
    sentences.append(f"ส่งออก {qty_text(kpis['sent'])} ถัง")
    if kpis.get("waiting_due"):
        sentences.append(f"ถึงคิวกรอกรับคืนแล้วแต่ยังว่าง {qty_text(kpis['waiting_due'])} ถัง")
    elif kpis["waiting"]:
        sentences.append(f"ยังอยู่ก่อนขั้นขนส่ง {qty_text(kpis['waiting'])} ถัง")
    if kpis["still_out"]:
        sentences.append(f"ยืนยันแล้วว่ายังอยู่ที่ลูกค้า {qty_text(kpis['still_out'])} ถัง")
    if kpis["returned"]:
        sentences.append(f"รับถังเปล่ากลับ {qty_text(kpis['returned'])} ใบ")
    if kpis["full_reject"]:
        sentences.append(f"ตีคืนสินค้าเต็มถัง {qty_text(kpis['full_reject'])} ใบ")
    high = [issue for issue in issues if issue["severity"] == "high"]
    if high:
        sentences.append(f"เริ่มที่ “{high[0]['title']}” {high[0]['count']} รายการ")
    else:
        sentences.append("ไม่มีรายการความเสี่ยงสูงในมุมมองนี้")
    sentences.append(f"ความครบของข้อมูล {kpis['trust']}%")
    return " ".join(sentences)


def build_report(tickets):
    """One row per trip, oldest day first, plus totals for the same set."""
    rows = []
    sent = returned = reject = damaged = waiting = still = Decimal("0")
    ordered = sorted(tickets, key=lambda ticket: (ticket.delivery_date or date.min, ticket.ticket_no or "", ticket.id))
    for ticket in ordered:
        sent_qty = D(ticket.sent_qty, Decimal("0"))
        reject_qty = D(ticket.reject_product_qty, Decimal("0"))
        damaged_qty = D(ticket.reject_empty_qty, Decimal("0"))
        sent += sent_qty
        reject += reject_qty
        damaged += damaged_qty
        if ticket.returned_qty is None:
            waiting += sent_qty
            returned_value = None
            left_value = None
        else:
            returned_value = D(ticket.returned_qty, Decimal("0"))
            returned += returned_value
            left_value = drums_left(ticket) or Decimal("0")
            still += left_value
        if ticket.status == "closed" or ticket.step >= 8:
            status = "ปิดแล้ว"
        elif ticket.status == "exception":
            status = "ส่งกลับ"
        else:
            status = "เปิดอยู่"
        rows.append(
            {
                "id": ticket.id,
                "date": ticket.delivery_date,
                "time": ticket.delivery_time or "",
                "ticket_no": ticket.ticket_no,
                "customer": ticket.customer_name or "ไม่ระบุลูกค้า",
                "bp": ticket.bp_code or "",
                "province": ticket.province or "",
                "order": ticket.order_raw or ticket.order_doc or "",
                "item": ticket.item_name or "",
                "drum": DRUM_LABEL.get(ticket.drum_class, ticket.drum_class or ""),
                "sent": sent_qty,
                "returned": returned_value,
                "reject": reject_qty,
                "damaged": damaged_qty,
                "left": left_value,
                "step": ticket.step,
                "step_label": STEP_LABEL.get(ticket.step, ""),
                "step_role": STEP_ROLE.get(ticket.step, ""),
                "status": status,
                "dispatch": DISPATCH_LABEL.get(ticket.dispatch, ticket.dispatch or ""),
                "plate": ticket.plate or "",
                "do_number": ticket.do_number or "",
                "note": ticket.admin_note or "",
                "ship_note": ticket.ship_note or "",
            }
        )
    return rows, {
        "count": len(rows),
        "sent": sent,
        "returned": returned,
        "reject": reject,
        "damaged": damaged,
        "waiting": waiting,
        "still": still,
    }


def report_summary(db, filters):
    """Totals for a filtered set without loading every trip into Python."""
    query = filtered_tickets(db, filters).order_by(None)
    sent = func.coalesce(func.sum(Ticket.sent_qty), 0)
    returned = func.coalesce(func.sum(Ticket.returned_qty), 0)
    reject = func.coalesce(func.sum(Ticket.reject_product_qty), 0)
    damaged = func.coalesce(func.sum(Ticket.reject_empty_qty), 0)
    waiting = func.coalesce(func.sum(case((Ticket.returned_qty.is_(None), Ticket.sent_qty), else_=0)), 0)
    still = func.coalesce(
        func.sum(
            case(
                (
                    Ticket.returned_qty.isnot(None),
                    func.coalesce(Ticket.sent_qty, 0)
                    - func.coalesce(Ticket.returned_qty, 0)
                    - func.coalesce(Ticket.reject_product_qty, 0)
                    - func.coalesce(Ticket.reject_empty_qty, 0),
                ),
                else_=0,
            )
        ),
        0,
    )
    count, sent_v, returned_v, reject_v, damaged_v, waiting_v, still_v = query.with_entities(
        func.count(Ticket.id), sent, returned, reject, damaged, waiting, still
    ).one()
    return {
        "count": int(count or 0),
        "sent": D(sent_v, Decimal("0")),
        "returned": D(returned_v, Decimal("0")),
        "reject": D(reject_v, Decimal("0")),
        "damaged": D(damaged_v, Decimal("0")),
        "waiting": D(waiting_v, Decimal("0")),
        "still": D(still_v, Decimal("0")),
    }


def _latest_plan(db):
    latest = db.query(UploadBatch).filter_by(is_latest=True).first()
    if latest is None:
        return None
    keys = set()
    lines = db.query(DeliveryLine).filter(DeliveryLine.batch_id == latest.id, DeliveryLine.is_recirc.is_(True))
    for line in lines:
        keys.add(line_natural_key(line))
    return {
        "from": latest.report_from,
        "to": latest.report_to,
        "name": latest.original_name,
        "keys": keys,
    }


def _company_tickets(db, filters, bp_codes):
    query = (
        db.query(Ticket)
        .options(selectinload(Ticket.events))
        .filter(Ticket.bp_code.in_(list(bp_codes)))
    )
    drum = filters.get("drum") or "recirc"
    if drum in {"oil_200l", "lecithin_200"}:
        query = query.filter(Ticket.drum_class == drum)
    return query.order_by(Ticket.delivery_date, Ticket.id).all()


def _stamp(ticket, prefer=()):
    """Who last touched this trip, and which desk they were on."""
    events = list(ticket.events or [])
    chosen = None
    for event in events:
        name = (event.actor_name or "").strip()
        if not name:
            continue
        if prefer and event.action in prefer:
            chosen = event
    if chosen is None:
        for event in events:
            name = (event.actor_name or "").strip()
            if name and event.action not in {"import", "refresh"}:
                chosen = event
    if chosen is None:
        for event in events:
            if (event.actor_name or "").strip():
                chosen = event
                break
    if chosen is not None:
        return {
            "who": chosen.actor_name.strip(),
            "role": chosen.role or STEP_ROLE.get(chosen.step or ticket.step, ""),
            "at": chosen.created_at,
            "action": ACTION_LABEL.get(chosen.action, chosen.action or ""),
            "note": chosen.note or "",
        }
    for name, role in (
        (ticket.driver_name, "พขร."),
        (ticket.warehouse_name, "SC"),
        (ticket.supervisor_name, "SC"),
        (ticket.customer_signer, "ลูกค้า"),
    ):
        if (name or "").strip():
            return {"who": name.strip(), "role": role, "at": ticket.updated_at, "action": "ชื่อบนตั๋ว", "note": ""}
    return {
        "who": "ยังไม่ลงชื่อ",
        "role": STEP_ROLE.get(ticket.step, ""),
        "at": None,
        "action": "",
        "note": "",
    }


def _finding(kind, title, why, ticket, stamp, on_date=None):
    return {
        "kind": kind,
        "title": title,
        "why": why,
        "ticket_id": ticket.id if ticket is not None else None,
        "ticket_no": ticket.ticket_no if ticket is not None else "",
        "who": stamp["who"],
        "role": stamp["role"],
        "at": stamp["at"],
        "action": stamp["action"],
        "on": on_date if on_date is not None else (ticket.delivery_date if ticket is not None else None),
        "note": stamp.get("note") or "",
    }


def company_findings(tickets, opening_rows, latest):
    """Blank fields, wrong numbers, and drums the card can no longer explain."""
    opening_rows = sorted(opening_rows, key=_opening_rank)
    findings = []
    today = date.today()
    active = opening_rows[-1] if opening_rows else None
    if tickets and active is None:
        findings.append(
            _finding(
                "blank",
                "ยังไม่มียอดยกมา",
                "ไม่มีวันนับเริ่มต้น จึงบวกลบทุกเที่ยวไม่ได้ และตอบไม่ได้ว่าถัง 200 ลิตรอยู่ที่ลูกค้ากี่ใบ",
                None,
                {"who": "ยังไม่มีคนนับ", "role": "ผู้บันทึกยอด", "at": None, "action": "", "note": ""},
            )
        )
    for opening in opening_rows:
        if (getattr(opening, "source", None) or "count") == "excel":
            continue
        if opening.variance is None or D(opening.variance) == 0:
            continue
        gap = D(opening.variance)
        if gap < 0:
            why = (
                f"วันที่นับ {opening.as_of_date} นับได้ {qty_text(opening.qty)} ใบ "
                f"น้อยกว่าการ์ด {qty_text(opening.system_qty_before)} อยู่ {qty_text(abs(gap))} ใบ "
                "ถังส่วนนี้ไม่มีเที่ยวคืนหรือเที่ยวตีคืนมารองรับ"
            )
            kind = "missing"
            title = "นับได้แล้วน้อยกว่าการ์ด"
        else:
            why = (
                f"วันที่นับ {opening.as_of_date} นับได้ {qty_text(opening.qty)} ใบ "
                f"มากกว่าการ์ด {qty_text(opening.system_qty_before)} อยู่ {qty_text(gap)} ใบ "
                "มีถังโผล่มาโดยไม่มีเที่ยวส่งรองรับ"
            )
            kind = "wrong"
            title = "นับได้มากกว่าการ์ด"
        findings.append(
            _finding(
                kind,
                title,
                why,
                None,
                {
                    "who": opening.created_by or "ไม่ระบุชื่อ",
                    "role": "ผู้บันทึกยอด",
                    "at": opening.created_at,
                    "action": "บันทึกยอดนับ",
                    "note": opening.note or "",
                },
                opening.as_of_date,
            )
        )

    for ticket in tickets:
        sent = D(ticket.sent_qty, Decimal("0"))
        excel = D(ticket.excel_sent_qty, Decimal("0"))
        label_day = ticket.delivery_date
        due = bool(label_day and label_day <= today and ticket.dispatch == "send")
        if (
            due
            and ticket.returned_qty is None
            and ticket.step >= 4
            and not trip_is_before_opening(active, label_day)
        ):
            stamp = _stamp(ticket, ("accept", "save", "correct"))
            if stamp["who"] == "ยังไม่ลงชื่อ":
                stamp = dict(stamp)
                stamp["role"] = "พขร."
            findings.append(
                _finding(
                    "blank",
                    "ยังไม่กรอกจำนวนรับคืน",
                    f"ส่งไป {qty_text(sent)} ใบ แต่ช่องถังที่รับคืนว่าง จึงไม่รู้ว่าถังกลับคลังแล้วหรือยังอยู่ที่ลูกค้า",
                    ticket,
                    stamp,
                )
            )
        damaged = D(ticket.reject_empty_qty, Decimal("0"))
        if damaged > 0 and ticket.returned_qty is None:
            findings.append(
                _finding(
                    "wrong",
                    "กรอกถังเสียแต่ไม่กรอกจำนวนรับคืน",
                    f"มีถังเสีย {qty_text(damaged)} ใบ แต่ยังไม่กรอกจำนวนถังสมบูรณ์ที่รับคืน ถ้าไม่มีให้ใส่ 0",
                    ticket,
                    _stamp(ticket, ("accept", "save", "correct")),
                )
            )
        left = drums_left(ticket)
        if left is not None and left < 0:
            findings.append(
                _finding(
                    "wrong",
                    "รับคืนมากกว่าจำนวนที่ส่ง",
                    f"รับคืน {qty_text(ticket.returned_qty)} ใบ จากที่ส่ง {qty_text(sent)} ใบ "
                    f"เกิน {qty_text(abs(left))} ใบ ยอดถังจะหายจากลูกค้าโดยไม่มีที่มา",
                    ticket,
                    _stamp(ticket, ("correct", "accept", "save")),
                )
            )
        reject = D(ticket.reject_product_qty, Decimal("0"))
        if reject > sent and sent >= 0:
            findings.append(
                _finding(
                    "wrong",
                    "ตีคืนมากกว่าจำนวนที่ส่ง",
                    f"ตีคืนเต็มถัง {qty_text(reject)} ใบ แต่เที่ยวนี้ส่ง {qty_text(sent)} ใบ",
                    ticket,
                    _stamp(ticket, ("correct", "accept", "save")),
                )
            )
        if ticket.drum_class == "oil_200l" and ticket.sent_qty is not None and sent != sent.to_integral_value():
            findings.append(
                _finding(
                    "wrong",
                    "จำนวนถังไม่เป็นจำนวนเต็ม",
                    f"บันทึก {qty_text(sent)} ใบ ถัง 200 ลิตรต้องเป็นจำนวนเต็ม อาจกรอกผิดช่องหรืออ่านผิดคอลัมน์",
                    ticket,
                    _stamp(ticket, ("correct", "accept", "save")),
                )
            )
        if sent != excel and (ticket.sent_adjusted or ticket.step >= 3):
            gap = sent - excel
            if gap < 0:
                title = "จำนวนที่ส่งน้อยกว่าไฟล์"
                why = (
                    f"ไฟล์ระบุ {qty_text(excel)} ใบ แต่ในระบบเหลือ {qty_text(sent)} ใบ "
                    f"หายจากแผน {qty_text(abs(gap))} ใบ"
                )
                kind = "missing"
            else:
                title = "จำนวนที่ส่งมากกว่าไฟล์"
                why = f"ไฟล์ระบุ {qty_text(excel)} ใบ แต่มีคนบันทึก {qty_text(sent)} ใบ"
                kind = "wrong"
            findings.append(_finding(kind, title, why, ticket, _stamp(ticket, ("correct", "accept", "save"))))
        if (
            latest
            and latest["from"]
            and latest["to"]
            and label_day
            and latest["from"] <= label_day <= latest["to"]
            and ticket.natural_key not in latest["keys"]
            and ticket.dispatch == "send"
            and ticket.step < 7
        ):
            findings.append(
                _finding(
                    "missing",
                    "รายการหายจากไฟล์ล่าสุด",
                    f"เที่ยวนี้อยู่ในช่วงวันที่ของ {latest['name']} แต่ไฟล์นั้นไม่มีแถวนี้แล้ว ถัง {qty_text(sent)} ใบหายจากแผน",
                    ticket,
                    _stamp(ticket, ("refresh", "import")),
                )
            )
        if ticket.step >= 5 and due and not (ticket.plate or "").strip():
            findings.append(
                _finding(
                    "blank",
                    "ยังไม่กรอกทะเบียนรถ",
                    "งานผ่านขั้นขนส่งแล้ว แต่ไม่มีทะเบียน จึงย้อนไปหาคนขับรถที่รับถังไม่ได้",
                    ticket,
                    _stamp(ticket, ("accept", "save")),
                )
            )
    rank = {"missing": 0, "wrong": 1, "blank": 2}
    findings.sort(key=lambda row: (rank[row["kind"]], row["on"] or date.min, row["ticket_no"] or ""))
    return findings


def company_status(tickets, opening_rows):
    active = sorted(opening_rows, key=_opening_rank)[-1] if opening_rows else None
    running = D(active.qty, Decimal("0")) if active else None
    blocked = active is None
    sent = returned = reject = waiting = Decimal("0")
    for ticket in tickets:
        sent += D(ticket.sent_qty, Decimal("0"))
        reject += D(ticket.reject_product_qty, Decimal("0"))
        left = drums_left(ticket)
        if left is None:
            waiting += D(ticket.sent_qty, Decimal("0"))
            blocked = True
            continue
        returned += D(ticket.returned_qty, Decimal("0"))
        if blocked or running is None:
            continue
        running += left
    if active is None:
        story = "ยังสรุปไม่ได้ว่าถังอยู่กี่ใบ เพราะยังไม่มีคนบันทึกยอดยกมา"
        balance = None
    elif blocked:
        story = (
            f"ยังสรุปยอดหลังวันนับไม่ได้ เพราะมีเที่ยวที่ยังไม่กรอกจำนวนรับคืน "
            f"รวมถังที่ส่งไปแล้วยังตามไม่ทัน {qty_text(waiting)} ใบ"
        )
        balance = None
    else:
        story = (
            f"ลูกค้าถือถังอยู่ {qty_text(running)} ใบ "
            f"นับจากยอดยกมา {qty_text(active.qty)} ใบ วันที่ {active.as_of_date.strftime('%d/%m/%Y')} "
            "แล้วบวกลบทุกเที่ยวที่บันทึกไว้"
        )
        balance = running
    return {
        "opening": active.qty if active else None,
        "opening_on": active.as_of_date if active else None,
        "opening_by": active.created_by if active else "",
        "balance": balance,
        "blocked": blocked and active is not None,
        "sent": sent,
        "returned": returned,
        "reject": reject,
        "waiting": waiting,
        "story": story,
    }


def _history_mark(item):
    kind, day, ident, source = item
    if kind == "opening" and (getattr(source, "source", None) or "count") == "excel":
        return (day, 2, ident)
    if kind == "opening":
        return (day, 0, ident)
    return (day, 1, ident)


def company_history(tickets, opening_rows):
    """Every count and every trip, oldest first, with the people who wrote each step."""
    marks = [("opening", row.as_of_date or date.min, row.id, row) for row in opening_rows]
    marks.extend(("trip", ticket.delivery_date or date.min, ticket.id, ticket) for ticket in tickets)
    marks.sort(key=_history_mark)
    running = None
    blocked = False
    seen_opening = False
    rows = []
    held = []
    for kind, _day, _id, source in marks:
        if kind == "opening":
            running = D(source.qty, Decimal("0"))
            blocked = False
            seen_opening = True
            rows.append(
                {
                    "kind": "opening",
                    "date": source.as_of_date,
                    "title": "ยกมาจากไฟล์" if (getattr(source, "source", None) or "count") == "excel" else "นับยอดยกมา",
                    "qty": source.qty,
                    "variance": source.variance,
                    "balance": running,
                    "balance_note": "",
                    "who": source.created_by or "ไม่ระบุชื่อ",
                    "role": "ผู้บันทึกยอด",
                    "at": source.created_at,
                    "note": source.note or "",
                    "events": [],
                }
            )
            for earlier in held:
                earlier_left = earlier["left"]
                if earlier_left is None:
                    blocked = True
                    earlier["balance"] = None
                    earlier["balance_note"] = "หยุดเพราะยังไม่กรอกจำนวนรับคืน"
                elif blocked or running is None:
                    earlier["balance"] = None
                    earlier["balance_note"] = "หยุดเพราะเที่ยวก่อนหน้ายังไม่กรอก"
                else:
                    running += earlier_left
                    earlier["balance"] = running
                    earlier["balance_note"] = ""
            held = []
            continue
        ticket = source
        left = drums_left(ticket)
        if not seen_opening:
            balance = None
            note = ""
        elif left is None:
            blocked = True
            balance = None
            note = "หยุดเพราะยังไม่กรอกจำนวนรับคืน"
        elif blocked or running is None:
            balance = None
            note = "หยุดเพราะเที่ยวก่อนหน้ายังไม่กรอก"
        else:
            running += left
            balance = running
            note = ""
        events = []
        for event in ticket.events or []:
            events.append(
                {
                    "at": event.created_at,
                    "who": (event.actor_name or "").strip() or "ไม่ระบุชื่อ",
                    "role": event.role or STEP_ROLE.get(event.step or ticket.step, ""),
                    "action": ACTION_LABEL.get(event.action, event.action or ""),
                    "note": event.note or "",
                    "step": event.step,
                }
            )
        rows.append(
            {
                "kind": "trip",
                "date": ticket.delivery_date,
                "time": ticket.delivery_time or "",
                "title": ticket.ticket_no,
                "ticket_id": ticket.id,
                "order": ticket.order_raw or ticket.order_doc or "",
                "item": ticket.item_name or "",
                "sent": D(ticket.sent_qty, Decimal("0")),
                "returned": None if ticket.returned_qty is None else D(ticket.returned_qty, Decimal("0")),
                "reject": D(ticket.reject_product_qty, Decimal("0")),
                "left": left,
                "balance": balance,
                "balance_note": note,
                "step": ticket.step,
                "step_label": STEP_LABEL.get(ticket.step, ""),
                "step_role": STEP_ROLE.get(ticket.step, ""),
                "who": "",
                "role": "",
                "at": None,
                "note": ticket.admin_note or ticket.remark or "",
                "events": events,
            }
        )
        if not seen_opening:
            held.append(rows[-1])
    return rows


def build_company_board(db, filters, page=1, per_page=20):
    """One row per company for the selected period. Ledger detail is loaded only for this page."""
    query = filtered_tickets(db, filters).order_by(None)
    waiting_expr = func.coalesce(func.sum(case((Ticket.returned_qty.is_(None), Ticket.sent_qty), else_=0)), 0)
    returned_expr = func.coalesce(func.sum(case((Ticket.returned_qty.isnot(None), Ticket.returned_qty), else_=0)), 0)
    still_expr = func.coalesce(
        func.sum(
            case(
                (
                    Ticket.returned_qty.isnot(None),
                    func.coalesce(Ticket.sent_qty, 0)
                    - func.coalesce(Ticket.returned_qty, 0)
                    - func.coalesce(Ticket.reject_product_qty, 0)
                    - func.coalesce(Ticket.reject_empty_qty, 0),
                ),
                else_=0,
            )
        ),
        0,
    )
    grouped_rows = (
        query.with_entities(
            Ticket.bp_code,
            func.max(Ticket.customer_name),
            func.max(Ticket.province),
            func.count(Ticket.id),
            func.coalesce(func.sum(Ticket.sent_qty), 0),
            returned_expr,
            waiting_expr,
            still_expr,
        )
        .group_by(Ticket.bp_code)
        .all()
    )
    rows = []
    for bp, name, province, trips, sent, returned, waiting, still in grouped_rows:
        rows.append(
            {
                "bp": bp or "unknown",
                "name": name or "ไม่ระบุลูกค้า",
                "province": province or "",
                "trips": int(trips or 0),
                "sent": D(sent, Decimal("0")),
                "returned": D(returned, Decimal("0")),
                "waiting": D(waiting, Decimal("0")),
                "still": D(still, Decimal("0")),
            }
        )
    rows.sort(key=lambda item: (-(item["waiting"] + item["still"]), -item["sent"], item["name"] or ""))
    total = len(rows)
    pages = max((total + per_page - 1) // per_page, 1)
    page = min(max(int(page or 1), 1), pages)
    start = (page - 1) * per_page
    visible = rows[start:start + per_page]
    if visible:
        owned = _company_tickets(db, filters, [row["bp"] for row in visible])
        grouped = defaultdict(list)
        for ticket in owned:
            grouped[ticket.bp_code or "unknown"].append(ticket)
        openings = opening_map(db)
        for row in visible:
            tickets = grouped.get(row["bp"], [])
            status = company_status(tickets, openings.get(row["bp"], []))
            row["balance"] = status["balance"]
            row["opening"] = status["opening"]
            row["blocked"] = status["blocked"]
            row["story"] = status["story"]
    return visible, page, pages, total, start


def build_company_dossier(db, bp_code, filters):
    tickets = _company_tickets(db, filters, [bp_code])
    openings = opening_map(db).get(bp_code, [])
    latest = _latest_plan(db)
    findings = company_findings(tickets, openings, latest)
    status = company_status(tickets, openings)
    name = tickets[-1].customer_name if tickets else (openings[-1].customer_name if openings else bp_code)
    province = next((ticket.province for ticket in reversed(tickets) if ticket.province), "")
    return {
        "bp": bp_code,
        "name": name,
        "province": province,
        "status": status,
        "findings": findings,
        "missing": [item for item in findings if item["kind"] == "missing"],
        "wrong": [item for item in findings if item["kind"] == "wrong"],
        "blank": [item for item in findings if item["kind"] == "blank"],
        "history": company_history(tickets, openings),
        "trips": len(tickets),
    }


def report_workbook(rows, totals, subtitle):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    columns = [
        ("วันที่", 14),
        ("เวลา", 10),
        ("เลขตั๋ว", 18),
        ("ลูกค้า", 28),
        ("รหัส BP", 16),
        ("จังหวัด", 16),
        ("เลขที่สั่ง", 18),
        ("สินค้า", 32),
        ("ชนิดถัง", 22),
        ("ส่ง", 10),
        ("รับคืน", 10),
        ("ตีคืนเต็มถัง", 14),
        ("ถังเสีย", 10),
        ("คงค้างเที่ยวนี้", 16),
        ("ขั้น", 8),
        ("ชื่อขั้น", 22),
        ("ผู้รับผิดชอบ", 14),
        ("สถานะ", 12),
        ("การส่ง", 14),
        ("ทะเบียน", 14),
        ("DO", 14),
        ("หมายเหตุฝ่ายขาย", 28),
        ("หมายเหตุ ERP", 28),
    ]
    book = Workbook()
    sheet = book.active
    sheet.title = "รายงานถัง"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.oddHeader.left.text = "รายงานถังหมุนเวียน"
    sheet.oddFooter.right.text = "หน้า &P / &N"

    title_font = Font(name="Calibri", size=16, bold=True, color="1C2430")
    sub_font = Font(name="Calibri", size=11, color="5E6A78")
    head_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=11, color="1C2430")
    head_fill = PatternFill("solid", fgColor="1C2430")
    alt_fill = PatternFill("solid", fgColor="F7F9FC")
    total_fill = PatternFill("solid", fgColor="E7EEF6")
    thin = Border(
        left=Side(style="thin", color="E4E9EF"),
        right=Side(style="thin", color="E4E9EF"),
        top=Side(style="thin", color="E4E9EF"),
        bottom=Side(style="thin", color="E4E9EF"),
    )
    last_col = get_column_letter(len(columns))
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(columns))
    sheet["A1"] = "รายงานถังหมุนเวียน"
    sheet["A1"].font = title_font
    sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(columns))
    sheet["A2"] = subtitle
    sheet["A2"].font = sub_font
    sheet.row_dimensions[1].height = 24
    sheet.row_dimensions[3].height = 8

    header_row = 4
    for index, (label, width) in enumerate(columns, start=1):
        cell = sheet.cell(header_row, index, label)
        cell.font = head_font
        cell.fill = head_fill
        cell.alignment = Alignment(vertical="center")
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.row_dimensions[header_row].height = 22
    sheet.freeze_panes = "A5"
    sheet.auto_filter.ref = f"A{header_row}:{last_col}{header_row + len(rows)}" if rows else f"A{header_row}:{last_col}{header_row}"
    sheet.print_title_rows = "1:4"
    sheet.page_setup.fitToWidth = 1
    sheet.sheet_view.showGridLines = False

    number_cols = {10, 11, 12, 13, 14}
    for offset, row in enumerate(rows):
        values = [
            row["date"],
            row["time"],
            row["ticket_no"],
            row["customer"],
            row["bp"],
            row["province"],
            row["order"],
            row["item"],
            row["drum"],
            float(row["sent"]),
            None if row["returned"] is None else float(row["returned"]),
            float(row["reject"]),
            float(row["damaged"]),
            None if row["left"] is None else float(row["left"]),
            row["step"],
            row["step_label"],
            row["step_role"],
            row["status"],
            row["dispatch"],
            row["plate"],
            row["do_number"],
            row["note"],
            row["ship_note"],
        ]
        excel_row = header_row + 1 + offset
        for index, value in enumerate(values, start=1):
            cell = sheet.cell(excel_row, index, value)
            cell.font = body_font
            cell.border = thin
            cell.alignment = Alignment(vertical="center")
            if index in number_cols and value is not None:
                cell.number_format = "#,##0"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            if index == 1 and value:
                cell.number_format = "DD/MM/YYYY"
            if offset % 2 == 1:
                cell.fill = alt_fill
            if index == 14 and value is not None and value < 0:
                cell.font = Font(name="Calibri", size=11, color="A32626")
        sheet.row_dimensions[excel_row].height = 18

    total_row = header_row + len(rows) + 1
    sheet.cell(total_row, 1, f"รวม {totals['count']} เที่ยว").font = Font(name="Calibri", size=11, bold=True, color="1C2430")
    for index, key in ((10, "sent"), (11, "returned"), (12, "reject"), (13, "damaged"), (14, "still")):
        cell = sheet.cell(total_row, index, float(totals[key]))
        cell.number_format = "#,##0"
        cell.font = Font(name="Calibri", size=11, bold=True, color="1C2430")
        cell.alignment = Alignment(horizontal="right")
    for index in range(1, len(columns) + 1):
        sheet.cell(total_row, index).fill = total_fill
        sheet.cell(total_row, index).border = thin
    sheet.oddHeader.center.text = subtitle[:80]
    return book


def _issue(severity, title, detail):
    return {"severity": severity, "title": title, "detail": detail, "items": [], "count": 0}


def _balance_after(ticket, openings):
    opening = opening_on(openings, ticket.bp_code, ticket.delivery_date)
    if opening is None or ticket.returned_qty is None:
        return None
    return D(opening.qty, Decimal("0")) + (drums_left(ticket) or Decimal("0"))


def customer_board(db, q="", province="", state="", sort="sent", page=1, per_page=24):
    """Customer cards from grouped trips, then the running balance for the visible page only."""
    waiting_expr = func.coalesce(func.sum(case((Ticket.returned_qty.is_(None), Ticket.sent_qty), else_=0)), 0)
    returned_expr = func.coalesce(func.sum(case((Ticket.returned_qty.isnot(None), Ticket.returned_qty), else_=0)), 0)
    sent_expr = func.coalesce(func.sum(Ticket.sent_qty), 0)
    left_expr = func.coalesce(
        func.sum(
            case(
                (
                    Ticket.returned_qty.isnot(None),
                    func.coalesce(Ticket.sent_qty, 0)
                    - func.coalesce(Ticket.returned_qty, 0)
                    - func.coalesce(Ticket.reject_product_qty, 0)
                    - func.coalesce(Ticket.reject_empty_qty, 0),
                ),
                else_=0,
            )
        ),
        0,
    )
    query = db.query(
        Ticket.bp_code,
        func.max(Ticket.customer_name),
        func.max(Ticket.province),
        func.count(Ticket.id),
        sent_expr,
        returned_expr,
        waiting_expr,
        left_expr,
    )
    if (q or "").strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Ticket.customer_name.like(like), Ticket.bp_code.like(like), Ticket.admin_note.like(like)))
    if province:
        query = query.filter(Ticket.province == province)
    raw = query.group_by(Ticket.bp_code).all()
    openings = opening_map(db)
    opened = set(openings.keys())
    ages = {}
    age_query = (
        db.query(Ticket.bp_code, func.min(Ticket.delivery_date))
        .filter(
            Ticket.delivery_date.isnot(None),
            or_(
                Ticket.returned_qty.is_(None),
                func.coalesce(Ticket.sent_qty, 0)
                - func.coalesce(Ticket.returned_qty, 0)
                - func.coalesce(Ticket.reject_product_qty, 0)
                - func.coalesce(Ticket.reject_empty_qty, 0)
                > 0,
            ),
        )
        .group_by(Ticket.bp_code)
    )
    today = date.today()
    for bp_code, oldest in age_query:
        if bp_code and oldest:
            ages[bp_code] = (today - oldest).days
    rows = []
    for bp, name, prov, trips, sent, returned, waiting, left in raw:
        if not bp:
            continue
        waiting_qty = D(waiting, Decimal("0"))
        active = latest_opening(openings, bp)
        if waiting_qty > 0:
            card_state = "wait"
            est_balance = None
        elif active is not None:
            card_state = "ready"
            est_balance = D(active.qty, Decimal("0")) + D(left, Decimal("0"))
        else:
            card_state = "nocount"
            est_balance = None
        rows.append(
            {
                "bp": bp,
                "name": name or bp,
                "province": prov or "",
                "trips": int(trips or 0),
                "sent": D(sent, Decimal("0")),
                "returned": D(returned, Decimal("0")),
                "waiting": waiting_qty,
                "balance": est_balance,
                "state": card_state,
                "age_days": ages.get(bp, 0),
            }
        )
    rows.extend(_opening_only_cards(db, rows, q, province, openings))
    rows = _split_branch_rows(db, rows, (q or "").strip())
    if state == "open":
        rows = [row for row in rows if row["state"] != "ready"]
    elif state in {"wait", "ready", "nocount"}:
        rows = [row for row in rows if row["state"] == state]
    if sort == "name":
        rows.sort(key=lambda row: row["name"] or "")
    elif sort == "balance":
        rows.sort(key=lambda row: (row.get("balance") is None, -(row.get("balance") or Decimal("0")), -row["waiting"], row["name"] or ""))
    elif sort == "age":
        rows.sort(key=lambda row: (-int(row.get("age_days") or 0), -row["waiting"], -(row.get("balance") or Decimal("0")), row["name"] or ""))
    elif sort == "wait":
        rows.sort(key=lambda row: (-row["waiting"], row["name"] or ""))
    elif sort == "trips":
        rows.sort(key=lambda row: (-row["trips"], row["name"] or ""))
    else:
        rows.sort(key=lambda row: (-row["sent"], row["name"] or ""))
    total = len(rows)
    pages = max((total + per_page - 1) // per_page, 1)
    page = min(max(int(page or 1), 1), pages)
    start = (page - 1) * per_page
    visible = rows[start:start + per_page]
    for row in visible:
        if row.get("branch_split"):
            continue
        card = ledger(db, row["bp"], openings)
        row["balance"] = card["balance"]
        row["blocked"] = card["blocked"]
        if card["blocked"]:
            row["state"] = "wait"
        elif card["balance"] is None:
            row["state"] = "nocount"
        else:
            row["state"] = "ready"
    peak = max((row["sent"] for row in rows), default=Decimal("0")) or Decimal("1")
    provinces = [name for (name,) in db.query(Ticket.province).distinct().order_by(Ticket.province) if name]
    return {
        "rows": visible,
        "provinces": provinces,
        "page": page,
        "pages": pages,
        "total": total,
        "start": 0 if total == 0 else start + 1,
        "end": min(start + per_page, total),
        "q": q or "",
        "province": province or "",
        "state": state or "",
        "sort": sort if sort in {"sent", "balance", "age", "wait", "trips", "name"} else "sent",
        "totals": {
            "customers": total,
            "sent": sum((row["sent"] for row in rows), Decimal("0")),
            "waiting": sum((row["waiting"] for row in rows), Decimal("0")),
            "open": sum(1 for row in rows if row["state"] != "ready"),
            "peak": peak,
        },
    }


def _split_branch_rows(db, rows, needle=""):
    codes = [row["bp"] for row in rows if row.get("bp")]
    if needle:
        like = f"%{needle}%"
        extra = [bp for (bp,) in db.query(CustomerBranch.bp_code).filter(CustomerBranch.name.like(like)).distinct() if bp]
        missing = [bp for bp in extra if bp not in set(codes)]
        for bp in missing:
            named = db.query(Ticket.customer_name, Ticket.province).filter(Ticket.bp_code == bp).first()
            opened = db.query(OpeningBalance.customer_name).filter(OpeningBalance.bp_code == bp).first()
            rows.append(
                {
                    "bp": bp,
                    "name": (named[0] if named and named[0] else None) or (opened[0] if opened else None) or bp,
                    "province": (named[1] if named and named[1] else "") or "",
                    "trips": 0,
                    "sent": Decimal("0"),
                    "returned": Decimal("0"),
                    "waiting": Decimal("0"),
                    "state": "ready",
                    "age_days": 0,
                }
            )
        codes = [row["bp"] for row in rows if row.get("bp")]
    if not codes:
        return rows
    grouped = defaultdict(list)
    for branch in db.query(CustomerBranch).filter(CustomerBranch.bp_code.in_(codes)).order_by(CustomerBranch.id):
        grouped[branch.bp_code].append(branch)
    openings = opening_map(db)
    wanted = needle.casefold()
    expanded = []
    for row in rows:
        row.setdefault("branch_id", None)
        row.setdefault("branch_name", "")
        row.setdefault("branch_split", False)
        branches = grouped.get(row["bp"], [])
        if len(branches) < 2:
            if branches:
                row["branch_id"] = branches[0].id
                row["branch_name"] = branches[0].name
            if wanted and row["branch_name"] and wanted not in row["branch_name"].casefold() and wanted not in (row["name"] or "").casefold() and wanted not in (row["bp"] or "").casefold():
                continue
            expanded.append(row)
            continue
        for branch in branches:
            if wanted and wanted not in branch.name.casefold() and wanted not in (row["name"] or "").casefold() and wanted not in (row["bp"] or "").casefold():
                continue
            card = ledger(db, row["bp"], openings, branch=branch)
            sent = returned = waiting = Decimal("0")
            for ticket in card["tickets"]:
                sent += D(ticket.sent_qty, Decimal("0"))
                if ticket.returned_qty is None:
                    waiting += D(ticket.sent_qty, Decimal("0"))
                else:
                    returned += D(ticket.returned_qty, Decimal("0"))
            if card["blocked"]:
                card_state = "wait"
            elif card["balance"] is None:
                card_state = "nocount"
            else:
                card_state = "ready"
            expanded.append(
                {
                    **row,
                    "branch_id": branch.id,
                    "branch_name": branch.name,
                    "branch_split": True,
                    "trips": len(card["tickets"]),
                    "sent": sent,
                    "returned": returned,
                    "waiting": waiting,
                    "balance": card["balance"],
                    "blocked": card["blocked"],
                    "state": card_state,
                }
            )
    return expanded


def _opening_only_cards(db, rows, q, province, openings=None):
    if openings is None:
        openings = opening_map(db)
    known = {row["bp"] for row in rows if row.get("bp")}
    query = db.query(OpeningBalance.bp_code, func.max(OpeningBalance.customer_name)).group_by(OpeningBalance.bp_code)
    if known:
        query = query.filter(~OpeningBalance.bp_code.in_(known))
    found = [(bp, name) for bp, name in query.all() if bp]
    if not found:
        return []
    wanted = (q or "").strip().lower()
    place = (province or "").strip()
    codes = [bp for bp, _name in found]
    plants = {}
    for line in db.query(OpeningLine).filter(OpeningLine.bp_code.in_(codes)).order_by(OpeningLine.id.desc()):
        plants.setdefault(line.bp_code, line)
    extra = []
    for bp, name in found:
        line = plants.get(bp)
        label = (line.customer_name if line and line.customer_name else name) or bp
        branch = (line.branch or "") if line else ""
        address = " ".join(part for part in (((line.address1 if line else "") or ""), ((line.address2 if line else "") or "")) if part)
        if wanted and wanted not in label.lower() and wanted not in bp.lower() and wanted not in branch.lower():
            continue
        if place and place not in branch and place not in address:
            continue
        active = latest_opening(openings, bp)
        extra.append(
            {
                "bp": bp,
                "name": label,
                "province": branch,
                "trips": 0,
                "sent": Decimal("0"),
                "returned": Decimal("0"),
                "waiting": Decimal("0"),
                "balance": D(active.qty, Decimal("0")) if active is not None else None,
                "state": "ready",
                "age_days": 0,
            }
        )
    return extra


def plant_for(db, bp_code):
    if not bp_code:
        return None
    return db.query(OpeningLine).filter(OpeningLine.bp_code == bp_code).order_by(OpeningLine.id.desc()).first()


def ingest_opening(db, file_bytes, original_name, uploaded_by=None):
    from opening_parser import parse_opening_workbook

    parsed = parse_opening_workbook(file_bytes, original_name)
    digest = hashlib.sha256(file_bytes).hexdigest()
    db.query(OpeningBatch).update({OpeningBatch.is_latest: False})
    batch = OpeningBatch(
        original_name=_clean_upload_name(original_name),
        stored_name="pending",
        file_hash=digest,
        uploaded_at=now(),
        uploaded_by=(uploaded_by or "")[:120] or None,
        as_of_date=parsed["as_of"],
        line_count=len(parsed["rows"]),
        drum_total=parsed["total"],
        is_latest=True,
    )
    db.add(batch)
    db.flush()
    for row in parsed["rows"]:
        db.add(
            OpeningLine(
                batch_id=batch.id,
                excel_row=row["excel_row"],
                bp_code=row["bp_code"],
                customer_name=row["customer_name"],
                address1=row["address1"],
                address2=row["address2"],
                branch=row["branch"],
                qty=row["qty"],
                last_txn=row["last_txn"],
            )
        )
    _apply_opening_rows(db, batch, parsed)
    missing = _opening_left_out(db, parsed)
    warnings = list(parsed["warnings"])
    if missing:
        sample = ", ".join(missing[:12])
        tail = f" และอีก {len(missing) - 12} ราย" if len(missing) > 12 else ""
        warnings.append(f"ลูกค้าที่เคยมีในไฟล์ยกยอดแต่ไม่มีในไฟล์นี้ {len(missing)} ราย ยอดเก่าถึงวันก่อนยังอยู่: {sample}{tail}")
    batch.warning_text = "\n".join(warnings)[:4000] or None
    OPENING_DIR.mkdir(parents=True, exist_ok=True)
    stored = f"{digest[:16]}-{batch.id}.xlsx"
    (OPENING_DIR / stored).write_bytes(file_bytes)
    batch.stored_name = stored
    return batch


def _apply_opening_rows(db, batch, parsed):
    as_of = parsed["as_of"]
    codes = [row["bp_code"] for row in parsed["rows"]]
    current = {}
    for start in range(0, len(codes), 400):
        chunk = codes[start : start + 400]
        found = (
            db.query(OpeningBalance)
            .filter(
                OpeningBalance.bp_code.in_(chunk),
                OpeningBalance.as_of_date == as_of,
                OpeningBalance.source == "excel",
            )
            .all()
        )
        for item in found:
            current[item.bp_code] = item
    if codes:
        (
            db.query(OpeningBalance)
            .filter(
                OpeningBalance.source == "excel",
                OpeningBalance.as_of_date == as_of,
                ~OpeningBalance.bp_code.in_(codes),
            )
            .delete(synchronize_session=False)
        )
    actor = batch.uploaded_by or "ไฟล์รายงาน"
    for row in parsed["rows"]:
        system_qty = balance_before(db, row["bp_code"], as_of)
        variance = None if system_qty is None else D(row["qty"]) - system_qty
        note = f"รายงานยอดคงค้าง ณ {as_of.strftime('%d/%m/%Y')}"
        existing = current.get(row["bp_code"])
        if existing:
            existing.customer_name = row["customer_name"]
            existing.qty = row["qty"]
            existing.system_qty_before = system_qty
            existing.variance = variance
            existing.note = note
            existing.created_by = actor
            existing.import_batch_id = batch.id
            existing.created_at = now()
            continue
        db.add(
            OpeningBalance(
                bp_code=row["bp_code"],
                customer_name=row["customer_name"],
                as_of_date=as_of,
                qty=row["qty"],
                system_qty_before=system_qty,
                variance=variance,
                note=note,
                created_by=actor,
                created_at=now(),
                source="excel",
                import_batch_id=batch.id,
            )
        )


def _opening_left_out(db, parsed):
    incoming = {row["bp_code"] for row in parsed["rows"]}
    older = (
        db.query(OpeningBalance.bp_code)
        .filter(OpeningBalance.source == "excel", OpeningBalance.as_of_date < parsed["as_of"])
        .distinct()
        .all()
    )
    return sorted({code for (code,) in older if code and code not in incoming})


def delete_opening_batch(db, batch):
    removed = (
        db.query(OpeningBalance)
        .filter(OpeningBalance.import_batch_id == batch.id, OpeningBalance.source == "excel")
        .delete(synchronize_session=False)
    )
    path = OPENING_DIR / (batch.stored_name or "")
    was_latest = batch.is_latest
    db.delete(batch)
    db.flush()
    if path.is_file():
        path.unlink()
    if was_latest:
        newest = db.query(OpeningBatch).order_by(OpeningBatch.uploaded_at.desc(), OpeningBatch.id.desc()).first()
        if newest:
            newest.is_latest = True
    return removed


def customer_directory(db):
    openings = opening_map(db)
    tickets = db.query(Ticket).order_by(Ticket.customer_name).all()
    grouped = {}
    for ticket in tickets:
        row = grouped.setdefault(
            ticket.bp_code,
            {
                "bp": ticket.bp_code,
                "name": ticket.customer_name or ticket.bp_code,
                "province": ticket.province,
                "sent": Decimal("0"),
                "returned": Decimal("0"),
                "waiting": Decimal("0"),
                "trips": 0,
                "balance": None,
                "blocked": False,
            },
        )
        row["trips"] += 1
        row["name"] = ticket.customer_name or row["name"]
        row["sent"] += D(ticket.sent_qty, Decimal("0"))
        if ticket.returned_qty is None:
            row["waiting"] += D(ticket.sent_qty, Decimal("0"))
        else:
            row["returned"] += D(ticket.returned_qty, Decimal("0"))
    for bp_code, row in grouped.items():
        card = ledger(db, bp_code, openings)
        row["balance"] = card["balance"]
        row["blocked"] = card["blocked"]
        row["opening"] = card["opening"].qty if card["opening"] else None
    rows = list(grouped.values())
    rows.sort(key=lambda row: ((row["balance"] is None), -(row["balance"] or 0), row["name"] or ""))
    return rows


def branch_key(name):
    return " ".join((name or "").split()).casefold()


def branches_for(db, bp_code):
    if not bp_code:
        return []
    return (
        db.query(CustomerBranch)
        .filter(CustomerBranch.bp_code == bp_code)
        .order_by(CustomerBranch.id)
        .all()
    )


def branch_of(db, branch_id):
    if not branch_id:
        return None
    return db.get(CustomerBranch, branch_id)


def ensure_branch(db, bp_code, name, created_by=None):
    clean = " ".join((name or "").split())[:120]
    if not bp_code or not clean:
        return None
    key = branch_key(clean)
    for row in branches_for(db, bp_code):
        if branch_key(row.name) == key:
            return row
    row = CustomerBranch(
        bp_code=bp_code,
        name=clean,
        created_by=(created_by or "")[:120] or None,
        created_at=now(),
    )
    db.add(row)
    db.flush()
    return row


def adopt_named_branches(db):
    """Turn branch text already saved on tickets into a reusable branch list."""
    pending = (
        db.query(Ticket)
        .filter(Ticket.bp_code.isnot(None), Ticket.branch_id.is_(None), Ticket.admin_note.isnot(None))
        .all()
    )
    changed = False
    for ticket in pending:
        clean = " ".join((ticket.admin_note or "").split())
        if not clean or len(clean) > 120:
            continue
        branch = ensure_branch(db, ticket.bp_code, clean, "จากตั๋ว")
        if branch is None:
            continue
        ticket.branch_id = branch.id
        ticket.admin_note = branch.name
        changed = True
    return changed


def _take_branch(db, ticket, form, actor):
    clean = " ".join((form.get("admin_note") or "").split())
    if not clean:
        return "ระบุสาขาที่ส่ง", None
    if len(clean) > 120:
        return "ชื่อสาขายาวเกิน 120 ตัวอักษร", None
    if not ticket.bp_code:
        return "ตั๋วนี้ไม่มีรหัสลูกค้า จึงยังผูกสาขาไม่ได้", None
    return None, ensure_branch(db, ticket.bp_code, clean, actor)


def ledger(db, bp_code, openings=None, branch=None):
    if openings is None:
        openings = opening_map(db)
    tickets = (
        db.query(Ticket)
        .filter(Ticket.bp_code == bp_code)
        .order_by(Ticket.delivery_date, Ticket.id)
        .all()
    )
    known = branches_for(db, bp_code) if branch is not None else []
    primary = known[0] if known else None
    is_primary = bool(branch and primary and primary.id == branch.id)
    if branch is not None:
        tickets = [
            ticket
            for ticket in tickets
            if ticket.branch_id == branch.id or (ticket.branch_id is None and is_primary)
        ]
    active = latest_opening(openings, bp_code)
    carries_opening = branch is None or is_primary or primary is None
    if branch is not None and not carries_opening:
        active = None
    rows = []
    if branch is not None and not carries_opening:
        running = Decimal("0")
    else:
        running = D(active.qty, Decimal("0")) if active else None
    blocked = False
    if active:
        rows.append(
            {
                "kind": "opening",
                "date": active.as_of_date,
                "qty": active.qty,
                "balance": running,
                "variance": active.variance,
                "note": active.note,
                "by": active.created_by,
                "source": getattr(active, "source", None) or "count",
            }
        )
    for ticket in tickets:
        left = drums_left(ticket)
        pending = left is None
        if pending or blocked or running is None:
            if pending:
                blocked = True
            rows.append(
                {
                    "kind": "trip",
                    "ticket": ticket,
                    "balance": None,
                    "before_count": False,
                    "left": left,
                    "pending": pending,
                    "blocked": blocked and not pending,
                }
            )
            continue
        running = running + left
        rows.append(
            {
                "kind": "trip",
                "ticket": ticket,
                "balance": running,
                "before_count": False,
                "left": left,
                "pending": False,
                "blocked": False,
            }
        )
    name = tickets[-1].customer_name if tickets else (active.customer_name if active else bp_code)
    if name == bp_code and branch is not None:
        named = db.query(Ticket.customer_name).filter(Ticket.bp_code == bp_code, Ticket.customer_name.isnot(None)).first()
        if named and named[0]:
            name = named[0]
    province = next((t.province for t in reversed(tickets) if t.province), None)
    if branch is not None and not carries_opening:
        opening_qty = Decimal("0")
        balance = None if blocked else running
    elif active is None:
        opening_qty = None
        balance = None
    else:
        opening_qty = D(active.qty, Decimal("0"))
        balance = None if blocked else running
    return {
        "bp": bp_code,
        "name": name,
        "province": province,
        "opening": active,
        "opening_qty": opening_qty,
        "openings": openings.get(bp_code, []),
        "rows": rows,
        "balance": balance,
        "blocked": blocked,
        "tickets": tickets,
        "branch": branch,
        "branch_name": branch.name if branch else "",
        "carries_opening": carries_opening and active is not None,
    }


def balance_before(db, bp_code, as_of):
    """Balance at the start of as_of, before that day's deliveries."""
    openings = opening_map(db)
    prior = [row for row in openings.get(bp_code, []) if row.as_of_date < as_of]
    if not prior:
        return None
    start = prior[-1]
    running = D(start.qty, Decimal("0"))
    tickets = (
        db.query(Ticket)
        .filter(Ticket.bp_code == bp_code, Ticket.delivery_date >= start.as_of_date, Ticket.delivery_date < as_of)
        .order_by(Ticket.delivery_date, Ticket.id)
        .all()
    )
    for ticket in tickets:
        if trip_is_before_opening(start, ticket.delivery_date):
            continue
        left = drums_left(ticket)
        if left is None:
            return None
        running += left
    return running


AUDIT_LABEL = {
    "login": "เข้าสู่ระบบ",
    "login-fail": "เข้าสู่ระบบไม่สำเร็จ",
    "login-blocked": "บัญชีถูกระงับแล้วพยายามเข้า",
    "logout": "ออกจากระบบ",
    "register": "สมัครบัญชี",
    "password": "เปลี่ยนรหัสผ่าน",
    "user-add": "เพิ่มผู้ใช้",
    "user-update": "แก้ผู้ใช้",
    "user-delete": "ลบผู้ใช้",
    "import-file": "นำเข้าไฟล์แผน",
    "replace-file": "แทนที่ไฟล์ในรอบเดิม",
    "rename-file": "แก้ชื่อรอบไฟล์",
    "delete-batch": "ลบรอบไฟล์",
    "admit-line": "ให้นับถัง",
    "close-period": "ปิดงวด",
    "opening": "บันทึกยอดยกมา",
    "import-opening": "นำเข้ายอดยกมา",
    "delete-opening": "ลบไฟล์ยอดยกมา",
    "slip-read": "อ่านใบส่งสินค้า",
    "plate-read": "อ่านทะเบียนรถ",
    "mismatch-clear": "รับทราบค่าไม่ตรง",
    "ticket-photo": "แนบหลักฐาน",
    "ticket-photo-remove": "ลบหลักฐาน",
    "ticket-release": "ส่งต่อคลัง",
    "ticket-plan": "บันทึกแผนไว้ก่อน",
    "ticket-branch": "แก้สาขา",
    "ticket-accept": "ยืนยันขั้นงาน",
    "ticket-reject": "ส่งกลับ",
    "ticket-save": "บันทึกฉบับร่าง",
    "ticket-correct": "แก้จำนวน",
    "ticket-recall": "ดึงกลับฝ่ายขาย",
    "ticket-dispatch": "เปลี่ยนสถานะการส่ง",
    "ticket-ack": "รับทราบปิดงาน",
    "admin-ticket-edit": "ผู้ดูแลแก้ข้อมูลตั๋ว",
    "admin-event-edit": "ผู้ดูแลแก้ประวัติขั้นงาน",
    "admin-event-delete": "ผู้ดูแลลบประวัติขั้นงาน",
    "admin-opening-edit": "ผู้ดูแลแก้ยอดยกมา",
    "admin-opening-delete": "ผู้ดูแลลบยอดยกมา",
    "admin-lock-edit": "ผู้ดูแลแก้งวดปิดบัญชี",
    "admin-lock-delete": "ผู้ดูแลปลดล็อกงวดปิดบัญชี",
    "admin-branch-edit": "ผู้ดูแลแก้ชื่อสาขา",
    "admin-branch-delete": "ผู้ดูแลลบสาขา",
    "admin-line-edit": "ผู้ดูแลแก้แถวแผนส่ง",
}


def write_audit(db, actor, role, action, target, note="", user_id=None, entity="", entity_id="", href="", ip=""):
    db.add(
        AuditLog(
            actor_name=(actor or "")[:120] or None,
            role=(role or "")[:40] or None,
            user_id=user_id,
            action=(action or "")[:40],
            target=(target or "")[:180] or None,
            note=(note or "")[:2000] or None,
            entity=(entity or "")[:40] or None,
            entity_id=(str(entity_id) if entity_id not in (None, "") else "")[:40] or None,
            href=(href or "")[:180] or None,
            ip=(ip or "")[:64] or None,
            created_at=now(),
        )
    )


def _notice_plan(ticket, action):
    """Who should hear about this trip, and where the link should open."""
    office = f"/tickets/{ticket.id}"
    driver = f"/field/{ticket.id}?role=driver"
    customer = f"/field/{ticket.id}?role=customer"
    if action == "branch":
        if ticket.step < 3:
            return []
        return [
            (("sc",), "สาขาที่ส่งถูกแก้", office),
            (("ship",), "สาขาที่ส่งถูกแก้", driver),
        ]
    if action in {"plan", "save", "correct", "dispatch"}:
        return []
    if action == "recall":
        return [(("sc",), "ฝ่ายขายดึงเที่ยวกลับ", office)]
    if ticket.status == "exception":
        sent_back = {
            1: (("sale",), "เที่ยวถูกส่งกลับฝ่ายขาย", office),
            2: (("sale",), "เที่ยวถูกส่งกลับฝ่ายขาย", office),
            3: (("sc",), "คนขับส่งกลับให้คลังตรวจใหม่", office),
            4: (("ship",), "เที่ยวถูกส่งกลับให้คนขับ", driver),
        }
        hit = sent_back.get(ticket.step)
        return [hit] if hit else []
    if ticket.step == 3:
        return [(("sc",), "ถึงคิวคลังตรวจจำนวน", office)]
    if ticket.step == 4:
        return [(("ship",), "ถึงคิวคนขับบันทึกถังคืน", driver)]
    if ticket.step == 5:
        return [(("customer",), "ถึงคิวลูกค้าตรวจรับ", customer)]
    if ticket.step == 6:
        return [(("sc",), "ถึงคิวคลังรับถังคืน", office)]
    if ticket.step == 7:
        return [(("sale",), "ถึงคิวฝ่ายขายรับทราบปิดงาน", office)]
    if ticket.step >= 8:
        return [(("sale",), "ปิดงานเที่ยวนี้แล้ว", office)]
    return []


def notify_users(db, people, title, body, href, kind="trip", ticket_id=None, skip_id=None):
    seen = set()
    for person in people:
        if not person or not person.active or person.id in seen:
            continue
        if skip_id and person.id == skip_id:
            continue
        seen.add(person.id)
        db.add(
            Notification(
                user_id=person.id,
                kind=(kind or "trip")[:20],
                title=(title or "")[:120],
                body=(body or "")[:240] or None,
                href=(href or "")[:180] or None,
                ticket_id=ticket_id,
                created_at=now(),
            )
        )


def follow_ticket(db, ticket, before_step, action, user, ip="", actor_name="", actor_role=""):
    """Write the detailed trail and tell the next owner. Skips the person who just acted."""
    action = (action or "save").strip()
    write_audit(
        db,
        user.display_name if user else (actor_name or ""),
        user.role if user else (actor_role or ""),
        f"ticket-{action}"[:40],
        ticket.ticket_no,
        f"ขั้น {before_step} → {ticket.step} {STEP_LABEL.get(ticket.step, '')} · {ticket.customer_name or 'ไม่ระบุลูกค้า'} · ส่ง {qty_text(ticket.sent_qty)} · รับคืน {qty_text(ticket.returned_qty)}",
        user_id=user.id if user else None,
        entity="ticket",
        entity_id=ticket.id,
        href=f"/tickets/{ticket.id}",
        ip=ip,
    )
    body = f"{ticket.customer_name or 'ไม่ระบุลูกค้า'} · {ticket.ticket_no} · ส่ง {qty_text(ticket.sent_qty)} ถัง"
    skip = user.id if user else None
    for roles, title, href in _notice_plan(ticket, action):
        people = db.query(User).filter(User.active.is_(True), User.role.in_(roles)).all()
        if "customer" in roles:
            people = [person for person in people if person.role != "customer" or person.bp_code == ticket.bp_code]
        notify_users(db, people, title, body, href, ticket_id=ticket.id, skip_id=skip)


def notify_import(db, batch, skip_id=None):
    people = db.query(User).filter(User.role == "sale", User.active.is_(True)).all()
    notify_users(
        db,
        people,
        "มีไฟล์แผนใหม่",
        f"รอบ #{batch.id} · {batch.drum_count or 0} เที่ยวถัง รอฝ่ายขายส่งต่อคลัง",
        "/tickets?lane=sale",
        kind="file",
        skip_id=skip_id,
    )


def notify_admins(db, title, body, href, skip_id=None):
    people = db.query(User).filter(User.role == "admin", User.active.is_(True)).all()
    notify_users(db, people, title, body, href, kind="user", skip_id=skip_id)


def recent_audits(db, limit=40):
    return db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()


def latest_lock(db, bp_code):
    if not bp_code:
        return None
    return (
        db.query(PeriodLock)
        .filter(PeriodLock.bp_code == bp_code)
        .order_by(PeriodLock.through_date.desc(), PeriodLock.id.desc())
        .first()
    )


def close_period(db, bp_code, through_date, locked_by, note, user_id=None, ip=""):
    reason = (note or "").strip()
    if len(reason) < 4:
        raise ValueError("กรอกเหตุผลที่ปิดงวดอย่างน้อยสั้นๆ")
    if not (locked_by or "").strip():
        raise ValueError("กรอกชื่อผู้ปิดงวด")
    row = PeriodLock(
        bp_code=bp_code,
        through_date=through_date,
        locked_by=locked_by.strip()[:120],
        note=reason,
        created_at=now(),
    )
    db.add(row)
    write_audit(
        db,
        locked_by,
        "",
        "close-period",
        bp_code,
        f"ปิดถึง {thai_day(through_date)} · {reason}",
        user_id=user_id,
        entity="period",
        entity_id=bp_code,
        href=f"/stock/{bp_code}",
        ip=ip,
    )
    return row


def period_lock_error(db, ticket, form):
    """A closed period can still be edited, but only with a written reason."""
    lock = latest_lock(db, ticket.bp_code if ticket else None)
    if lock is None or not ticket or not ticket.delivery_date or ticket.delivery_date > lock.through_date:
        return None
    reason = (form.get("adjust_reason") or "").strip()
    if len(reason) < 4:
        return f"ปิดงวดของลูกค้านี้ถึง {thai_day(lock.through_date)} แล้ว ถ้าต้องแก้ ให้กรอกเหตุผลการปรับปรุง"
    return None


def _with_adjust_note(form, note):
    reason = (form.get("adjust_reason") or "").strip()
    if not reason:
        return note
    prefix = f"ปรับปรุงหลังปิดงวด: {reason}"
    return f"{prefix} · {note}" if note else prefix


def build_statement(db, bp_code, date_from, date_to, branch=None):
    """Running card for one company, limited to a date window. Balance stays cumulative."""
    card = ledger(db, bp_code, branch=branch)
    brought = Decimal("0") if (branch is not None and not card["carries_opening"]) else None
    rows = []
    blocked = None
    for row in card["rows"]:
        if row["kind"] == "opening":
            when = row["date"]
            if date_from and when and when >= date_from and (not date_to or when <= date_to):
                rows.append(row)
            elif row.get("balance") is not None and (not date_from or not when or when < date_from):
                brought = row["balance"]
            continue
        trip = row["ticket"]
        day = trip.delivery_date
        before = bool(date_from and day and day < date_from)
        after = bool(date_to and day and day > date_to)
        if before:
            if row.get("balance") is not None:
                brought = row["balance"]
            if row.get("pending") and blocked is None:
                blocked = trip
            continue
        if after:
            continue
        rows.append(row)
        if row.get("pending") and blocked is None:
            blocked = trip
    closing = None
    if blocked is None:
        for row in reversed(rows):
            if row.get("balance") is not None:
                closing = row["balance"]
                break
        if closing is None:
            closing = brought
    return {
        "card": card,
        "rows": rows,
        "brought": brought,
        "closing": closing,
        "blocked": blocked,
        "date_from": date_from,
        "date_to": date_to,
    }


def save_opening(db, bp_code, as_of, qty, note, created_by, customer_name):
    system_qty = balance_before(db, bp_code, as_of)
    variance = None if system_qty is None else D(qty) - system_qty
    row = OpeningBalance(
        bp_code=bp_code,
        customer_name=customer_name,
        as_of_date=as_of,
        qty=qty,
        system_qty_before=system_qty,
        variance=variance,
        note=note,
        created_by=created_by,
        created_at=now(),
    )
    db.add(row)
    return row


def _hold_reason(form, dispatch):
    if dispatch not in {"hold", "skip"}:
        return None, ""
    reason = " ".join((form.get("hold_reason") or "").split())
    if len(reason) < 4:
        return "ระงับหรือไม่ส่งวันนี้ ต้องใส่เหตุผลสั้นๆ", ""
    return None, reason[:200]


def notice_still_due(note, ticket):
    """Unread, and the trip is still sitting on the step this notice was about."""
    if note.read_at is not None:
        return False
    title = note.title or ""
    if not note.ticket_id:
        return True
    if ticket is None:
        return False
    if title == "เที่ยวถูกส่งกลับฝ่ายขาย":
        return (ticket.step or 0) <= 2 and ticket.status == "exception"
    if title == "คนขับส่งกลับให้คลังตรวจใหม่":
        return ticket.step == 3 and ticket.status == "exception"
    if title == "เที่ยวถูกส่งกลับให้คนขับ":
        return ticket.step == 4 and ticket.status == "exception"
    step = {
        "ถึงคิวคลังตรวจจำนวน": 3,
        "ถึงคิวคนขับบันทึกถังคืน": 4,
        "ถึงคิวลูกค้าตรวจรับ": 5,
        "ถึงคิวคลังรับถังคืน": 6,
        "ถึงคิวฝ่ายขายรับทราบปิดงาน": 7,
    }.get(title)
    if step is None:
        return False
    if ticket.status == "closed" or ticket.step != step:
        return False
    if step <= 6 and (ticket.dispatch or "send") != "send":
        return False
    return True


def live_notice_count(db, user_id):
    rows = (
        db.query(Notification, Ticket)
        .outerjoin(Ticket, Ticket.id == Notification.ticket_id)
        .filter(Notification.user_id == user_id, Notification.read_at.is_(None))
        .all()
    )
    return sum(1 for note, ticket in rows if notice_still_due(note, ticket))


def period_checklist(db, bp_code, through):
    """Trips that are still open, and a negative card, before a period may close."""
    rows = (
        db.query(Ticket)
        .filter(
            Ticket.bp_code == bp_code,
            Ticket.delivery_date.isnot(None),
            Ticket.delivery_date <= through,
            Ticket.status != "closed",
            Ticket.step < 8,
            Ticket.dispatch == "send",
        )
        .order_by(Ticket.delivery_date, Ticket.id)
        .all()
    )
    blank = [row for row in rows if row.returned_qty is None and (row.step or 0) >= 4]
    card = ledger(db, bp_code)
    balance = card.get("balance")
    return {
        "open": rows[:12],
        "open_count": len(rows),
        "blank": blank[:12],
        "blank_count": len(blank),
        "negative": balance is not None and balance < 0,
        "balance": balance,
        "name": card.get("name") or bp_code,
    }


def apply_ticket_action(db, ticket, form):
    blocked = period_lock_error(db, ticket, form)
    if blocked:
        return blocked
    action = (form.get("action") or "save").strip()
    role = (form.get("role") or "ฝ่ายขาย").strip()
    actor = (form.get("actor_name") or "").strip()
    note = _with_adjust_note(form, (form.get("note") or "").strip())
    if action in {"plan", "release"}:
        if not actor:
            return "กรอกชื่อผู้บันทึก"
        dispatch = (form.get("dispatch") or "send").strip()
        if dispatch not in DISPATCH_LABEL:
            return "เลือกสถานะการส่ง"
        if action == "plan" and ticket.step > 2:
            return "ส่งต่อคลังแล้ว ให้กดแก้สาขา"
        if action == "release" and ticket.step > 2:
            return "ส่งต่อคลังไปแล้ว"
        if action == "release" and dispatch != "send":
            return "สถานะนี้ไม่ส่งเข้าคลัง"
        clean_branch = " ".join((form.get("admin_note") or "").split())
        hold_problem, hold_reason = _hold_reason(form, dispatch)
        if hold_problem:
            return hold_problem
        needs_branch = action == "release" or dispatch == "send"
        if needs_branch or clean_branch:
            problem, branch = _take_branch(db, ticket, form, actor)
            if problem:
                return problem
            ticket.branch_id = branch.id
            ticket.admin_note = branch.name
        before_step = ticket.step
        started_at = _step_entered_at(ticket)
        ticket.dispatch = dispatch
        if action == "release":
            ticket.step = 3
        ticket.updated_at = now()
        db.add(_event(
            ticket,
            "accept" if action == "release" else "plan",
            "ฝ่ายขาย",
            actor,
            "ส่งต่อให้คลังตรวจจำนวน" if action == "release" else (f"{DISPATCH_LABEL[dispatch]} · {hold_reason}" if hold_reason else (ticket.admin_note or DISPATCH_LABEL[dispatch])),
            from_step=before_step,
            to_step=ticket.step,
            started_at=started_at if action == "release" else None,
        ))
        return None
    if action == "dispatch":
        if not actor:
            return "กรอกชื่อผู้บันทึก"
        if ticket.step < 3 or ticket.step >= 8 or ticket.status == "closed":
            return "เปลี่ยนสถานะการส่งได้เฉพาะเที่ยวที่ยังไม่ปิด"
        dispatch = (form.get("dispatch") or "").strip()
        if dispatch not in DISPATCH_LABEL:
            return "เลือกสถานะการส่ง"
        clean_branch = " ".join((form.get("admin_note") or "").split())
        hold_problem, hold_reason = _hold_reason(form, dispatch)
        if hold_problem:
            return hold_problem
        if dispatch == "send" or clean_branch:
            problem, branch = _take_branch(db, ticket, form, actor)
            if problem:
                return problem
            ticket.branch_id = branch.id
            ticket.admin_note = branch.name
        ticket.dispatch = dispatch
        ticket.updated_at = now()
        db.add(_event(ticket, "dispatch", "ฝ่ายขาย", actor, f"{DISPATCH_LABEL[dispatch]} · {hold_reason}" if hold_reason else DISPATCH_LABEL[dispatch]))
        return None
    if action == "recall":
        if not actor:
            return "กรอกชื่อผู้บันทึก"
        if ticket.step != 3:
            return "ดึงกลับได้เฉพาะตอนคลังยังไม่ยืนยันจ่าย"
        before_step = ticket.step
        ticket.step = 2
        ticket.status = "open"
        ticket.updated_at = now()
        db.add(_event(ticket, "recall", "ฝ่ายขาย", actor, "ดึงกลับมาก่อนคลังยืนยันจ่าย", from_step=before_step, to_step=2))
        return None
    if action == "ack":
        if not actor:
            return "กรอกชื่อผู้บันทึก"
        if ticket.step != 7:
            return "ยังไม่ถึงขั้นให้ฝ่ายขายรับทราบ"
        before_step = ticket.step
        ticket.step = 8
        ticket.status = "closed"
        ticket.updated_at = now()
        db.add(_event(ticket, "ack", "ฝ่ายขาย", actor, "รับทราบการปิดงาน", from_step=before_step, to_step=8))
        return None
    if action == "branch":
        if not actor:
            return "กรอกชื่อผู้บันทึก"
        if ticket.step >= 8 or ticket.status == "closed":
            return "เที่ยวนี้ปิดแล้ว แก้สาขาไม่ได้"
        problem, branch = _take_branch(db, ticket, form, actor)
        if problem:
            return problem
        if ticket.branch_id == branch.id:
            return "สาขายังเป็นคำเดิม"
        previous = ticket.admin_note
        ticket.branch_id = branch.id
        ticket.admin_note = branch.name
        ticket.updated_at = now()
        detail = f"จาก {previous} เป็น {branch.name}" if previous else branch.name
        db.add(_event(ticket, "branch", "ฝ่ายขาย", actor, detail))
        return None
    if action in {"accept", "reject", "correct"} and not actor:
        return "กรอกชื่อผู้บันทึก"
    if action in {"reject", "correct"} and not note:
        return "ระบุเหตุผลสั้นๆ"
    if action == "correct" and (ticket.step >= 8 or ticket.status == "closed"):
        return "เที่ยวนี้ปิดแล้ว แก้จำนวนไม่ได้"

    _apply_numbers(ticket, form)
    _store_reject_note(ticket, form)
    problem = _full_reject_note(ticket, form, action) or _empty_reject_note(ticket, form, action) or _reject_photo(ticket, action) or _count_problems(ticket, require_return=action == "accept" and ticket.step in {4, 5, 6})
    if problem:
        return problem
    if action == "correct":
        if D(ticket.sent_qty) != D(ticket.excel_sent_qty):
            ticket.sent_adjusted = True
        sync_ticket_mismatches(db, ticket)
        db.add(_event(ticket, "correct", role, actor, note or "แก้จำนวน"))
        ticket.updated_at = now()
        return None

    if action == "save":
        sync_ticket_mismatches(db, ticket)
        ticket.updated_at = now()
        db.add(_event(ticket, "save", role, actor or role, note or "บันทึกฉบับร่าง"))
        return None

    if action == "accept":
        before_step = ticket.step
        missing = capture_required(ticket, before_step)
        if missing:
            return missing
        started_at = _step_entered_at(ticket)
        if ticket.step == 4 and not (ticket.driver_phone or "").strip():
            return "กรอกเบอร์สำหรับส่งลิงก์ให้ลูกค้า"
        if ticket.step == 4 and _noted(note, ticket):
            ticket.remark = _noted(note, ticket)
        if ticket.step == 3:
            ticket.warehouse_name = ticket.warehouse_name or actor
            ticket.sent_adjusted = True
        if ticket.step == 4:
            ticket.driver_name = ticket.driver_name or actor
        if ticket.step == 5:
            ticket.customer_signer = actor
        if ticket.step == 6:
            _mark_closed(db, ticket, actor, role or "SC", from_step=before_step, started_at=started_at)
            return None
        if ticket.step < 6:
            ticket.step += 1
            ticket.status = "open"
        ticket.updated_at = now()
        db.add(_event(
            ticket,
            "accept",
            role,
            actor,
            _noted(note, ticket) or f"ยืนยันขั้น {STEP_LABEL.get(before_step, '')}",
            from_step=before_step,
            to_step=ticket.step,
            started_at=started_at,
        ))
        clear_ticket_mismatches(db, ticket)
        return None

    if action == "reject":
        before_step = ticket.step
        started_at = _step_entered_at(ticket)
        ticket.status = "exception"
        if ticket.step in {5, 6}:
            ticket.step = 4
        elif ticket.step > 1:
            ticket.step -= 1
        ticket.updated_at = now()
        sync_ticket_mismatches(db, ticket)
        db.add(_event(
            ticket,
            "reject",
            role,
            actor,
            note,
            from_step=before_step,
            to_step=ticket.step,
            started_at=started_at,
        ))
        return None
    return "ไม่รู้จักคำสั่งนี้"


FIELD_STEP = {"out": 3, "driver": 4, "customer": 5, "in": 6}


def apply_field_action(db, ticket, form):
    """Record a count from the yard without walking the office steps first."""
    blocked = period_lock_error(db, ticket, form)
    if blocked:
        return blocked
    field_role = (form.get("field_role") or "").strip()
    action = (form.get("action") or "accept").strip()
    actor = (form.get("actor_name") or "").strip()
    note = _with_adjust_note(form, (form.get("note") or "").strip())
    if field_role not in FIELD_STEP:
        return "เลือกหน้าที่ก่อนบันทึก"
    if ticket.dispatch != "send":
        return "เที่ยวนี้ถูกระงับหรือไม่ส่งวันนี้ หน้างานไม่รับบันทึก"
    if ticket.step != FIELD_STEP[field_role]:
        return "ยังไม่ถึงคิวนี้"
    if not actor:
        return "กรอกชื่อผู้บันทึก"
    if action == "reject" and not note:
        return "ระบุเหตุผลที่ส่งกลับ"
    _apply_numbers(ticket, form)
    _store_reject_note(ticket, form)
    problem = _full_reject_note(ticket, form, action) or _empty_reject_note(ticket, form, action) or _reject_photo(ticket, action) or _count_problems(
        ticket,
        require_return=action == "accept" and field_role in {"driver", "customer", "in"},
    )
    if problem:
        return problem

    role_name = {"out": "SC", "driver": "พขร.", "customer": "ลูกค้า", "in": "SC"}[field_role]
    before_step = ticket.step
    if action == "accept":
        missing = capture_required(ticket, before_step)
        if missing:
            return missing
    started_at = _step_entered_at(ticket)
    if field_role == "out":
        ticket.warehouse_name = actor
        ticket.sent_adjusted = True
        if action == "reject":
            ticket.status = "exception"
            ticket.step = 2
            ticket.updated_at = now()
            sync_ticket_mismatches(db, ticket)
            db.add(_event(ticket, "reject", role_name, actor, note, from_step=before_step, to_step=ticket.step, started_at=started_at))
            return None
        ticket.step = 4
        ticket.status = "open"
    elif field_role == "driver":
        if action == "accept" and not (ticket.driver_phone or "").strip():
            return "กรอกเบอร์สำหรับส่งลิงก์ให้ลูกค้า"
        ticket.driver_name = actor
        if _noted(note, ticket):
            ticket.remark = _noted(note, ticket)
        if action == "reject":
            ticket.status = "exception"
            ticket.step = 3
        else:
            ticket.status = "open"
            if ticket.step < 5:
                ticket.step = 5
    elif field_role == "customer":
        ticket.customer_signer = actor
        if action == "reject":
            ticket.status = "exception"
            ticket.step = 4
        else:
            ticket.status = "open"
            if ticket.step < 6:
                ticket.step = 6
    else:
        ticket.warehouse_name = actor
        if action == "reject":
            ticket.status = "exception"
            ticket.step = 4
            ticket.updated_at = now()
            sync_ticket_mismatches(db, ticket)
            db.add(_event(ticket, "reject", role_name, actor, note or "บันทึกจากหน้างาน", from_step=before_step, to_step=ticket.step, started_at=started_at))
            return None
        _mark_closed(db, ticket, actor, role_name, from_step=before_step, started_at=started_at)
        return None
    ticket.updated_at = now()
    db.add(_event(
        ticket,
        "reject" if action == "reject" else "accept",
        role_name,
        actor,
        _noted(note, ticket) or "บันทึกจากหน้างาน",
        from_step=before_step,
        to_step=ticket.step,
        started_at=started_at,
    ))
    if action == "accept":
        clear_ticket_mismatches(db, ticket)
    else:
        sync_ticket_mismatches(db, ticket)
    return None


def _mark_closed(db, ticket, actor, role, from_step=6, started_at=None):
    stamp = now()
    enter = started_at or _step_entered_at(ticket)
    ticket.warehouse_name = ticket.warehouse_name or actor
    ticket.step = 7
    ticket.status = "open"
    ticket.updated_at = stamp
    db.add(_event(ticket, "accept", role, actor, "คลังรับคืนยืนยันยอด รอฝ่ายขายรับทราบ", from_step=from_step, to_step=7, started_at=enter, created_at=stamp))
    clear_ticket_mismatches(db, ticket)


def _noted(note, ticket):
    extras = []
    product = (ticket.reject_product_note or "").strip()
    if product:
        extras.append(f"ตีคืนสินค้าเต็มถัง: {product}")
    damaged = (getattr(ticket, "reject_empty_note", None) or "").strip()
    if damaged:
        extras.append(f"ถังเปล่าแตกหรือสกปรก: {damaged}")
    parts = [part for part in ((note or "").strip(), *extras) if part]
    return " · ".join(parts)


def _store_named_note(ticket, form, form_key, qty_attr, note_attr):
    if form_key not in form:
        return
    if D(getattr(ticket, qty_attr), Decimal("0")) > 0:
        setattr(ticket, note_attr, (form.get(form_key) or "").strip() or None)
        return
    setattr(ticket, note_attr, None)


def _store_reject_note(ticket, form):
    _store_named_note(ticket, form, "reject_product_note", "reject_product_qty", "reject_product_note")
    _store_named_note(ticket, form, "reject_empty_note", "reject_empty_qty", "reject_empty_note")


def _full_reject_note(ticket, form, action):
    if action == "reject":
        return None
    if D(ticket.reject_product_qty, Decimal("0")) <= 0:
        return None
    if "reject_product_note" in form:
        text = (form.get("reject_product_note") or "").strip()
    else:
        text = (form.get("note") or "").strip()
    if text:
        return None
    return "ตีคืนสินค้าเต็มถังต้องใส่หมายเหตุ"


def _empty_reject_note(ticket, form, action):
    if action == "reject":
        return None
    if D(ticket.reject_empty_qty, Decimal("0")) <= 0:
        return None
    if "reject_empty_note" in form:
        text = (form.get("reject_empty_note") or "").strip()
    else:
        text = (form.get("note") or "").strip()
    if text:
        return None
    return "ถังเปล่าแตกหรือสกปรกต้องใส่หมายเหตุ"


_PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".webm", ".mov")


def _ticket_has_photo(ticket):
    for photo in ticket.photos or []:
        path = (getattr(photo, "rel_path", None) or "").lower()
        if path.endswith(_PHOTO_SUFFIXES):
            return True
    return False


def _reject_photo(ticket, action):
    if action == "reject":
        return None
    if D(ticket.reject_product_qty, Decimal("0")) <= 0 and D(ticket.reject_empty_qty, Decimal("0")) <= 0:
        return None
    if _ticket_has_photo(ticket):
        return None
    return "มียอดตีคืนหรือถังเสีย ต้องมีรูปหรือวิดีโอก่อนยืนยันรับยอด"


def _count_problems(ticket, require_return):
    """Reject counts that would close a trip or break the stock card."""
    if require_return and ticket.returned_qty is None:
        return "กรอกจำนวนถังเปล่าที่รับคืน ถ้าไม่มีให้ใส่ 0"
    sent = D(ticket.sent_qty, Decimal("0"))
    rejected = D(ticket.reject_product_qty, Decimal("0"))
    damaged = D(ticket.reject_empty_qty, Decimal("0"))
    if rejected > sent:
        return "ตีคืนเต็มถังมากกว่าจำนวนที่ส่งเที่ยวนี้"
    if damaged > 0 and ticket.returned_qty is None:
        return "กรอกจำนวนถังเปล่าที่รับคืนก่อนบันทึกถังแตก ถ้าไม่มีถังสมบูรณ์ให้ใส่ 0"
    return None


def _apply_numbers(ticket, form):
    decimal_fields = {
        "sent_qty": "sent_qty",
        "returned_qty": "returned_qty",
        "reject_product_qty": "reject_product_qty",
        "reject_empty_qty": "reject_empty_qty",
    }
    for form_key, attr in decimal_fields.items():
        if form_key not in form:
            continue
        raw = (form.get(form_key) or "").strip()
        if raw == "":
            if attr == "returned_qty":
                ticket.returned_qty = None
            continue
        try:
            value = Decimal(raw)
        except InvalidOperation:
            raise ValueError("กรอกจำนวนเป็นตัวเลข")
        if not value.is_finite():
            raise ValueError("กรอกจำนวนเป็นตัวเลข")
        if value < 0:
            raise ValueError("จำนวนต้องไม่ติดลบ")
        setattr(ticket, attr, value)
    for attr in ("plate", "do_number", "remark", "driver_phone", "supervisor_name", "warehouse_name"):
        if attr in form:
            setattr(ticket, attr, (form.get(attr) or "").strip() or None)
    if "sent_qty" in form and (form.get("sent_qty") or "").strip() != "":
        if D(ticket.sent_qty) != D(ticket.excel_sent_qty):
            ticket.sent_adjusted = True


def _step_entered_at(ticket):
    events = list(getattr(ticket, "events", None) or [])
    for event in reversed(events):
        if event.action in {"accept", "reject", "import"} and event.created_at:
            return event.created_at
    return ticket.created_at or now()


NEAR_PROVINCES = {
    "กรุงเทพมหานคร",
    "กรุงเทพ",
    "นนทบุรี",
    "ปทุมธานี",
    "สมุทรปราการ",
    "สมุทรสาคร",
    "นครปฐม",
    "สมุทรสงคราม",
}
SLA_DEFAULTS = (
    (2, "near", 6, 0),
    (2, "far", 6, 0),
    (3, "near", 4, 0),
    (3, "far", 8, 0),
    (4, "near", 8, 10),
    (4, "far", 24, 10),
    (5, "near", 4, 3),
    (5, "far", 8, 3),
    (6, "near", 12, 10),
    (6, "far", 36, 10),
)


def save_time_rules(db, form):
    for step, band, _hours, _minutes in SLA_DEFAULTS:
        row = db.query(SlaSetting).filter_by(step=step, band=band).one_or_none()
        if row is None:
            row = SlaSetting(step=step, band=band, overdue_hours=1, batch_minutes=0)
            db.add(row)
        try:
            hours = int(form.get(f"h-{step}-{band}") or row.overdue_hours or 1)
            shared = form.get(f"m-{step}")
            minutes = int(shared if shared not in (None, "") else (form.get(f"m-{step}-{band}") or 0))
        except ValueError:
            return "กรอกเกณฑ์เป็นจำนวนเต็ม"
        if hours < 1 or hours > 240 or minutes < 0 or minutes > 240:
            return "เกณฑ์เวลาอยู่นอกช่วงที่กำหนด"
        row.overdue_hours = hours
        row.batch_minutes = minutes
    for key, value in form.items():
        if not str(key).startswith("band-"):
            continue
        province = str(key)[5:][:80]
        if not province:
            continue
        band = "near" if value == "near" else "far"
        row = db.get(RouteBand, province)
        if row is None:
            db.add(RouteBand(province=province, band=band))
        else:
            row.band = band
    new_prov = (form.get("new_province") or "").strip()[:80]
    if new_prov:
        new_band = "near" if form.get("new_band") == "near" else "far"
        row = db.get(RouteBand, new_prov)
        if row is None:
            db.add(RouteBand(province=new_prov, band=new_band))
        else:
            row.band = new_band
    return None


def time_rule_view(db):
    settings = {(row.step, row.band): row for row in db.query(SlaSetting).all()}
    defaults = {(step, band): (hours, minutes) for step, band, hours, minutes in SLA_DEFAULTS}
    steps = []
    for step, _label, role in TRACKED_STEPS:
        near_row = settings.get((step, "near"))
        far_row = settings.get((step, "far"))
        nh, nm = defaults.get((step, "near"), (6, 0))
        fh, fm = defaults.get((step, "far"), (12, 0))
        steps.append({
            "step": step,
            "label": TRACKED_STEP_LABEL[step],
            "role": role,
            "near_hours": near_row.overdue_hours if near_row else nh,
            "far_hours": far_row.overdue_hours if far_row else fh,
            "near_batch": near_row.batch_minutes if near_row else nm,
            "far_batch": far_row.batch_minutes if far_row else fm,
        })
    provinces = db.query(RouteBand).order_by(RouteBand.province).all()
    return {"steps": steps, "provinces": provinces}


def ensure_time_rules(db):
    changed = False
    existing_sla = {(row.step, row.band) for row in db.query(SlaSetting.step, SlaSetting.band).all()}
    for step, band, hours, minutes in SLA_DEFAULTS:
        if (step, band) not in existing_sla:
            db.add(SlaSetting(step=step, band=band, overdue_hours=hours, batch_minutes=minutes))
            changed = True
    known = {row.province for row in db.query(RouteBand).all()}
    provinces = [row[0] for row in db.query(Ticket.province).distinct().all() if row[0]]
    for name in provinces:
        if name in known:
            continue
        db.add(RouteBand(province=name[:80], band="near" if name in NEAR_PROVINCES else "far"))
        changed = True
    return changed


def load_sla(db):
    rows = db.query(SlaSetting).all()
    if not rows:
        return {
            (step, band): {"overdue": hours * 3600, "batch": minutes * 60}
            for step, band, hours, minutes in SLA_DEFAULTS
        }
    return {
        (row.step, row.band): {
            "overdue": int(row.overdue_hours or 0) * 3600,
            "batch": int(row.batch_minutes or 0) * 60,
        }
        for row in rows
    }


def load_route_bands(db):
    return {row.province: row.band for row in db.query(RouteBand).all()}


def route_band(province, bands=None):
    if bands and province in bands:
        return bands[province]
    if province in NEAR_PROVINCES:
        return "near"
    return "far"


def _limit_seconds(limits, step, band, key):
    if not limits:
        return None
    row = limits.get((step, band)) or limits.get((step, "near"))
    if not row:
        return None
    value = row.get(key) or 0
    return value or None


def field_card_marks(ticket, limits, bands, today, clock=None):
    """Labels a yard card can show without opening the trip."""
    marks = []
    if ticket.status == "exception":
        marks.append(("bad", "ส่งกลับ"))
    dispatch = ticket.dispatch or "send"
    if dispatch in ("hold", "skip"):
        marks.append(("warn", DISPATCH_LABEL.get(dispatch, dispatch)))
    step = ticket.step or 0
    if ticket.delivery_date and ticket.delivery_date < today and step < 7 and ticket.status != "closed":
        marks.append(("warn", "เลยวันส่ง"))
    if 2 <= step <= 6 and dispatch == "send" and ticket.status != "closed":
        band = route_band(ticket.province, bands)
        sla = _limit_seconds(limits, 2 if step <= 2 else step, band, "overdue")
        entered = _step_entered_at(ticket)
        clock = clock or now()
        if sla and entered:
            dur = max(int((clock - entered).total_seconds()), 0)
            if dur > sla:
                marks.append(("bad", f"เกินเกณฑ์ {format_duration_thai(dur)}"))
    return marks


def _norm_compare(field_name, value):
    text = re.sub(r"\s+", "", str(value or "")).casefold()
    if field_name == "quantity":
        text = text.rstrip("0").rstrip(".") if "." in text else text
    return text


def record_mismatch(db, ticket, source, field_name, read_value, ticket_value):
    read_n = _norm_compare(field_name, read_value)
    ticket_n = _norm_compare(field_name, ticket_value)
    open_row = (
        db.query(ReadMismatch)
        .filter(ReadMismatch.ticket_id == ticket.id, ReadMismatch.field_name == field_name, ReadMismatch.cleared_at.is_(None))
        .order_by(ReadMismatch.id.desc())
        .first()
    )
    if not ticket_n or not read_n or read_n == ticket_n:
        if open_row:
            open_row.cleared_at = now()
        return
    shown_read = str(read_value)[:80]
    shown_ticket = str(ticket_value)[:80]
    if open_row and open_row.read_value == shown_read and open_row.ticket_value == shown_ticket:
        return
    if open_row:
        open_row.cleared_at = now()
    db.add(ReadMismatch(
        ticket_id=ticket.id,
        source=source[:20],
        field_name=field_name[:40],
        read_value=shown_read,
        ticket_value=shown_ticket,
    ))


def open_mismatches(db, limit=40):
    return (
        db.query(ReadMismatch)
        .filter(ReadMismatch.cleared_at.is_(None))
        .order_by(ReadMismatch.id.desc())
        .limit(limit)
        .all()
    )


def clear_ticket_mismatches(db, ticket):
    rows = db.query(ReadMismatch).filter(ReadMismatch.ticket_id == ticket.id, ReadMismatch.cleared_at.is_(None)).all()
    stamp = now()
    for row in rows:
        row.cleared_at = stamp


def sync_ticket_mismatches(db, ticket):
    rows = db.query(ReadMismatch).filter(ReadMismatch.ticket_id == ticket.id, ReadMismatch.cleared_at.is_(None)).all()
    stamp = now()
    field_map = {
        "plate": ticket.plate or "",
        "do_number": ticket.do_number or "",
        "quantity": ticket.sent_qty if ticket.sent_qty is not None else "",
    }
    for row in rows:
        current = field_map.get(row.field_name, "")
        if _norm_compare(row.field_name, row.read_value) == _norm_compare(row.field_name, current):
            row.cleared_at = stamp
        elif str(current):
            row.ticket_value = str(current)[:80]


def _has_photo_kind(ticket, kind):
    return any((getattr(photo, "kind", None) == kind) for photo in (ticket.photos or []))


def capture_required(ticket, step):
    if step == 3 and not _has_photo_kind(ticket, "plate"):
        return "ถ่ายรูปป้ายทะเบียนก่อนยืนยันจ่าย"
    if step == 4 and not _has_photo_kind(ticket, "slip"):
        return "ถ่ายรูปใบส่งสินค้าก่อนยืนยัน"
    return None


def morning_digest(db):
    limits = load_sla(db)
    bands = load_route_bands(db)
    tickets = (
        db.query(Ticket)
        .filter(Ticket.dispatch == "send", Ticket.step < 8, Ticket.status != "closed")
        .options(selectinload(Ticket.events), selectinload(Ticket.photos))
        .all()
    )
    items = []
    for ticket in tickets:
        report = ticket_step_spans(ticket, limits=limits, band=route_band(ticket.province, bands))
        flags = [row for row in report["anomalies"] if row["code"] in {"overdue", "photo_unsubmitted", "batch_tap"}]
        if not flags:
            continue
        items.append({
            "ticket_id": ticket.id,
            "ticket_no": ticket.ticket_no,
            "customer_name": ticket.customer_name or "ไม่ระบุลูกค้า",
            "province": ticket.province or "",
            "band": "ใกล้" if route_band(ticket.province, bands) == "near" else "ไกล",
            "href": f"/tickets/{ticket.id}#step-spans",
            "summary": " · ".join(f"{row['step_label']}: {row['text']}" for row in flags[:3]),
            "level": "high" if any(row["level"] == "high" for row in flags) else "medium",
        })
    items.sort(key=lambda row: (0 if row["level"] == "high" else 1, row["ticket_no"]))
    return {"items": items[:30], "total": len(items)}


def aging_board(db, min_days=1):
    today = date.today()
    branches = {row.id: row.name for row in db.query(CustomerBranch).all()}
    grouped = {}
    for ticket in db.query(Ticket).filter(Ticket.dispatch == "send", Ticket.delivery_date.isnot(None)).all():
        if not ticket.bp_code:
            continue
        left = drums_left(ticket)
        if left is None:
            if (ticket.step or 1) < 3 or ticket.status == "closed":
                continue
            left = D(ticket.sent_qty, Decimal("0"))
        if left <= 0:
            continue
        days = (today - ticket.delivery_date).days
        if days < min_days:
            continue
        key = (ticket.bp_code, ticket.branch_id or 0)
        bucket = grouped.get(key)
        if bucket is None:
            bucket = {
                "bp": ticket.bp_code,
                "name": ticket.customer_name or ticket.bp_code,
                "branch": branches.get(ticket.branch_id) or "ไม่ระบุสาขา",
                "branch_id": ticket.branch_id,
                "drums": Decimal("0"),
                "trips": 0,
                "oldest": 0,
                "href": f"/stock/{ticket.bp_code}" + (f"?branch={ticket.branch_id}" if ticket.branch_id else ""),
            }
            grouped[key] = bucket
        bucket["drums"] += left
        bucket["trips"] += 1
        bucket["oldest"] = max(bucket["oldest"], days)
    rows = sorted(grouped.values(), key=lambda row: (-row["oldest"], -row["drums"]))
    return {"rows": rows, "drums": sum((row["drums"] for row in rows), Decimal("0")), "places": len(rows)}


STEP_SLA_SEC = {
    2: 6 * 3600,
    3: 4 * 3600,
    4: 12 * 3600,
    5: 6 * 3600,
    6: 24 * 3600,
}
STEP_BATCH_SEC = {
    4: 180,
    5: 60,
    6: 180,
}
TRACKED_STEPS = [
    (2, "ฝ่ายขายส่งต่อคลัง", "ฝ่ายขาย"),
    (3, "คลังตรวจจำนวน", "SC จ่าย"),
    (4, "พขร.ที่คลังลูกค้า", "พขร."),
    (5, "ลูกค้าตรวจรับ", "ลูกค้า"),
    (6, "คลังรับคืน", "SC รับคืน"),
]
TRACKED_STEP_LABEL = {step: label for step, label, _role in TRACKED_STEPS}
TRACKED_STEP_ROLE = {step: role for step, _label, role in TRACKED_STEPS}


def _norm_track_step(step):
    if step in (1, 2):
        return 2
    if step in (3, 4, 5, 6):
        return step
    return 8


def format_duration_thai(seconds):
    if seconds is None:
        return "—"
    sec = max(int(seconds), 0)
    if sec < 60:
        return f"{sec} วินาที"
    minutes, rem_sec = divmod(sec, 60)
    if minutes < 60:
        return f"{minutes} นาที {rem_sec} วินาที" if minutes < 10 and rem_sec else f"{minutes} นาที"
    hours, rem_min = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} ชม. {rem_min} นาที" if rem_min else f"{hours} ชม."
    days, rem_hr = divmod(hours, 24)
    return f"{days} วัน {rem_hr} ชม." if rem_hr else f"{days} วัน"


def format_stamp_thai(stamp):
    if not stamp:
        return "—"
    return f"{thai_day(stamp.date())} {stamp.strftime('%H:%M')}"


def _infer_transition(current_step, event):
    if event.from_step and event.to_step:
        return _norm_track_step(event.from_step), _norm_track_step(event.to_step)
    ev_step = event.step or current_step
    if event.action == "accept":
        if ev_step in (7, 8) and (event.actor_name or "") == "ระบบ":
            return None, None
        if ev_step == 3:
            return 2, 3
        if ev_step == 4:
            return 3, 4
        if ev_step == 5:
            return 4, 5
        if ev_step == 6:
            return 5, 6
        if ev_step in (7, 8):
            return 6, 8
    elif event.action == "reject":
        target = _norm_track_step(ev_step)
        source = current_step if current_step in (3, 4, 5, 6) else min(target + 1, 6)
        return source, target
    return None, None


def ticket_step_spans(ticket, ref_now=None, limits=None, band="near"):
    """Build step-by-step start/end/duration spans and anomaly flags for a ticket."""
    clock = ref_now or now()
    events = sorted(list(getattr(ticket, "events", None) or []), key=lambda item: (item.created_at or clock, item.id or 0))
    photos = sorted(list(getattr(ticket, "photos", None) or []), key=lambda item: (item.created_at or clock, item.id or 0))

    enter_time = ticket.created_at or (events[0].created_at if events else clock)
    for event in events:
        if event.action == "import" and event.created_at:
            enter_time = event.created_at
            break

    cur_step = 2
    round_counts = defaultdict(int)
    raw_spans = []

    for event in events:
        if event.action not in {"accept", "reject"} or not event.created_at:
            continue
        from_s, to_s = _infer_transition(cur_step, event)
        if from_s is None or from_s not in TRACKED_STEP_LABEL:
            continue
        start_at = event.started_at or enter_time or event.created_at
        end_at = event.created_at
        dur = event.duration_sec if event.duration_sec is not None else max(int((end_at - start_at).total_seconds()), 0)
        round_counts[from_s] += 1
        raw_spans.append({
            "step": from_s,
            "round": round_counts[from_s],
            "label": TRACKED_STEP_LABEL[from_s],
            "role": TRACKED_STEP_ROLE[from_s],
            "actor": event.actor_name or event.role or "—",
            "started_at": start_at,
            "ended_at": end_at,
            "duration_sec": dur,
            "state": "rejected" if event.action == "reject" else "done",
            "note": event.note or "",
        })
        enter_time = end_at
        cur_step = to_s

    is_closed = (ticket.step or 1) >= 8 or ticket.status == "closed"
    active_step = 8 if is_closed else _norm_track_step(ticket.step or 1)
    if not is_closed and ticket.dispatch == "send" and active_step in TRACKED_STEP_LABEL:
        round_counts[active_step] += 1
        dur = max(int((clock - enter_time).total_seconds()), 0) if enter_time else 0
        raw_spans.append({
            "step": active_step,
            "round": round_counts[active_step],
            "label": TRACKED_STEP_LABEL[active_step],
            "role": TRACKED_STEP_ROLE[active_step],
            "actor": "รอผู้รับผิดชอบ",
            "started_at": enter_time,
            "ended_at": None,
            "duration_sec": dur,
            "state": "active",
            "note": "",
        })

    present_steps = {span["step"] for span in raw_spans}
    for step_num, label, role in TRACKED_STEPS:
        if step_num not in present_steps:
            raw_spans.append({
                "step": step_num,
                "round": 0,
                "label": label,
                "role": role,
                "actor": "—",
                "started_at": None,
                "ended_at": None,
                "duration_sec": None,
                "state": "pending",
                "note": "",
            })

    anomalies = []
    for span in raw_spans:
        flags = []
        step_num = span["step"]
        dur = span["duration_sec"]
        start_at = span["started_at"]
        end_at = span["ended_at"]
        sla = _limit_seconds(limits, step_num, band, "overdue")
        if sla is None:
            sla = STEP_SLA_SEC.get(step_num)
        step_photos = [
            ph for ph in photos
            if ph.step == step_num and ph.created_at and (not start_at or ph.created_at >= start_at - timedelta(minutes=10))
            and (not end_at or ph.created_at <= end_at + timedelta(minutes=5))
        ]
        first_photo_at = step_photos[0].created_at if step_photos else None
        span["photo_at"] = first_photo_at
        span["photo_text"] = format_stamp_thai(first_photo_at) if first_photo_at else ""

        if span["state"] == "rejected":
            flags.append({"code": "rework", "level": "high", "text": "ส่งกลับแก้ไข"})
        if span["state"] == "active":
            if first_photo_at and (clock - first_photo_at).total_seconds() >= 1800:
                wait_photo = format_duration_thai((clock - first_photo_at).total_seconds())
                flags.append({"code": "photo_unsubmitted", "level": "high", "text": f"ถ่ายรูปแล้วลืมกดยืนยัน ({wait_photo})"})
            if sla and dur is not None and dur > sla:
                flags.append({"code": "overdue", "level": "high", "text": f"ค้างคิวเกินเกณฑ์ ({format_duration_thai(dur)})"})
        elif span["state"] == "done":
            min_sec = _limit_seconds(limits, step_num, band, "batch")
            if min_sec is None:
                min_sec = STEP_BATCH_SEC.get(step_num)
            if min_sec and dur is not None and dur < min_sec:
                flags.append({"code": "batch_tap", "level": "medium", "text": f"กดรวบยอดไวผิดปกติ ({format_duration_thai(dur)})"})
            if first_photo_at and end_at and (end_at - first_photo_at).total_seconds() >= 1800:
                gap_text = format_duration_thai((end_at - first_photo_at).total_seconds())
                flags.append({"code": "photo_delay", "level": "medium", "text": f"ถ่ายรูปทิ้งไว้ก่อนกดยืนยัน {gap_text}"})
            if sla and dur is not None and dur > sla * 2:
                flags.append({"code": "slow", "level": "low", "text": f"ใช้เวลานานกว่าปกติ ({format_duration_thai(dur)})"})
            if step_num in (3, 4, 5) and end_at and ticket.delivery_date:
                late_days = (end_at.date() - ticket.delivery_date).days
                if late_days >= 1:
                    flags.append({"code": "late_day", "level": "low", "text": f"บันทึกหลังวันส่ง {late_days} วัน"})

        span["start_text"] = format_stamp_thai(start_at)
        span["end_text"] = format_stamp_thai(end_at) if end_at else ("กำลังดำเนินการ" if span["state"] == "active" else "ยังไม่ถึงคิว")
        span["duration_text"] = format_duration_thai(dur)
        span["flags"] = flags
        if flags:
            span["badge"] = flags[0]
        elif span["state"] == "done":
            span["badge"] = {"code": "ok", "level": "ok", "text": "ปกติ"}
        elif span["state"] == "active":
            span["badge"] = {"code": "active", "level": "info", "text": "กำลังทำ"}
        else:
            span["badge"] = {"code": "pending", "level": "muted", "text": "รอคิว"}

        for flag in flags:
            anomalies.append({
                "step": step_num,
                "step_label": span["label"],
                "role": span["role"],
                "actor": span["actor"],
                "code": flag["code"],
                "level": flag["level"],
                "text": flag["text"],
                "duration_text": span["duration_text"],
            })

    active_spans = [s for s in raw_spans if s["started_at"] is not None]
    first_start = active_spans[0]["started_at"] if active_spans else None
    yard_spans = [s for s in raw_spans if s["step"] >= 3 and s["started_at"] is not None]
    yard_start = yard_spans[0]["started_at"] if yard_spans else None
    last_end = None
    if is_closed and active_spans:
        done_ends = [s["ended_at"] for s in active_spans if s["ended_at"] is not None]
        last_end = max(done_ends) if done_ends else None

    total_sec = max(int(((last_end or clock) - first_start).total_seconds()), 0) if first_start else None
    yard_sec = max(int(((last_end or clock) - yard_start).total_seconds()), 0) if yard_start else None

    return {
        "spans": raw_spans,
        "anomalies": anomalies,
        "is_closed": is_closed,
        "total_sec": total_sec,
        "total_text": format_duration_thai(total_sec),
        "yard_sec": yard_sec,
        "yard_text": format_duration_thai(yard_sec),
        "has_anomaly": bool(anomalies),
    }


def build_step_sla_board(db, filters, ref_now=None):
    """Aggregate step durations and timing anomalies across filtered tickets."""
    clock = ref_now or now()
    limits = load_sla(db)
    bands = load_route_bands(db)
    tickets = (
        filtered_tickets(db, filters)
        .options(selectinload(Ticket.events), selectinload(Ticket.photos))
        .order_by(Ticket.delivery_date.desc(), Ticket.id.desc())
        .all()
    )
    by_step = {
        step_num: {
            "step": step_num,
            "label": label,
            "role": role,
            "done_durations": [],
            "active_count": 0,
            "overdue_count": 0,
            "batch_count": 0,
            "photo_wait_count": 0,
        }
        for step_num, label, role in TRACKED_STEPS
    }
    watchlist = []

    for ticket in tickets:
        if ticket.dispatch in {"hold", "skip"}:
            continue
        report = ticket_step_spans(ticket, ref_now=clock, limits=limits, band=route_band(ticket.province, bands))
        for span in report["spans"]:
            bucket = by_step.get(span["step"])
            if not bucket:
                continue
            if span["state"] == "done" and span["duration_sec"] is not None:
                bucket["done_durations"].append(span["duration_sec"])
            elif span["state"] == "active":
                bucket["active_count"] += 1
            for flag in span["flags"]:
                if flag["code"] == "overdue":
                    bucket["overdue_count"] += 1
                elif flag["code"] == "batch_tap":
                    bucket["batch_count"] += 1
                elif flag["code"] in {"photo_unsubmitted", "photo_delay"}:
                    bucket["photo_wait_count"] += 1

        if report["anomalies"]:
            rank_order = {"high": 0, "medium": 1, "low": 2}
            top = sorted(report["anomalies"], key=lambda item: rank_order.get(item["level"], 9))[0]
            summary = " · ".join(f"{a['step_label']}: {a['text']}" for a in report["anomalies"][:3])
            watchlist.append({
                "ticket_id": ticket.id,
                "ticket_no": ticket.ticket_no,
                "customer_name": ticket.customer_name or "ไม่ระบุลูกค้า",
                "delivery_date": thai_day(ticket.delivery_date) if ticket.delivery_date else "—",
                "step_label": STEP_LABEL.get(ticket.step, ""),
                "level": top["level"],
                "summary": summary,
                "yard_text": report["yard_text"],
                "href": f"/tickets/{ticket.id}",
            })

    step_rows = []
    for step_num, label, role in TRACKED_STEPS:
        bucket = by_step[step_num]
        durs = bucket["done_durations"]
        avg_sec = int(sum(durs) / len(durs)) if durs else None
        max_sec = max(durs) if durs else None
        step_rows.append({
            "step": step_num,
            "label": label,
            "role": role,
            "done_count": len(durs),
            "avg_text": format_duration_thai(avg_sec),
            "max_text": format_duration_thai(max_sec),
            "active_count": bucket["active_count"],
            "overdue_count": bucket["overdue_count"],
            "batch_count": bucket["batch_count"],
            "photo_wait_count": bucket["photo_wait_count"],
        })

    rank_order = {"high": 0, "medium": 1, "low": 2}
    watchlist.sort(key=lambda item: (rank_order.get(item["level"], 9), -item["ticket_id"]))
    return {
        "steps": step_rows,
        "watchlist": watchlist[:40],
        "watchlist_total": len(watchlist),
    }


def _event(ticket, action, role, actor, note, from_step=None, to_step=None, started_at=None, created_at=None):
    stamp = created_at or now()
    duration_sec = None
    if started_at is not None and stamp is not None:
        duration_sec = max(int((stamp - started_at).total_seconds()), 0)
    return TicketEvent(
        ticket=ticket,
        step=ticket.step if to_step is None else to_step,
        from_step=from_step,
        to_step=ticket.step if to_step is None else to_step,
        started_at=started_at,
        duration_sec=duration_sec,
        action=action,
        role=role,
        actor_name=actor,
        note=note,
        created_at=stamp,
    )


IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "heic", "heif"}
VIDEO_EXTS = {"mp4", "webm", "mov"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS
MEDIA_FILE_LIMIT = 25 * 1024 * 1024
SLIP_FILE_LIMIT = 12 * 1024 * 1024


def media_ext(filename):
    name = (filename or "").strip()
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].lower().strip()


def sniff_media(blob):
    """What the bytes actually are. The filename is not trusted."""
    if not blob or len(blob) < 12:
        return None
    if blob.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if blob.startswith(b"RIFF") and blob[8:12] == b"WEBP":
        return "webp"
    if blob.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm"
    marker = blob[:64].find(b"ftyp")
    if marker < 4:
        return None
    brand = blob[marker + 4:marker + 8]
    if brand in {b"heic", b"heix", b"hevc", b"heif", b"mif1", b"msf1"}:
        return "heic"
    if brand.startswith(b"qt"):
        return "mov"
    return "mp4"


def _heic_to_jpeg(blob):
    try:
        from io import BytesIO
        from PIL import Image
        from pillow_heif import register_heif_opener
        register_heif_opener()
        image = Image.open(BytesIO(blob))
        image = image.convert("RGB")
        out = BytesIO()
        image.save(out, format="JPEG", quality=85)
        data = out.getvalue()
    except Exception:
        return None
    if not data.startswith(b"\xff\xd8\xff"):
        return None
    return data


def normalize_media(blob, filename):
    """Return stored bytes and a safe extension, or None when the file cannot be shown."""
    claimed = media_ext(filename)
    if claimed not in MEDIA_EXTS:
        return None
    kind = sniff_media(blob)
    if kind == "heic" and claimed in IMAGE_EXTS:
        jpeg = _heic_to_jpeg(blob)
        return (jpeg, "jpg") if jpeg else None
    if kind in {"jpg", "png", "webp"} and claimed in IMAGE_EXTS:
        return blob, kind
    if kind in {"mp4", "webm", "mov"} and claimed in VIDEO_EXTS:
        return blob, kind
    return None


def prepare_upload(upload, limit, images_only=False):
    """Read one upload and return ((bytes, ext), reason). reason is empty when it is usable."""
    claimed = media_ext(getattr(upload, "filename", "") or "")
    allowed = IMAGE_EXTS if images_only else MEDIA_EXTS
    if claimed not in allowed:
        return None, "type"
    blob = upload.read()
    if not blob:
        return None, "empty"
    if len(blob) > limit:
        return None, "big"
    normalized = normalize_media(blob, upload.filename)
    if normalized:
        return normalized, ""
    if sniff_media(blob) == "heic" or claimed in {"heic", "heif"}:
        return None, "heic"
    return None, "type"


def save_photo(db, ticket, storage_bytes, original_name, ext, kind=None):
    folder = STATIC / "uploads" / "photos"
    folder.mkdir(parents=True, exist_ok=True)
    filename = f"t{ticket.id}_{int(datetime.now().timestamp())}_{os.urandom(3).hex()}.{ext}"
    (folder / filename).write_bytes(storage_bytes)
    photo = TicketPhoto(
        ticket_id=ticket.id,
        step=ticket.step,
        rel_path=f"uploads/photos/{filename}",
        original_name=(original_name or filename)[:255],
        kind=(kind or None),
        created_at=now(),
    )
    db.add(photo)
    return photo


def delete_photo(photo):
    _unlink_photo(photo)


def filter_options(db):
    provinces = [row[0] for row in db.query(Ticket.province).distinct().order_by(Ticket.province).all() if row[0]]
    families = [row[0] for row in db.query(Ticket.product_group).distinct().order_by(Ticket.product_group).all() if row[0]]
    batches = db.query(UploadBatch).order_by(UploadBatch.uploaded_at.desc()).all()
    return provinces, families, batches


def line_query(db, filters):
    query = db.query(DeliveryLine)
    batch = filters.get("batch") or "latest"
    if batch == "latest":
        latest = db.query(UploadBatch).filter_by(is_latest=True).first()
        if latest:
            query = query.filter(DeliveryLine.batch_id == latest.id)
        else:
            query = query.filter(DeliveryLine.id == -1)
    elif batch != "all":
        query = query.filter(DeliveryLine.batch_id == int(batch))
    drum = filters.get("drum") or "all"
    if drum == "recirc":
        query = query.filter(DeliveryLine.is_recirc.is_(True))
    elif drum in {"oil_200l", "lecithin_200"}:
        query = query.filter(DeliveryLine.drum_class == drum)
    if filters.get("province"):
        query = query.filter(DeliveryLine.province == filters["province"])
    if filters.get("q"):
        like = f"%{filters['q'].strip()}%"
        query = query.filter(
            (DeliveryLine.customer_name.like(like))
            | (DeliveryLine.customer_raw.like(like))
            | (DeliveryLine.item_name.like(like))
            | (DeliveryLine.order_doc.like(like))
            | (DeliveryLine.order_raw.like(like))
            | (DeliveryLine.bp_code.like(like))
            | (DeliveryLine.quotation.like(like))
        )
    return query.order_by(DeliveryLine.delivery_date, DeliveryLine.excel_row, DeliveryLine.id)
