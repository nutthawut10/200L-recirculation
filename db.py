from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from config import database_url
from models import Base

engine = create_engine(
    database_url(),
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args={"connect_timeout": 20},
)
Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

# Columns added after the first release. create_all builds a new database;
# this list alters a database that was created by an older build.
PATCHES = [
    ("upload_batches", "is_sample", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("upload_batches", "warning_text", "TEXT NULL"),
    ("upload_batches", "drum_count", "INT NULL"),
    ("upload_batches", "uploaded_by", "VARCHAR(120) NULL"),
    ("upload_batches", "updated_by", "VARCHAR(120) NULL"),
    ("upload_batches", "note", "TEXT NULL"),
    ("upload_batches", "updated_at", "DATETIME NULL"),
    ("delivery_lines", "ship_note", "VARCHAR(500) NULL"),
    ("delivery_lines", "flags", "VARCHAR(200) NULL"),
    ("delivery_lines", "customer_po", "VARCHAR(80) NULL"),
    ("delivery_lines", "order_line", "INT NULL"),
    ("tickets", "ship_note", "VARCHAR(500) NULL"),
    ("tickets", "admin_note", "TEXT NULL"),
    ("tickets", "branch_id", "INT NULL"),
    ("tickets", "dispatch", "VARCHAR(20) NOT NULL DEFAULT 'send'"),
    ("tickets", "driver_phone", "VARCHAR(40) NULL"),
    ("tickets", "warehouse_name", "VARCHAR(120) NULL"),
    ("tickets", "supervisor_name", "VARCHAR(120) NULL"),
    ("tickets", "driver_name", "VARCHAR(120) NULL"),
    ("tickets", "customer_signer", "VARCHAR(120) NULL"),
    ("tickets", "excel_sent_qty", "DECIMAL(12,2) NULL"),
    ("tickets", "sent_adjusted", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("tickets", "reject_product_qty", "DECIMAL(12,2) NULL"),
    ("tickets", "reject_product_note", "TEXT NULL"),
    ("tickets", "reject_empty_qty", "DECIMAL(12,2) NULL"),
    ("tickets", "reject_empty_note", "TEXT NULL"),
    ("tickets", "erp_status", "VARCHAR(40) NULL"),
    ("tickets", "tms_status", "VARCHAR(40) NULL"),
    ("tickets", "do_number", "VARCHAR(40) NULL"),
    ("tickets", "plate", "VARCHAR(40) NULL"),
    ("opening_balances", "system_qty_before", "DECIMAL(12,2) NULL"),
    ("opening_balances", "variance", "DECIMAL(12,2) NULL"),
    ("opening_balances", "created_by", "VARCHAR(120) NULL"),
    ("opening_balances", "source", "VARCHAR(20) NOT NULL DEFAULT 'count'"),
    ("opening_balances", "import_batch_id", "INT NULL"),
    ("audit_logs", "user_id", "INT NULL"),
    ("audit_logs", "entity", "VARCHAR(40) NULL"),
    ("audit_logs", "entity_id", "VARCHAR(40) NULL"),
    ("audit_logs", "href", "VARCHAR(180) NULL"),
    ("audit_logs", "ip", "VARCHAR(64) NULL"),
    ("ticket_events", "from_step", "INT NULL"),
    ("ticket_events", "to_step", "INT NULL"),
    ("ticket_events", "started_at", "DATETIME NULL"),
    ("ticket_events", "duration_sec", "INT NULL"),
    ("ticket_photos", "kind", "VARCHAR(20) NULL"),
]


# Lookup paths for a ledger that keeps growing: step queues, a customer's dates, events in order.
INDEXES = [
    ("tickets", "ix_tickets_step_date", "`step`, `delivery_date`, `id`"),
    ("tickets", "ix_tickets_status_step", "`status`, `step`"),
    ("ticket_events", "ix_events_ticket_time", "`ticket_id`, `id`"),
    ("opening_balances", "ix_openings_bp_date", "`bp_code`, `as_of_date`, `id`"),
    ("delivery_lines", "ix_lines_bp_date", "`bp_code`, `delivery_date`"),
    ("notifications", "ix_notice_user_read", "`user_id`, `read_at`"),
    ("audit_logs", "ix_audit_action_time", "`action`, `created_at`"),
]


def ensure_schema():
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    known = {}
    added = []
    with engine.begin() as conn:
        for table, column, ddl in PATCHES:
            if not inspector.has_table(table):
                continue
            if table not in known:
                known[table] = {col["name"] for col in inspector.get_columns(table)}
            if column in known[table]:
                continue
            conn.execute(text(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {ddl}"))
            known[table].add(column)
            added.append(f"{table}.{column}")
        present = set(
            conn.execute(
                text(
                    "SELECT DISTINCT index_name FROM information_schema.statistics "
                    "WHERE table_schema = DATABASE()"
                )
            ).scalars()
        )
        for table, name, columns in INDEXES:
            if name in present or not inspector.has_table(table):
                continue
            conn.execute(text(f"CREATE INDEX `{name}` ON `{table}` ({columns})"))
            present.add(name)
    return added
