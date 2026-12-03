from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app.config import settings
from app.api import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_PATH", str(tmp_path / "refunds.db"))
    monkeypatch.setattr(settings, "LLM_PROVIDER", "rules")
    monkeypatch.setattr(settings, "SUPPORT_USERNAME", "support")
    monkeypatch.setattr(settings, "FINANCE_USERNAME", "finance")
    monkeypatch.setattr(settings, "SUPPORT_PASSWORD", "support-test-password")
    monkeypatch.setattr(settings, "FINANCE_PASSWORD", "finance-test-password")
    monkeypatch.setattr(settings, "SESSION_COOKIE_SECURE", False)

    with TestClient(app) as guest:
        support, finance = TestClient(app), TestClient(app)
        for session, name in ((support, "support"), (finance, "finance")):
            response = session.post("/auth/login", json={"username": name, "password": f"{name}-test-password"})
            assert response.status_code == 200
        yield SimpleNamespace(guest=guest, support=support, finance=finance)


def test_health_check(client):
    res = client.guest.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["threshold"] == 100.0
    assert data["database"] == "connected"
    assert data["mock_orders_count"] == 5


def test_list_orders(client):
    res = client.support.get("/orders")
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
    res = client.support.post("/refunds", json=payload)
    assert res.status_code == 201
    data = res.json()
    assert data["status"] == "completed"
    assert data["final_amount"] == 45.00
    assert data["decider"] == "automated_agent"
    assert not data["requires_human_approval"]

    # Pending list should remain empty
    pending_res = client.finance.get("/refunds/pending")
    assert pending_res.status_code == 200
    assert len(pending_res.json()) == 0

    # Audit log should have this automated entry
    audit_res = client.finance.get("/audit-logs")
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
    create_res = client.support.post("/refunds", json=payload)
    assert create_res.status_code == 201
    refund = create_res.json()
    assert refund["status"] == "pending_approval"
    assert refund["requires_human_approval"]
    refund_id = refund["refund_id"]

    # Check pending list
    pending_res = client.finance.get("/refunds/pending")
    assert pending_res.status_code == 200
    pending_items = pending_res.json()
    assert any(it["refund_id"] == refund_id for it in pending_items)

    # Approve as drafted
    dec_res = client.finance.post(f"/refunds/{refund_id}/decision", json={
        "action": "approve"
    })
    assert dec_res.status_code == 200
    dec_data = dec_res.json()
    assert dec_data["status"] == "completed"
    assert dec_data["final_amount"] == 175.00
    assert dec_data["decider"] == "finance"

    # Pending list should now be empty
    pending_after = client.finance.get("/refunds/pending").json()
    assert len(pending_after) == 0


def test_large_refund_edit_flow_api(client):
    """Large refund edited by reviewer (amount changed from 120 to 80)."""
    payload = {
        "order_id": "ORD-1004",  # $120.00
        "amount": 120.00,
        "reason": "Keyboard spacebar sticky"
    }
    create_res = client.support.post("/refunds", json=payload)
    refund_id = create_res.json()["refund_id"]

    # Reviewer edits amount to $80.00
    edit_res = client.finance.post(f"/refunds/{refund_id}/decision", json={
        "action": "edit",
        "amount": 80.00,
        "reason": "Partial refund approved: replacement keycaps issued, 33% retained."
    })
    assert edit_res.status_code == 200
    edit_data = edit_res.json()
    assert edit_data["status"] == "completed"
    assert edit_data["final_amount"] == 80.00
    assert "replacement keycaps" in edit_data["final_reason"]
    assert edit_data["decider"] == "finance"


def test_large_refund_reject_flow_api(client):
    """Large refund rejected by reviewer."""
    payload = {
        "order_id": "ORD-1002",  # $350.00
        "amount": 350.00,
        "reason": "Changed my mind after 90 days"
    }
    create_res = client.support.post("/refunds", json=payload)
    refund_id = create_res.json()["refund_id"]

    reject_res = client.finance.post(f"/refunds/{refund_id}/decision", json={
        "action": "reject",
        "reason": "Return request is outside policy limit (exceeds 30 days)."
    })
    assert reject_res.status_code == 200
    reject_data = reject_res.json()
    assert reject_data["status"] == "rejected"
    assert reject_data["final_amount"] == 0.0
    assert reject_data["decider"] == "finance"


