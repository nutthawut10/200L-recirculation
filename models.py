from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def now():
    return datetime.now()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(40), unique=True, nullable=False)
    display_name = Column(String(80), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, index=True)
    bp_code = Column(String(40), index=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=now, nullable=False)


class UploadBatch(Base):
    __tablename__ = "upload_batches"

    id = Column(Integer, primary_key=True)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False)
    file_hash = Column(String(64), nullable=False, index=True)
    uploaded_at = Column(DateTime, default=now, nullable=False)
    report_from = Column(Date)
    report_to = Column(Date)
    sheet_count = Column(Integer, default=0)
    line_count = Column(Integer, default=0)
    drum_count = Column(Integer, default=0)
    is_latest = Column(Boolean, default=False, nullable=False)
    is_sample = Column(Boolean, default=False, nullable=False)
    warning_text = Column(Text)
    uploaded_by = Column(String(120))
    updated_by = Column(String(120))
    note = Column(Text)
    updated_at = Column(DateTime)

    lines = relationship("DeliveryLine", back_populates="batch", cascade="all, delete-orphan")
    sheets = relationship("WorkbookSheet", back_populates="batch", cascade="all, delete-orphan")
    images = relationship("SheetImage", back_populates="batch", cascade="all, delete-orphan")


class WorkbookSheet(Base):
    __tablename__ = "workbook_sheets"

    id = Column(Integer, primary_key=True)
    batch_id = Column(Integer, ForeignKey("upload_batches.id", ondelete="CASCADE"), index=True)
    name = Column(String(120), nullable=False)
    sheet_index = Column(Integer, default=0)
    line_count = Column(Integer, default=0)
    text_preview = Column(Text)

    batch = relationship("UploadBatch", back_populates="sheets")


class SheetImage(Base):
    __tablename__ = "sheet_images"

    id = Column(Integer, primary_key=True)
    batch_id = Column(Integer, ForeignKey("upload_batches.id", ondelete="CASCADE"), index=True)
    sheet_name = Column(String(120))
    rel_path = Column(String(255), nullable=False)
    width = Column(Integer)
    height = Column(Integer)

    batch = relationship("UploadBatch", back_populates="images")


class DeliveryLine(Base):
    __tablename__ = "delivery_lines"

    id = Column(Integer, primary_key=True)
    batch_id = Column(Integer, ForeignKey("upload_batches.id", ondelete="CASCADE"), index=True)
    sheet_name = Column(String(120))
    excel_row = Column(Integer)
    section_title = Column(String(180))
    unit = Column(String(20))
    drum_class = Column(String(30), index=True)
    is_recirc = Column(Boolean, default=False, nullable=False, index=True)
    product_group = Column(String(180))
    delivery_date = Column(Date, index=True)
    delivery_time = Column(String(8))
    item_code = Column(String(20))
    item_name = Column(String(255))
    bp_code = Column(String(40), index=True)
    customer_name = Column(String(255))
    customer_raw = Column(String(500))
    ship_note = Column(String(500))
    qty = Column(Numeric(12, 2))
    ship_mode = Column(String(40))
    province = Column(String(80), index=True)
    quotation = Column(String(40))
    order_raw = Column(String(120))
    order_doc = Column(String(40), index=True)
    order_line = Column(Integer)
    customer_po = Column(String(80))
    erp_status = Column(String(40))
    tms_status = Column(String(40))
    flags = Column(String(200))

    batch = relationship("UploadBatch", back_populates="lines")


class OpeningBalance(Base):
    __tablename__ = "opening_balances"

    id = Column(Integer, primary_key=True)
    bp_code = Column(String(40), nullable=False, index=True)
    customer_name = Column(String(255))
    as_of_date = Column(Date, nullable=False)
    qty = Column(Numeric(12, 2), nullable=False)
    system_qty_before = Column(Numeric(12, 2))
    variance = Column(Numeric(12, 2))
    note = Column(Text)
    created_by = Column(String(120))
    created_at = Column(DateTime, default=now, nullable=False)
    source = Column(String(20), nullable=False, default="count")
    import_batch_id = Column(Integer, index=True)


