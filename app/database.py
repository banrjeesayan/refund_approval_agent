import os
import json
import sqlite3
from contextlib import closing
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
from app.config import settings


def get_db_path(db_path: Optional[str] = None) -> str:
    path = db_path or settings.DATABASE_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return path


def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = get_db_path(db_path)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Initializes tables and seeds mock orders if not present."""
    conn = get_db_connection(db_path)
    cursor = conn.cursor()

    cursor.executescript("""
    CREATE TABLE IF NOT EXISTS orders (
        order_id TEXT PRIMARY KEY,
        customer_name TEXT NOT NULL,
        customer_email TEXT NOT NULL,
        total_amount REAL NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        items_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'delivered',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS refund_requests (
        refund_id TEXT PRIMARY KEY,
        requested_by TEXT,
        order_id TEXT NOT NULL,
        requested_amount REAL NOT NULL,
        reason TEXT NOT NULL,
        item_sku TEXT,
        issue_type TEXT,
        status TEXT NOT NULL,
        drafted_decision TEXT,
        drafted_amount REAL,
        drafted_reason TEXT,
        assessment_source TEXT,
        final_decision TEXT,
        final_amount REAL,
        final_reason TEXT,
        decider TEXT,
        payment_status TEXT,
        customer_message TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (order_id) REFERENCES orders (order_id)
    );

    CREATE TABLE IF NOT EXISTS payments (
        payment_id TEXT PRIMARY KEY,
        refund_id TEXT NOT NULL,
        order_id TEXT NOT NULL,
        amount REAL NOT NULL,
        status TEXT NOT NULL,
        processed_at TEXT NOT NULL,
        FOREIGN KEY (refund_id) REFERENCES refund_requests (refund_id)
    );

    CREATE TABLE IF NOT EXISTS audit_logs (
        audit_id TEXT PRIMARY KEY,
        refund_id TEXT NOT NULL,
        order_id TEXT NOT NULL,
        action TEXT NOT NULL,
        decider TEXT NOT NULL,
        decided_amount REAL NOT NULL,
        decided_reason TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        details_json TEXT
    );

    CREATE TABLE IF NOT EXISTS login_sessions (
        token_hash TEXT PRIMARY KEY,
        username TEXT NOT NULL,
        role TEXT NOT NULL,
        expires_at INTEGER NOT NULL
    );
    """)

    # Add provenance to databases created before assessments tracked their source.
    cursor.execute("BEGIN IMMEDIATE")
    columns = {column["name"] for column in cursor.execute("PRAGMA table_info(refund_requests)")}
    if "assessment_source" not in columns:
        cursor.execute("ALTER TABLE refund_requests ADD COLUMN assessment_source TEXT")
    if "item_sku" not in columns:
        cursor.execute("ALTER TABLE refund_requests ADD COLUMN item_sku TEXT")
    if "issue_type" not in columns:
        cursor.execute("ALTER TABLE refund_requests ADD COLUMN issue_type TEXT")
    if "requested_by" not in columns:
        cursor.execute("ALTER TABLE refund_requests ADD COLUMN requested_by TEXT")

    # Seed mock orders if empty
    cursor.execute("SELECT COUNT(*) FROM orders;")
    if cursor.fetchone()[0] == 0:
        seed_orders = [
            (
                "ORD-1001",
                "Sarah Connor",
                "sarah.connor@example.com",
                85.00,
                "USD",
                json.dumps([{"sku": "SKU-HEADPHONE-01", "name": "Wireless Noise-Cancelling Headphones", "price": 85.00, "qty": 1}]),
                "delivered",
                "2026-11-10T10:30:00Z"
            ),
            (
                "ORD-1002",
                "Bruce Wayne",
                "bruce.wayne@example.com",
                350.00,
                "USD",
                json.dumps([{"sku": "SKU-MONITOR-4K", "name": "4K Ultra-HD Gaming Monitor 32-inch", "price": 350.00, "qty": 1}]),
                "delivered",
                "2026-11-12T14:15:00Z"
            ),
            (
                "ORD-1003",
                "Clark Kent",
                "clark.kent@example.com",
                175.00,
                "USD",
                json.dumps([{"sku": "SKU-CHAIR-ERGO", "name": "Ergonomic Office Desk Chair", "price": 175.00, "qty": 1}]),
                "delivered",
                "2026-11-14T09:00:00Z"
            ),
            (
                "ORD-1004",
                "Diana Prince",
                "diana.prince@example.com",
                120.00,
                "USD",
                json.dumps([
                    {"sku": "SKU-KEYBOARD-RGB", "name": "Mechanical Gaming Keyboard", "price": 80.00, "qty": 1},
                    {"sku": "SKU-MOUSE-WL", "name": "Precision Wireless Mouse", "price": 40.00, "qty": 1}
                ]),
                "delivered",
                "2026-11-16T16:45:00Z"
            ),
            (
                "ORD-1005",
                "Peter Parker",
                "peter.parker@example.com",
                45.00,
                "USD",
                json.dumps([{"sku": "SKU-CHARGER-65W", "name": "USB-C Fast Charging Hub 65W", "price": 45.00, "qty": 1}]),
                "delivered",
                "2026-11-18T11:20:00Z"
            )
        ]
        cursor.executemany(
            """INSERT INTO orders (order_id, customer_name, customer_email, total_amount, currency, items_json, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?);""",
            seed_orders
        )

    conn.commit()
    conn.close()


def get_order(order_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders WHERE order_id = ?;", (order_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["items"] = json.loads(d["items_json"])
    return d


def list_orders(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM orders ORDER BY order_id ASC;")
    rows = cursor.fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d["items"] = json.loads(d["items_json"])
        result.append(d)
    return result


def create_refund_request(
    refund: Dict[str, Any], db_path: Optional[str] = None, *, if_missing: bool = False
) -> None:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()
    sql = """INSERT INTO refund_requests (
            refund_id, requested_by, order_id, requested_amount, reason, item_sku, issue_type, status,
            drafted_decision, drafted_amount, drafted_reason,
            final_decision, final_amount, final_reason, decider,
            payment_status, customer_message, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
    if if_missing:
        sql += " ON CONFLICT(refund_id) DO NOTHING"
    cursor.execute(
        sql,
        (
            refund["refund_id"],
            refund.get("requested_by"),
            refund["order_id"],
            refund["requested_amount"],
            refund["reason"],
            refund.get("item_sku"),
            refund.get("issue_type"),
            refund.get("status", "processing"),
            refund.get("drafted_decision"),
            refund.get("drafted_amount"),
            refund.get("drafted_reason"),
            refund.get("final_decision"),
            refund.get("final_amount"),
            refund.get("final_reason"),
            refund.get("decider"),
            refund.get("payment_status"),
            refund.get("customer_message"),
            refund.get("created_at", now),
            refund.get("updated_at", now),
        )
    )
    conn.commit()
    conn.close()


def update_refund_request(
    refund_id: str, updates: Dict[str, Any], db_path: Optional[str] = None, *, only_status: Optional[str] = None
) -> None:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    updates = {**updates, "updated_at": datetime.now(timezone.utc).isoformat()}
    set_clauses = []
    values = []
    for k, v in updates.items():
        set_clauses.append(f"{k} = ?")
        values.append(v)
    values.append(refund_id)
    sql = f"UPDATE refund_requests SET {', '.join(set_clauses)} WHERE refund_id = ?"
    if only_status is not None:
        sql += " AND status = ?"
        values.append(only_status)
    cursor.execute(sql, values)
    conn.commit()
    conn.close()


def get_refund_request(refund_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM refund_requests WHERE refund_id = ?;", (refund_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    order = get_order(d["order_id"], db_path)
    d["order_details"] = order
    d["requires_human_approval"] = (d["status"] == "pending_approval")
    return d


def list_pending_refunds(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM refund_requests WHERE status = 'pending_approval' ORDER BY created_at DESC;")
    rows = cursor.fetchall()
    conn.close()
    items = []
    for r in rows:
        d = dict(r)
        d["order_details"] = get_order(d["order_id"], db_path)
        d["requires_human_approval"] = True
        items.append(d)
    return items


def list_all_refunds(db_path: Optional[str] = None, *, requested_by: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    if requested_by is None:
        cursor.execute("SELECT * FROM refund_requests ORDER BY created_at DESC")
    else:
        cursor.execute(
            "SELECT * FROM refund_requests WHERE requested_by = ? ORDER BY created_at DESC", (requested_by,)
        )
    rows = cursor.fetchall()
    conn.close()
    items = []
    for r in rows:
        d = dict(r)
        d["order_details"] = get_order(d["order_id"], db_path)
        d["requires_human_approval"] = (d["status"] == "pending_approval")
        items.append(d)
    return items


def finalize_refund(audit: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Commit the decision, audit entry, and mock payment together."""
    now = datetime.now(timezone.utc).isoformat()
    refund_id = audit["refund_id"]
    decision = audit["action"]
    amount = audit["decided_amount"]
    reason = audit["decided_reason"]
    decider = audit["decider"]
    details = audit["details"]
    payment_id = details["payment_id"]
    payment_status = details["payment_status"]
    status = "completed" if decision == "approved" else "rejected"
    with closing(get_db_connection(db_path)) as conn, conn:
        updated = conn.execute(
            """UPDATE refund_requests
               SET status = ?, final_decision = ?, final_amount = ?, final_reason = ?,
                   decider = ?, payment_status = ?, updated_at = ?
               WHERE refund_id = ? AND final_decision IS NULL""",
            (status, decision, amount, reason, decider, payment_status, now, refund_id),
        )
        if not updated.rowcount:
            # A checkpoint replay must continue with the decision already recorded.
            recorded = conn.execute(
                """SELECT final_decision, final_amount, final_reason, decider, payment_status,
                          (SELECT payment_id FROM payments WHERE refund_id = r.refund_id LIMIT 1) AS payment_id
                   FROM refund_requests AS r WHERE refund_id = ?""",
                (refund_id,),
            ).fetchone()
            if recorded is None:
                raise LookupError(f"Refund {refund_id} does not exist")
            return dict(recorded)
        if payment_id is not None:
            conn.execute(
                """INSERT INTO payments (payment_id, refund_id, order_id, amount, status, processed_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (payment_id, refund_id, audit["order_id"], amount, payment_status, now),
            )
        conn.execute(
            """INSERT INTO audit_logs (audit_id, refund_id, order_id, action, decider,
                                       decided_amount, decided_reason, timestamp, details_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (audit["audit_id"], refund_id, audit["order_id"], decision, decider, amount,
             reason, now, json.dumps(details)),
        )
        return {"payment_id": payment_id, "payment_status": payment_status}


def get_audit_logs(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM audit_logs ORDER BY timestamp DESC;")
    rows = cursor.fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        if d.get("details_json"):
            try:
                d["details"] = json.loads(d["details_json"])
            except Exception:
                d["details"] = {}
        result.append(d)
    return result