def test_full_three_decisions_audit_log(client):
    """
    Submits small refund, large approved, large edited, and large rejected.
    Verifies the audit log captures all four operations with proper deciders and amounts.
    """
    # 1. Small auto
    client.support.post("/refunds", json={"order_id": "ORD-1005", "amount": 45.0, "reason": "Small item return"})

    # 2. Large approved
    r2 = client.support.post("/refunds", json={"order_id": "ORD-1003", "amount": 175.0, "reason": "Chair defect"}).json()
    client.finance.post(f"/refunds/{r2['refund_id']}/decision", json={"action": "approve"})

    # 3. Large edited
    r3 = client.support.post("/refunds", json={"order_id": "ORD-1004", "amount": 120.0, "reason": "Keyboard issue"}).json()
    client.finance.post(f"/refunds/{r3['refund_id']}/decision", json={"action": "edit", "amount": 75.0, "reason": "Adjusted"})

    # 4. Large rejected
    r4 = client.support.post("/refunds", json={"order_id": "ORD-1002", "amount": 350.0, "reason": "No longer needed"}).json()
    client.finance.post(f"/refunds/{r4['refund_id']}/decision", json={"action": "reject", "reason": "Denied"})

    audit_res = client.finance.get("/audit-logs")
    assert audit_res.status_code == 200
    logs = audit_res.json()
    assert len(logs) == 4

    deciders = [l["decider"] for l in logs]
    assert "automated_agent" in deciders
    assert deciders.count("finance") == 3


def test_nonexistent_order_returns_404(client):
    res = client.support.post("/refunds", json={"order_id": "ORD-9999", "amount": 50.0, "reason": "Nonexistent"})
    assert res.status_code == 404


def test_html_ui_renders(client):
    res = client.guest.get("/")
    assert res.status_code == 200
    assert "Refund Operations Agent" in res.text
    assert "Pending Review Queue" in res.text


def test_reason_only_edit_preserves_amount_and_records_reviewer(client):
    result = client.support.post("/refunds", json={
        "order_id": "ORD-1003", "amount": 150, "reason": "Broken chair"
    }).json()
    path = f"/refunds/{result['refund_id']}/decision"
    invalid = client.finance.post(path, json={"action": "edit", "amount": 160})
    assert invalid.status_code == 422
    assert len(client.finance.get("/refunds/pending").json()) == 1

    decision = client.finance.post(path, json={
        "action": "edit", "reason": "Confirmed shipping damage."
    })
    assert decision.status_code == 200
    assert decision.json()["final_amount"] == result["drafted_amount"]
    assert "Confirmed shipping damage." in decision.json()["customer_message"]
    assert client.finance.post(path, json={"action": "approve"}).status_code == 400
    audit, = client.finance.get("/audit-logs").json()
    assert audit["decider"] == "finance"
    assert audit["details"]["review_action"] == "edit"


def test_drafted_amount_at_threshold_resolves_automatically(client):
    decision = client.support.post("/refunds", json={
        "order_id": "ORD-1003", "amount": 100, "reason": "Item arrived damaged"
    })
    assert decision.status_code == 201
    assert decision.json()["status"] == "completed"
    assert decision.json()["final_amount"] == 100


