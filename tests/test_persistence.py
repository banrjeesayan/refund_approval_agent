import os
import tempfile
from langgraph.types import Command
from app.database import (
    init_db,
    create_refund_request,
    get_refund_request,
    list_pending_refunds,
    get_audit_logs,
)
from app.graph import get_compiled_graph


def test_pending_refund_survives_restart():
    """
    Validates that when a refund pauses at the human review gate,
    shutting down and restarting the system preserves the checkpoint
    and allows seamless resumption.
    """
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        # Phase 1: Initial process lifetime
        init_db(db_path)
        refund_id = "REF-PERSIST-100"

        create_refund_request({
            "refund_id": refund_id,
            "order_id": "ORD-1002",  # $350
            "requested_amount": 250.00,
            "reason": "Screen flickering",
            "status": "processing"
        }, db_path=db_path)

        graph1 = get_compiled_graph(db_path)
        config = {"configurable": {"thread_id": refund_id}}

        state1 = {
            "refund_id": refund_id,
            "order_id": "ORD-1002",
            "requested_amount": 250.00,
            "reason": "Screen flickering",
            "threshold": 100.0,
            "db_path": db_path,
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

        # Invoke until interrupt
        graph1.invoke(state1, config)

        # Verify it paused
        saved_state1 = graph1.get_state(config)
        assert saved_state1.next == ("gate",)
        assert len(saved_state1.tasks[0].interrupts) > 0

        # Verify DB status
        rec1 = get_refund_request(refund_id, db_path=db_path)
        assert rec1["status"] == "pending_approval"

        # -------------------------------------------------------------
        # SIMULATE SYSTEM RESTART / CONTAINER REBOOT
        # Dispose of graph1 and all memory objects
        # -------------------------------------------------------------
        del graph1
        del saved_state1

        # Phase 2: New process startup
        # Verify pending list from database
        pending = list_pending_refunds(db_path=db_path)
        assert len(pending) == 1
        assert pending[0]["refund_id"] == refund_id

        # Reconnect new compiled graph backed by the same disk file
        graph2 = get_compiled_graph(db_path)
        restored_state = graph2.get_state(config)

        # Checkpoint MUST be restored
        assert restored_state.next == ("gate",)
        assert len(restored_state.tasks[0].interrupts) > 0
        assert restored_state.values["refund_id"] == refund_id
        assert restored_state.values["drafted_amount"] == 250.00

        # Resume the pending workflow after restart
        resume_cmd = Command(resume={
            "action": "approve",
            "reviewer": "finance_post_restart"
        })
        final_state = graph2.invoke(resume_cmd, config)

        # Verify graph completed execution
        assert final_state["final_decision"] == "approved"
        assert final_state["final_amount"] == 250.00
        assert final_state["decider"] == "finance_post_restart"
        assert final_state["payment_status"] == "completed"

        # Verify record in database is now completed
        rec2 = get_refund_request(refund_id, db_path=db_path)
        assert rec2["status"] == "completed"
        assert rec2["decider"] == "finance_post_restart"

        # Verify audit log recorded
        logs = get_audit_logs(db_path=db_path)
        assert len(logs) == 1
        assert logs[0]["decider"] == "finance_post_restart"
        assert logs[0]["decided_amount"] == 250.00

        # Pending queue should now be empty
        assert len(list_pending_refunds(db_path=db_path)) == 0

    finally:
        if os.path.exists(db_path):
            os.remove(db_path)
