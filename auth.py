"""Who may see a page, and who may write a step.

The yard screen (/field) is steps 3–6 of the same trip as the office ticket.
It is not a separate process.
"""

from werkzeug.security import check_password_hash, generate_password_hash

ROLES = ("admin", "sale", "sc", "ship", "customer")
PUBLIC_ROLES = ("customer", "ship")

ROLE_LABEL = {
    "admin": "ผู้ดูแล",
    "sale": "ฝ่ายขาย",
    "sc": "SC ซัพพลายเชน",
    "ship": "ขนส่ง",
    "customer": "ลูกค้า",
}

EVENT_ROLE = {
    "admin": "ผู้ดูแล",
    "sale": "ฝ่ายขาย",
    "sc": "SC",
    "ship": "พขร.",
    "customer": "ลูกค้า",
}

VIEW_OF = {"sale": "sale", "sc": "sc", "ship": "ship", "customer": "customer"}

# One board. Each lane is the tickets whose turn it is.
LANES = (
    ("sale", "ฝ่ายขาย", (1, 2), "ตรวจแผนที่นำเข้า แล้วส่งต่อให้คลัง"),
    ("out", "SC จ่าย", (3,), "คลังตรวจจำนวนก่อนรถออก"),
    ("driver", "ขนส่ง", (4,), "พขร.กรอกถังที่ลูกค้าคืน"),
    ("customer", "ลูกค้า", (5,), "ลูกค้าตรวจรับเที่ยวนี้"),
    ("in", "SC รับ", (6,), "คลังรับยอดแล้วปิดงาน"),
    ("done", "ปิดแล้ว", (8,), "ฝ่ายขายรับทราบปิดงานแล้ว"),
)
LANE_BY_ID = {lane[0]: lane for lane in LANES}
YARD_ROLES = {"out", "driver", "customer", "in"}

FIELD_OF = {
    "admin": tuple(lane[0] for lane in LANES),
    "sale": ("sale", "done"),
    "sc": ("out", "in"),
    "ship": ("driver",),
    "customer": ("customer",),
}


def hash_password(password):
    return generate_password_hash(password)


def password_ok(user, password):
    return check_password_hash(user.password_hash, password or "")


def field_roles(user):
    if not user:
        return ()
    return FIELD_OF.get(user.role, ())


def pages_for(user):
    role = user.role if user else ""
    office = role in {"admin", "sale", "sc"}
    return {
        "dashboard": office,
        "insights": office,
        "report": office,
        "tickets": office,
        "outside": role in {"admin", "sale"},
        "stock": office or role == "customer",
        "opening": role in {"admin", "sale", "sc"},
        "data": role in {"admin", "sale"},
        "upload": role in {"admin", "sale"},
        "flow": False,
        "guide": office,
        "search": office,
        "field": role in {"admin", "sale", "sc", "ship", "customer"},
        "users": role == "admin",
        "audit": role == "admin",
    }


def can_see_ticket(user, ticket):
    if user.role != "customer":
        return True
    return bool(user.bp_code) and ticket.bp_code == user.bp_code


def ticket_viewer(user, ticket, requested):
    """Any role may open another section to read it. Writing stays in ticket_action_error."""
    if requested in VIEW_OF:
        return requested
    if user.role == "admin":
        return {1: "sale", 2: "sale", 3: "sc", 4: "ship", 5: "customer", 6: "sc", 7: "sale", 8: "customer"}.get(
            ticket.step, "sale"
        )
    return VIEW_OF.get(user.role, "sale")


def ticket_action_error(user, ticket, action):
    if not can_see_ticket(user, ticket):
        return "ไม่มีสิทธิ์ในตั๋วนี้"
    if user.role == "admin":
        return None
    if action == "branch":
        if user.role != "sale":
            return "เฉพาะฝ่ายขายแก้สาขา"
        return None
    if action == "recall":
        if user.role != "sale":
            return "เฉพาะฝ่ายขายดึงกลับ"
        return None
    if action == "dispatch":
        if user.role != "sale":
            return "เฉพาะฝ่ายขายเปลี่ยนสถานะการส่ง"
        return None
    if action == "ack":
        if user.role != "sale":
            return "เฉพาะฝ่ายขายรับทราบปิดงาน"
        return None
    if action in {"plan", "release"}:
        if user.role != "sale":
            return "เฉพาะฝ่ายขายบันทึกแผนส่ง" if action == "plan" else "เฉพาะฝ่ายขายส่งต่อคลัง"
        return None
    if action == "correct":
        if user.role == "sale":
            return None
        if user.role == "sc":
            return None
        return "ไม่มีสิทธิ์แก้จำนวนของส่วนนี้"
    if action in {"accept", "reject", "save"}:
        step = ticket.step
        if user.role == "sc" and step in {3, 6}:
            return None
        if user.role == "ship" and step == 4:
            return None
        if user.role == "customer" and step == 5:
            return None
        return "ยังไม่ถึงคิวของคุณ"
    return "ไม่มีสิทธิ์บันทึกส่วนนี้"


def can_attach_photo(user, ticket):
    if not can_see_ticket(user, ticket):
        return False
    if user.role == "admin":
        return True
    if user.role == "sc":
        return ticket.step in {3, 6}
    if user.role == "ship":
        return ticket.step == 4
    if user.role == "customer":
        return ticket.step == 5
    return False


def can_count_opening(user):
    return user.role in {"admin", "sale", "sc"}