def test_denial_preserves_requested_amount_and_keeps_internal_reason_out_of_message(client, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr("app.graph.get_gemini_api_keys", lambda: ["test-key"])
    internal_reason = "The request contains no usable description."
    monkeypatch.setattr("app.graph.call_gemini_assessment", lambda *args: {
        "decision": "deny", "amount": 0.0, "reason": internal_reason,
    })

    response = client.support.post("/refunds", json={
        "order_id": "ORD-1003", "amount": 100, "reason": "abc",
    })
    assert response.status_code == 201
    result = response.json()
    assert result["requested_amount"] == 100
    assert result["drafted_decision"] == "deny"
    assert result["final_amount"] == 0
    assert result["assessment_source"] == "gemini"
    assert result["final_reason"] == internal_reason
    assert "No refund was issued." in result["customer_message"]
    assert internal_reason not in result["customer_message"]
    audit, = client.finance.get("/audit-logs").json()
    assert audit["details"]["assessment_source"] == "gemini"


def test_guided_intake_checks_item_membership_and_preserves_customer_report(client, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr("app.graph.get_gemini_api_keys", lambda: ["test-key"])

    def draft(order, amount, reason, keys, context):
        assert context["selected_item"]["sku"] == "SKU-KEYBOARD-RGB"
        assert context["reported_issue"] == "Does not work"
        assert reason == "Several keys stop responding after startup."
        return {"decision": "approve", "amount": amount, "reason": "Keyboard malfunction reported."}

    monkeypatch.setattr("app.graph.call_gemini_assessment", draft)
    claim = {
        "order_id": "ORD-1004", "item_sku": "SKU-KEYBOARD-RGB", "issue_type": "defective",
        "amount": 80, "reason": "Several keys stop responding after startup.",
    }
    wrong_item = client.support.post("/refunds", json={**claim, "item_sku": "SKU-CHAIR-ERGO"})
    assert wrong_item.status_code == 422
    assert client.support.post("/refunds", json={**claim, "amount": 81}).status_code == 422
    response = client.support.post("/refunds", json=claim)
    assert response.status_code == 201
    result = client.support.get(f"/refunds/{response.json()['refund_id']}").json()
    for field in ("item_sku", "issue_type", "reason"):
        assert result[field] == claim[field]
    audit, = client.finance.get("/audit-logs").json()
    assert audit["details"]["item_sku"] == claim["item_sku"]


def test_roles_enforced_and_audit_uses_authenticated_reviewer(client):
    payload = {"order_id": "ORD-1003", "amount": 150, "reason": "Broken chair leg"}
    assert client.guest.post("/refunds", json=payload).status_code == 401
    assert client.guest.get("/refunds/pending").status_code == 401
    assert client.finance.post("/refunds", json=payload).status_code == 403
    assert client.support.get("/refunds/pending").status_code == 403
    assert client.support.get("/audit-logs").status_code == 403
    refund = client.support.post("/refunds", json=payload).json()
    assert refund["requested_by"] == "support"
    assert client.support.get("/refunds").json()[0]["refund_id"] == refund["refund_id"]
    path = f"/refunds/{refund['refund_id']}/decision"
    assert client.support.post(path, json={"action": "approve"}).status_code == 403
    assert client.finance.post(path, json={"action": "approve"}, headers={"Origin": "https://unrelated.example"}).status_code == 403
    result = client.finance.post(path, json={"action": "approve", "reviewer": "forged-reviewer"}).json()
    assert result["decider"] == "finance"
    audit, = client.finance.get("/audit-logs").json()
    assert audit["decider"] == "finance"
    assert audit["details"]["requested_by"] == "support"
    session = client.finance.cookies["refund_session"]
    assert client.finance.post("/auth/logout").status_code == 204
    assert client.guest.get("/auth/me", headers={"Cookie": f"refund_session={session}"}).status_code == 401


def test_same_identity_cannot_review_its_own_refund(client, monkeypatch):
    refund = client.support.post("/refunds", json={
        "order_id": "ORD-1003", "amount": 150, "reason": "Broken chair leg"
    }).json()
    monkeypatch.setattr(settings, "SUPPORT_USERNAME", "new-support")
    monkeypatch.setattr(settings, "FINANCE_USERNAME", "support")
    response = client.finance.post("/auth/login", json={"username": "support", "password": "finance-test-password"})
    assert response.status_code == 200
    assert client.finance.get("/refunds/pending").json() == []
    assert client.finance.post(f"/refunds/{refund['refund_id']}/decision", json={"action": "approve"}).status_code == 403
    assert client.finance.get("/audit-logs").json() == []
    login = client.support.post("/auth/login", json={"username": "new-support", "password": "support-test-password"})
    assert login.status_code == 200
    assert client.support.get("/refunds").json() == []
    assert client.support.get(f"/refunds/{refund['refund_id']}").status_code == 404
