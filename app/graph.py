import uuid
from typing import TypedDict, Optional, Dict, Any
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from langgraph.checkpoint.sqlite import SqliteSaver
import sqlite3

from app.config import settings
from app.database import (
    get_order,
    create_refund_request,
    update_refund_request,
    record_payment,
    record_audit_log,
    get_db_path,
)


class RefundGraphState(TypedDict):
    refund_id: str
    order_id: str
    requested_amount: float
    reason: str
    threshold: float
    db_path: str
    order: Optional[Dict[str, Any]]
    order_found: bool
    drafted_decision: Optional[str]  # "approve", "partial", "deny"
    drafted_amount: Optional[float]
    drafted_reason: Optional[str]
    final_decision: Optional[str]    # "approved", "rejected"
    final_amount: Optional[float]
    final_reason: Optional[str]
    decider: Optional[str]           # "automated_agent" or reviewer identifier
    payment_id: Optional[str]
    payment_status: Optional[str]
    customer_message: Optional[str]
    error: Optional[str]


def intake_node(state: RefundGraphState) -> Dict[str, Any]:
    """Step 1: Read refund request and lookup order in mock orders table."""
    order = get_order(state["order_id"], db_path=state.get("db_path"))
    if not order:
        return {
            "order_found": False,
            "order": None,
            "error": f"Order '{state['order_id']}' not found in orders database."
        }
    return {
        "order_found": True,
        "order": order,
        "error": None
    }


def assess_node(state: RefundGraphState) -> Dict[str, Any]:
    """Step 2: Model drafts a decision (approve, partial, deny), amount, and reason."""
    if not state.get("order_found"):
        drafted_dec = "deny"
        drafted_amt = 0.0
        drafted_reason = state.get("error", "Order not found")
    else:
        order = state["order"]
        order_total = float(order["total_amount"])
        req_amt = float(state["requested_amount"])
        reason = state["reason"].strip()

        # LLM or deterministic fallback
        if req_amt > order_total:
            drafted_dec = "partial"
            drafted_amt = order_total
            drafted_reason = (
                f"Requested amount (${req_amt:.2f}) exceeds total order value (${order_total:.2f}). "
                f"Adjusted to order total."
            )
        else:
            reason_lower = reason.lower()
            if any(term in reason_lower for term in ["fraud", "stolen", "unauthorized charge", "chargeback"]):
                drafted_dec = "deny"
                drafted_amt = 0.0
                drafted_reason = f"Denied by automated risk assessment: flagged keyword in reason '{reason}'."
            elif req_amt < order_total and ("partial" in reason_lower or "missing" in reason_lower or "part" in reason_lower):
                drafted_dec = "partial"
                drafted_amt = req_amt
                drafted_reason = f"Drafted partial refund of ${req_amt:.2f} based on reason: '{reason}'."
            else:
                drafted_dec = "approve"
                drafted_amt = req_amt
                drafted_reason = f"Approved within standard return policy for reason: '{reason}'."

    # Persist drafted assessment to DB so pending list has immediate access
    update_refund_request(
        state["refund_id"],
        {
            "drafted_decision": drafted_dec,
            "drafted_amount": drafted_amt,
            "drafted_reason": drafted_reason
        },
        db_path=state.get("db_path")
    )

    return {
        "drafted_decision": drafted_dec,
        "drafted_amount": drafted_amt,
        "drafted_reason": drafted_reason
    }


def gate_node(state: RefundGraphState) -> Dict[str, Any]:
    """Step 3: Pause graph if drafted amount exceeds threshold; otherwise continue."""
    threshold = state.get("threshold", settings.APPROVAL_THRESHOLD)
    drafted_amt = state.get("drafted_amount", 0.0)

    # If amount exceeds threshold, trigger interrupt to pause for human review
    if drafted_amt > threshold:
        # Mark status as pending in database
        update_refund_request(
            state["refund_id"],
            {"status": "pending_approval"},
            db_path=state.get("db_path")
        )

        human_response = interrupt({
            "type": "human_approval_required",
            "refund_id": state["refund_id"],
            "order_id": state["order_id"],
            "requested_amount": state["requested_amount"],
            "reason": state["reason"],
            "drafted_decision": state["drafted_decision"],
            "drafted_amount": state["drafted_amount"],
            "drafted_reason": state["drafted_reason"],
            "threshold": threshold,
            "order": state.get("order")
        })

        # Resumed with Command(resume=human_response)
        action = human_response.get("action", "approve")
        reviewer = human_response.get("reviewer", "finance_reviewer")

        if action == "reject":
            return {
                "final_decision": "rejected",
                "final_amount": 0.0,
                "final_reason": human_response.get("reason", "Refund request rejected by finance reviewer."),
                "decider": reviewer
            }
        elif action == "edit":
            edited_amount = float(human_response.get("amount", state["drafted_amount"]))
            edited_reason = human_response.get("reason", state["drafted_reason"])
            return {
                "final_decision": "approved",
                "final_amount": edited_amount,
                "final_reason": edited_reason,
                "decider": reviewer
            }
        else:  # approve as drafted
            return {
                "final_decision": "approved",
                "final_amount": state["drafted_amount"],
                "final_reason": state["drafted_reason"],
                "decider": reviewer
            }

    # Under or equal to threshold: auto-approved by agent
    return {
        "final_decision": "approved" if state["drafted_decision"] != "deny" else "rejected",
        "final_amount": state["drafted_amount"],
        "final_reason": state["drafted_reason"],
        "decider": "automated_agent"
    }


