import os
import tempfile
import pytest
from langgraph.types import Command
from app.database import init_db, get_refund_request, get_audit_logs
from app.graph import get_compiled_graph


@pytest.fixture
def test_db():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    init_db(db_path)
    yield db_path
    if os.path.exists(db_path):
        os.remove(db_path)


def test_small_refund_auto_approved(test_db):
    """Small refund <= 100 should execute without interruption."""
    graph = get_compiled_graph(test_db)
    refund_id = "REF-TEST-SMALL"

    state = {
        "refund_id": refund_id,
        "order_id": "ORD-1005",  # Total $45.00
        "requested_amount": 45.00,
        "reason": "Customer changed mind",
        "threshold": 100.0,
        "db_path": test_db,
        "order": None,
        "order_found": False,
        "drafted_decision": None,
        "drafted_amount": None,
        "drafted_reason": None,
        "final_decision": None,
        "final_amount": None,
        "final_reason": None,
        "decider": None,
        "payment_id": None,
        "payment_status": None,
        "customer_message": None,
        "error": None
    }
    config = {"configurable": {"thread_id": refund_id}}
    res = graph.invoke(state, config)

    # Must complete automatically
    assert res["final_decision"] == "approved"
    assert res["final_amount"] == 45.00
    assert res["decider"] == "automated_agent"
    assert res["payment_status"] == "completed"
    assert "Dear Peter Parker" in res["customer_message"]

    # Graph should have no next step
    graph_state = graph.get_state(config)
    assert not graph_state.next

    # Audit log entry must exist
    logs = get_audit_logs(test_db)
    assert len(logs) == 1
    assert logs[0]["decider"] == "automated_agent"
    assert logs[0]["decided_amount"] == 45.00


def test_large_refund_interrupted_and_approved(test_db):
    """Large refund > 100 must pause at gate, then resume on human approval."""
    graph = get_compiled_graph(test_db)
    refund_id = "REF-TEST-LARGE-APP"

    state = {
        "refund_id": refund_id,
        "order_id": "ORD-1003",  # Total $175.00
        "requested_amount": 175.00,
        "reason": "Defective chair component",
        "threshold": 100.0,
        "db_path": test_db,
        "order": None,
        "order_found": False,
        "drafted_decision": None,
        "drafted_amount": None,
        "drafted_reason": None,
        "final_decision": None,
        "final_amount": None,
        "final_reason": None,
        "decider": None,
        "payment_id": None,
        "payment_status": None,
        "customer_message": None,
        "error": None
    }
    config = {"configurable": {"thread_id": refund_id}}
    res = graph.invoke(state, config)

    # Must have interrupted at gate
    graph_state = graph.get_state(config)
    assert graph_state.next == ("gate",)
    assert len(graph_state.tasks[0].interrupts) > 0

    # Resume with human approval
    resume_cmd = Command(resume={
        "action": "approve",
        "reviewer": "finance_lead"
    })
    res_resumed = graph.invoke(resume_cmd, config)

    assert res_resumed["final_decision"] == "approved"
    assert res_resumed["final_amount"] == 175.00
    assert res_resumed["decider"] == "finance_lead"
    assert res_resumed["payment_status"] == "completed"

    # Verify audit log
    logs = get_audit_logs(test_db)
    assert len(logs) == 1
    assert logs[0]["decider"] == "finance_lead"
    assert logs[0]["decided_amount"] == 175.00


def test_large_refund_edited_by_human(test_db):
    """Reviewer edits the refund amount and reason."""
    graph = get_compiled_graph(test_db)
    refund_id = "REF-TEST-LARGE-EDIT"

    state = {
        "refund_id": refund_id,
        "order_id": "ORD-1004",  # Total $120.00
        "requested_amount": 120.00,
        "reason": "Keyboard scratches",
        "threshold": 100.0,
        "db_path": test_db,
        "order": None,
        "order_found": False,
        "drafted_decision": None,
        "drafted_amount": None,
        "drafted_reason": None,
        "final_decision": None,
        "final_amount": None,
        "final_reason": None,
        "decider": None,
        "payment_id": None,
        "payment_status": None,
        "customer_message": None,
        "error": None
    }
    config = {"configurable": {"thread_id": refund_id}}
    graph.invoke(state, config)

    # Resume with edit: reduce amount to $80.00 with restocking fee
    resume_cmd = Command(resume={
        "action": "edit",
        "amount": 80.00,
        "reason": "Approved partial refund of $80; 30% restocking fee deducted.",
        "reviewer": "manager_dave"
    })
    res_resumed = graph.invoke(resume_cmd, config)

    assert res_resumed["final_decision"] == "approved"
    assert res_resumed["final_amount"] == 80.00
    assert "restocking fee" in res_resumed["final_reason"]
    assert res_resumed["decider"] == "manager_dave"
    assert res_resumed["payment_status"] == "completed"

    # Verify audit log
    logs = get_audit_logs(test_db)
    assert len(logs) == 1
    assert logs[0]["decider"] == "manager_dave"
    assert logs[0]["decided_amount"] == 80.00
    assert "restocking fee" in logs[0]["decided_reason"]


def test_large_refund_rejected_by_human(test_db):
    """Reviewer rejects the refund request."""
    graph = get_compiled_graph(test_db)
    refund_id = "REF-TEST-LARGE-REJ"

    state = {
        "refund_id": refund_id,
        "order_id": "ORD-1002",  # Total $350.00
        "requested_amount": 350.00,
        "reason": "Monitor opened and used for 4 months",
        "threshold": 100.0,
        "db_path": test_db,
        "order": None,
        "order_found": False,
        "drafted_decision": None,
        "drafted_amount": None,
        "drafted_reason": None,
        "final_decision": None,
        "final_amount": None,
        "final_reason": None,
        "decider": None,
        "payment_id": None,
        "payment_status": None,
        "customer_message": None,
        "error": None
    }
    config = {"configurable": {"thread_id": refund_id}}
    graph.invoke(state, config)

    # Resume with reject
    resume_cmd = Command(resume={
        "action": "reject",
        "reason": "Exceeds 30-day standard return window.",
        "reviewer": "finance_compliance"
    })
    res_resumed = graph.invoke(resume_cmd, config)

    assert res_resumed["final_decision"] == "rejected"
    assert res_resumed["final_amount"] == 0.0
    assert res_resumed["decider"] == "finance_compliance"
    assert res_resumed["payment_status"] == "no_payment_rejected"
    assert "could not be approved" in res_resumed["customer_message"].lower() or "declined" in res_resumed["customer_message"].lower()

    # Verify audit log
    logs = get_audit_logs(test_db)
    assert len(logs) == 1
    assert logs[0]["action"] == "rejected"
    assert logs[0]["decider"] == "finance_compliance"
    assert logs[0]["decided_amount"] == 0.0