class CustomerBranch(Base):
    __tablename__ = "customer_branches"
    __table_args__ = (UniqueConstraint("bp_code", "name", name="uq_customer_branch"),)

    id = Column(Integer, primary_key=True)
    bp_code = Column(String(40), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    created_by = Column(String(120))
    created_at = Column(DateTime, default=now, nullable=False)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (UniqueConstraint("natural_key", name="uq_ticket_natural_key"),)

    id = Column(Integer, primary_key=True)
    ticket_no = Column(String(32), unique=True, nullable=False)
    natural_key = Column(String(180), nullable=False)
    batch_id = Column(Integer, ForeignKey("upload_batches.id", ondelete="SET NULL"), index=True)
    line_id = Column(Integer, ForeignKey("delivery_lines.id", ondelete="SET NULL"))
    bp_code = Column(String(40), index=True)
    customer_name = Column(String(255))
    ship_note = Column(String(500))
    admin_note = Column(Text)
    branch_id = Column(Integer, index=True)
    dispatch = Column(String(20), default="send", nullable=False)
    province = Column(String(80), index=True)
    delivery_date = Column(Date, index=True)
    delivery_time = Column(String(8))
    item_code = Column(String(20))
    item_name = Column(String(255))
    drum_class = Column(String(30), index=True)
    product_group = Column(String(180), index=True)
    section_title = Column(String(180))
    quotation = Column(String(40))
    order_doc = Column(String(40))
    order_line = Column(Integer)
    customer_po = Column(String(80))
    order_raw = Column(String(120))
    ship_mode = Column(String(40))
    erp_status = Column(String(40))
    tms_status = Column(String(40))
    excel_sent_qty = Column(Numeric(12, 2))
    sent_qty = Column(Numeric(12, 2), default=0)
    sent_adjusted = Column(Boolean, default=False, nullable=False)
    returned_qty = Column(Numeric(12, 2))
    reject_product_qty = Column(Numeric(12, 2), default=0)
    reject_product_note = Column(Text)
    reject_empty_qty = Column(Numeric(12, 2), default=0)
    reject_empty_note = Column(Text)
    plate = Column(String(40))
    do_number = Column(String(40))
    remark = Column(Text)
    driver_phone = Column(String(40))
    warehouse_name = Column(String(120))
    supervisor_name = Column(String(120))
    driver_name = Column(String(120))
    customer_signer = Column(String(120))
    step = Column(Integer, default=1, nullable=False, index=True)
    status = Column(String(20), default="open", nullable=False, index=True)
    created_at = Column(DateTime, default=now, nullable=False)
    updated_at = Column(DateTime, default=now, onupdate=now, nullable=False)

    events = relationship(
        "TicketEvent",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketEvent.id",
    )
    photos = relationship(
        "TicketPhoto",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketPhoto.id",
    )


class TicketEvent(Base):
    __tablename__ = "ticket_events"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    step = Column(Integer)
    from_step = Column(Integer)
    to_step = Column(Integer)
    started_at = Column(DateTime)
    duration_sec = Column(Integer)
    action = Column(String(20), nullable=False)
    role = Column(String(40))
    actor_name = Column(String(120))
    note = Column(Text)
    created_at = Column(DateTime, default=now, nullable=False)

    ticket = relationship("Ticket", back_populates="events")


class TicketPhoto(Base):
    __tablename__ = "ticket_photos"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    step = Column(Integer)
    rel_path = Column(String(255), nullable=False)
    original_name = Column(String(255))
    kind = Column(String(20))
    created_at = Column(DateTime, default=now, nullable=False)

    ticket = relationship("Ticket", back_populates="photos")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=now, nullable=False, index=True)
    actor_name = Column(String(120))
    role = Column(String(40), index=True)
    user_id = Column(Integer, index=True)
    action = Column(String(40), nullable=False, index=True)
    target = Column(String(180))
    note = Column(Text)
    entity = Column(String(40))
    entity_id = Column(String(40))
    href = Column(String(180))
    ip = Column(String(64))


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, default=now, nullable=False, index=True)
    read_at = Column(DateTime)
    kind = Column(String(20), nullable=False, default="trip")
    title = Column(String(120), nullable=False)
    body = Column(String(240))
    href = Column(String(180))
    ticket_id = Column(Integer)


