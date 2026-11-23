import os
import tempfile
import pytest
from fastapi.testclient import TestClient
from app.config import settings
from app.database import init_db
from app.api import app


@pytest.fixture
def client():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    old_db = settings.DATABASE_PATH
    settings.DATABASE_PATH = db_path
    init_db(db_path)

    with TestClient(app) as test_client:
        yield test_client

    settings.DATABASE_PATH = old_db
    if os.path.exists(db_path):
        os.remove(db_path)


def test_health_check(client):
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["threshold"] == 100.0
    assert data["database"] == "connected"
    assert data["mock_orders_count"] == 5


def test_list_orders(client):
    res = client.get("/orders")
    assert res.status_code == 200
    orders = res.json()
    assert len(orders) == 5
    order_ids = [o["order_id"] for o in orders]
    assert "ORD-1001" in order_ids
    assert "ORD-1005" in order_ids


def test_small_refund_flow_api(client):
    """Small refund <= 100 goes straight through."""
    payload = {
        "order_id": "ORD-1005",  # $45.00
        "amount": 45.00,
        "reason": "Customer changed mind before opening"
    }
    res = client.post("/refunds", json=payload)
    assert res.status_code == 201
    data = res.json()
    assert data["status"] == "completed"
    assert data["final_amount"] == 45.00
    assert data["decider"] == "automated_agent"
    assert not data["requires_human_approval"]

    # Pending list should remain empty
    pending_res = client.get("/refunds/pending")
    assert pending_res.status_code == 200
    assert len(pending_res.json()) == 0

    # Audit log should have this automated entry
    audit_res = client.get("/audit-logs")
    logs = audit_res.json()
    assert len(logs) == 1
    assert logs[0]["decider"] == "automated_agent"
    assert logs[0]["decided_amount"] == 45.00


def test_large_refund_approval_flow_api(client):
    """Large refund > 100 pauses, appears in pending, and is approved."""
    payload = {
        "order_id": "ORD-1003",  # $175.00
        "amount": 175.00,
        "reason": "Office chair tilt lock broken"
    }
    create_res = client.post("/refunds", json=payload)
    assert create_res.status_code == 201
    refund = create_res.json()
    assert refund["status"] == "pending_approval"
    assert refund["requires_human_approval"]
    refund_id = refund["refund_id"]

    # Check pending list
    pending_res = client.get("/refunds/pending")
    assert pending_res.status_code == 200
    pending_items = pending_res.json()
    assert any(it["refund_id"] == refund_id for it in pending_items)

    # Approve as drafted
    dec_res = client.post(f"/refunds/{refund_id}/decision", json={
        "action": "approve",
        "reviewer": "finance_sarah"
    })
    assert dec_res.status_code == 200
    dec_data = dec_res.json()
    assert dec_data["status"] == "completed"
    assert dec_data["final_amount"] == 175.00
    assert dec_data["decider"] == "finance_sarah"

    # Pending list should now be empty
    pending_after = client.get("/refunds/pending").json()
    assert len(pending_after) == 0


def test_large_refund_edit_flow_api(client):
    """Large refund edited by reviewer (amount changed from 120 to 80)."""
    payload = {
        "order_id": "ORD-1004",  # $120.00
        "amount": 120.00,
        "reason": "Keyboard spacebar sticky"
    }
    create_res = client.post("/refunds", json=payload)
    refund_id = create_res.json()["refund_id"]

    # Reviewer edits amount to $80.00
    edit_res = client.post(f"/refunds/{refund_id}/decision", json={
        "action": "edit",
        "amount": 80.00,
        "reason": "Partial refund approved: replacement keycaps issued, 33% retained.",
        "reviewer": "hardware_lead"
    })
    assert edit_res.status_code == 200
    edit_data = edit_res.json()
    assert edit_data["status"] == "completed"
    assert edit_data["final_amount"] == 80.00
    assert "replacement keycaps" in edit_data["final_reason"]
    assert edit_data["decider"] == "hardware_lead"


def test_large_refund_reject_flow_api(client):
    """Large refund rejected by reviewer."""
    payload = {
        "order_id": "ORD-1002",  # $350.00
        "amount": 350.00,
        "reason": "Changed my mind after 90 days"
    }
    create_res = client.post("/refunds", json=payload)
    refund_id = create_res.json()["refund_id"]

    reject_res = client.post(f"/refunds/{refund_id}/decision", json={
        "action": "reject",
        "reason": "Return request is outside policy limit (exceeds 30 days).",
        "reviewer": "compliance_officer"
    })
    assert reject_res.status_code == 200
    reject_data = reject_res.json()
    assert reject_data["status"] == "rejected"
    assert reject_data["final_amount"] == 0.0
    assert reject_data["decider"] == "compliance_officer"


def test_full_three_decisions_audit_log(client):
    """
    Submits small refund, large approved, large edited, and large rejected.
    Verifies the audit log captures all four operations with proper deciders and amounts.
    """
    # 1. Small auto
    client.post("/refunds", json={"order_id": "ORD-1005", "amount": 45.0, "reason": "Small item return"})

    # 2. Large approved
    r2 = client.post("/refunds", json={"order_id": "ORD-1003", "amount": 175.0, "reason": "Chair defect"}).json()
    client.post(f"/refunds/{r2['refund_id']}/decision", json={"action": "approve", "reviewer": "lead_1"})

    # 3. Large edited
    r3 = client.post("/refunds", json={"order_id": "ORD-1004", "amount": 120.0, "reason": "Keyboard issue"}).json()
    client.post(f"/refunds/{r3['refund_id']}/decision", json={"action": "edit", "amount": 75.0, "reason": "Adjusted", "reviewer": "lead_2"})

    # 4. Large rejected
    r4 = client.post("/refunds", json={"order_id": "ORD-1002", "amount": 350.0, "reason": "No longer needed"}).json()
    client.post(f"/refunds/{r4['refund_id']}/decision", json={"action": "reject", "reason": "Denied", "reviewer": "lead_3"})

    audit_res = client.get("/audit-logs")
    assert audit_res.status_code == 200
    logs = audit_res.json()
    assert len(logs) == 4

    deciders = [l["decider"] for l in logs]
    assert "automated_agent" in deciders
    assert "lead_1" in deciders
    assert "lead_2" in deciders
    assert "lead_3" in deciders


def test_nonexistent_order_returns_404(client):
    res = client.post("/refunds", json={"order_id": "ORD-9999", "amount": 50.0, "reason": "Nonexistent"})
    assert res.status_code == 404


def test_html_ui_renders(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Refund Operations Agent" in res.text
    assert "Pending Review Queue" in res.text