def execute_node(state: RefundGraphState) -> Dict[str, Any]:
    """Step 4: Record refund in mock payments table and finance audit log."""
    db_path = state.get("db_path")
    final_dec = state["final_decision"]
    final_amt = float(state["final_amount"])

    if final_dec == "approved" and final_amt > 0:
        pay_id = f"PAY-{uuid.uuid4().hex[:8].upper()}"
        pay_status = "completed"
        record_payment({
            "payment_id": pay_id,
            "refund_id": state["refund_id"],
            "order_id": state["order_id"],
            "amount": final_amt,
            "status": pay_status
        }, db_path=db_path)
    else:
        pay_id = None
        pay_status = "no_payment_rejected"

    # Record in audit log: who decided what and when
    audit_id = f"AUD-{uuid.uuid4().hex[:8].upper()}"
    record_audit_log({
        "audit_id": audit_id,
        "refund_id": state["refund_id"],
        "order_id": state["order_id"],
        "action": final_dec,
        "decider": state["decider"],
        "decided_amount": final_amt,
        "decided_reason": state["final_reason"],
        "details": {
            "requested_amount": state["requested_amount"],
            "requested_reason": state["reason"],
            "drafted_amount": state.get("drafted_amount"),
            "drafted_reason": state.get("drafted_reason"),
            "payment_id": pay_id,
            "payment_status": pay_status
        }
    }, db_path=db_path)

    # Update refund request row in database
    update_refund_request(
        state["refund_id"],
        {
            "status": "completed" if final_dec == "approved" else "rejected",
            "final_decision": final_dec,
            "final_amount": final_amt,
            "final_reason": state["final_reason"],
            "decider": state["decider"],
            "payment_status": pay_status
        },
        db_path=db_path
    )

    return {
        "payment_id": pay_id,
        "payment_status": pay_status
    }


def notify_node(state: RefundGraphState) -> Dict[str, Any]:
    """Step 5: Draft customer notification message."""
    customer_name = "Customer"
    if state.get("order") and state["order"].get("customer_name"):
        customer_name = state["order"]["customer_name"]

    if state["final_decision"] == "approved":
        msg = (
            f"Dear {customer_name},\n\n"
            f"Your refund request for Order #{state['order_id']} has been approved for "
            f"${state['final_amount']:.2f}.\n"
            f"Reason: {state['final_reason']}\n"
            f"The funds will appear in your account in 3-5 business days."
        )
    else:
        msg = (
            f"Dear {customer_name},\n\n"
            f"Your refund request for Order #{state['order_id']} has been declined.\n"
            f"Reason: {state['final_reason']}\n"
            f"If you believe this is in error, please reply to this notice or contact support."
        )

    update_refund_request(
        state["refund_id"],
        {"customer_message": msg},
        db_path=state.get("db_path")
    )

    return {
        "customer_message": msg
    }


def build_refund_graph():
    """Builds and compiles the StateGraph workflow."""
    builder = StateGraph(RefundGraphState)
    builder.add_node("intake", intake_node)
    builder.add_node("assess", assess_node)
    builder.add_node("gate", gate_node)
    builder.add_node("execute", execute_node)
    builder.add_node("notify", notify_node)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "assess")
    builder.add_edge("assess", "gate")
    builder.add_edge("gate", "execute")
    builder.add_edge("execute", "notify")
    builder.add_edge("notify", END)

    return builder


def get_compiled_graph(db_path: Optional[str] = None):
    """Returns a compiled graph backed by SqliteSaver checkpointer."""
    path = get_db_path(db_path)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    saver = SqliteSaver(conn)
    saver.setup()
    builder = build_refund_graph()
    return builder.compile(checkpointer=saver)
