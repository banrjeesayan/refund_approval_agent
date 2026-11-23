import os
import json
import sqlite3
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
        order_id TEXT NOT NULL,
        requested_amount REAL NOT NULL,
        reason TEXT NOT NULL,
        status TEXT NOT NULL,
        drafted_decision TEXT,
        drafted_amount REAL,
        drafted_reason TEXT,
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
    """)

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


def create_refund_request(refund: Dict[str, Any], db_path: Optional[str] = None) -> None:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()
    cursor.execute(
        """INSERT INTO refund_requests (
            refund_id, order_id, requested_amount, reason, status,
            drafted_decision, drafted_amount, drafted_reason,
            final_decision, final_amount, final_reason, decider,
            payment_status, customer_message, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
        (
            refund["refund_id"],
            refund["order_id"],
            refund["requested_amount"],
            refund["reason"],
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


def update_refund_request(refund_id: str, updates: Dict[str, Any], db_path: Optional[str] = None) -> None:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    set_clauses = []
    values = []
    for k, v in updates.items():
        set_clauses.append(f"{k} = ?")
        values.append(v)
    values.append(refund_id)
    sql = f"UPDATE refund_requests SET {', '.join(set_clauses)} WHERE refund_id = ?;"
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


def list_all_refunds(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM refund_requests ORDER BY created_at DESC;")
    rows = cursor.fetchall()
    conn.close()
    items = []
    for r in rows:
        d = dict(r)
        d["order_details"] = get_order(d["order_id"], db_path)
        d["requires_human_approval"] = (d["status"] == "pending_approval")
        items.append(d)
    return items


def record_payment(payment: Dict[str, Any], db_path: Optional[str] = None) -> None:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()
    cursor.execute(
        """INSERT INTO payments (payment_id, refund_id, order_id, amount, status, processed_at)
           VALUES (?, ?, ?, ?, ?, ?);""",
        (
            payment["payment_id"],
            payment["refund_id"],
            payment["order_id"],
            payment["amount"],
            payment["status"],
            payment.get("processed_at", now),
        )
    )
    conn.commit()
    conn.close()


def record_audit_log(audit: Dict[str, Any], db_path: Optional[str] = None) -> None:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    now = datetime.now(timezone.utc).isoformat()
    details_json = json.dumps(audit.get("details", {}))
    cursor.execute(
        """INSERT INTO audit_logs (audit_id, refund_id, order_id, action, decider, decided_amount, decided_reason, timestamp, details_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);""",
        (
            audit["audit_id"],
            audit["refund_id"],
            audit["order_id"],
            audit["action"],
            audit["decider"],
            audit["decided_amount"],
            audit["decided_reason"],
            audit.get("timestamp", now),
            details_json,
        )
    )
    conn.commit()
    conn.close()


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