class OpeningBatch(Base):
    __tablename__ = "opening_batches"

    id = Column(Integer, primary_key=True)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False)
    file_hash = Column(String(64), nullable=False, index=True)
    uploaded_at = Column(DateTime, default=now, nullable=False)
    uploaded_by = Column(String(120))
    as_of_date = Column(Date, nullable=False)
    line_count = Column(Integer, default=0)
    drum_total = Column(Numeric(12, 2), default=0)
    is_latest = Column(Boolean, default=False, nullable=False)
    warning_text = Column(Text)

    lines = relationship("OpeningLine", back_populates="batch", cascade="all, delete-orphan")


class OpeningLine(Base):
    __tablename__ = "opening_lines"

    id = Column(Integer, primary_key=True)
    batch_id = Column(Integer, ForeignKey("opening_batches.id", ondelete="CASCADE"), index=True)
    excel_row = Column(Integer)
    bp_code = Column(String(40), nullable=False, index=True)
    customer_name = Column(String(255))
    address1 = Column(String(255))
    address2 = Column(String(255))
    branch = Column(String(120))
    qty = Column(Numeric(12, 2), nullable=False)
    last_txn = Column(Date)

    batch = relationship("OpeningBatch", back_populates="lines")


class SlipCapture(Base):
    __tablename__ = "slip_captures"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    photo_id = Column(Integer)
    created_at = Column(DateTime, default=now, nullable=False)
    created_by = Column(String(120))
    engine = Column(String(40))
    do_number = Column(String(40))
    doc_date = Column(Date)
    register_no = Column(String(40))
    plate = Column(String(40))
    reference_no = Column(String(80))
    item_code = Column(String(20))
    quantity = Column(Numeric(12, 2))
    ref_document = Column(String(40))
    ship_hint = Column(String(255))
    warning_text = Column(Text)

    ticket = relationship("Ticket")


class ReadMismatch(Base):
    __tablename__ = "read_mismatches"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False)
    source = Column(String(20), nullable=False)
    field_name = Column(String(40), nullable=False)
    read_value = Column(String(80))
    ticket_value = Column(String(80))
    created_at = Column(DateTime, default=now, nullable=False)
    cleared_at = Column(DateTime)

    ticket = relationship("Ticket")


class SlaSetting(Base):
    __tablename__ = "sla_settings"

    step = Column(Integer, primary_key=True)
    band = Column(String(10), primary_key=True)
    overdue_hours = Column(Integer, nullable=False)
    batch_minutes = Column(Integer, nullable=False, default=0)


class RouteBand(Base):
    __tablename__ = "route_bands"

    province = Column(String(80), primary_key=True)
    band = Column(String(10), nullable=False, default="far")


class PeriodLock(Base):
    __tablename__ = "period_locks"

    id = Column(Integer, primary_key=True)
    bp_code = Column(String(40), nullable=False, index=True)
    through_date = Column(Date, nullable=False)
    locked_by = Column(String(120), nullable=False)
    note = Column(Text)
    created_at = Column(DateTime, default=now, nullable=False)


Index("ix_lines_batch_drum", DeliveryLine.batch_id, DeliveryLine.is_recirc)
Index("ix_tickets_bp_date", Ticket.bp_code, Ticket.delivery_date)
Index("ix_notice_user_read", Notification.user_id, Notification.read_at)
