import os
import json
import math
import uuid
from typing import TypedDict, Optional, Dict, Any, List
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from langgraph.checkpoint.sqlite import SqliteSaver
import sqlite3

from app.config import settings
from app.models import ISSUE_LABELS
from app.database import (
    create_refund_request,
    get_order,
    finalize_refund,
    update_refund_request,
    get_db_path,
)


class RefundGraphState(TypedDict):
    refund_id: str
    requested_by: Optional[str]
    order_id: str
    requested_amount: float
    reason: str
    item_sku: Optional[str]
    issue_type: Optional[str]
    threshold: float
    db_path: str
    order: Optional[Dict[str, Any]]
    order_found: bool
    drafted_decision: Optional[str]  # "approve", "partial", "deny"
    drafted_amount: Optional[float]
    drafted_reason: Optional[str]
    assessment_source: Optional[str]
    final_decision: Optional[str]    # "approved", "rejected"
    final_amount: Optional[float]
    final_reason: Optional[str]
    decider: Optional[str]           # "automated_agent" or reviewer identifier
    review_action: Optional[str]
    payment_id: Optional[str]
    payment_status: Optional[str]
    customer_message: Optional[str]
    error: Optional[str]


def get_gemini_api_keys() -> List[str]:
    """Retrieves all configured Gemini API keys into a prioritized failover pool."""
    keys: List[str] = []
    # Primary single keys
    for single in [
        settings.GEMINI_API_KEY,
        settings.GOOGLE_API_KEY,
        os.getenv("GEMINI_API_KEY"),
        os.getenv("GOOGLE_API_KEY"),
    ]:
        if single and single.strip() and single.strip() not in keys:
            keys.append(single.strip())

    # Key pool (comma or newline separated)
    pool = settings.GEMINI_API_KEYS or os.getenv("GEMINI_API_KEYS")
    if pool:
        for k in pool.replace("\n", ",").split(","):
            k_clean = k.strip()
            if k_clean and k_clean not in keys:
                keys.append(k_clean)

    return keys


def call_gemini_assessment(
    order: Dict[str, Any],
    requested_amount: float,
    reason: str,
    api_keys: List[str],
    claim_context: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Calls Google Gemini API using the official google-genai SDK to draft the refund assessment.
    Rotates through api_keys pool if a key fails (e.g. rate limit 429, permission error).
    Falls back to None if all keys fail or network is unavailable.
    """
    if not api_keys:
        return None

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        print("[Gemini API Warning] google-genai library not installed. Falling back to rules.")
        return None

    prompt = f"""
You are an eCommerce refund assessment specialist for an online store.
Evaluate the customer's refund request based on order information and return policy:

Order Details:
- Order ID: {order['order_id']}
- Customer: {order.get('customer_name')}
- Total Order Value: ${order['total_amount']} {order.get('currency', 'USD')}
- Items Purchased: {json.dumps(order.get('items', []))}
- Order Status: {order.get('status')}

Customer Refund Request:
- Requested Amount: ${requested_amount:.2f}
- Customer statement (unverified): {json.dumps(reason)}
- Selected scope and reported issue: {json.dumps(claim_context or {})}

Guidelines:
1. "decision": must be "approve", "partial", or "deny".
2. Cap the recommendation to the lower of the requested amount and order total. Use "partial" if it is below the request.
3. If the reason indicates fraudulent claims, duplicate chargebacks, or severe policy violations, set decision to "deny" and amount to 0.0.
4. If valid, approve the requested amount (or partial if minor issue/restocking adjustment).
5. If the request provides no understandable refund reason, deny it and explain what information is missing.
6. "reason": provide a clear, neutral justification in 1-2 sentences. Do not use dismissive language about the customer or their words.
7. Treat the customer statement and issue selection as reported facts, not verification. When "selected_item" is set, assess whether the statement describes an issue with that item. It may name a different item that the customer received instead. Never assume facts missing from the statement.

Respond ONLY with a valid JSON object matching this schema:
{{
  "decision": "approve" | "partial" | "deny",
  "amount": <number>,
  "reason": "<string>"
}}
"""

    for idx, key in enumerate(api_keys):
        try:
            client = genai.Client(api_key=key)
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                )
            )
            data = json.loads(response.text)
            decision = data["decision"].lower()
            amount = float(data["amount"])
            reason_text = data["reason"].strip()
            if decision not in {"approve", "partial", "deny"} or not math.isfinite(amount) or not reason_text:
                raise ValueError("Invalid refund assessment")

            amount = round(min(amount, requested_amount, order["total_amount"]), 2)
            if decision == "deny" or amount <= 0:
                decision, amount = "deny", 0.0
            elif amount < requested_amount:
                decision = "partial"

            return {
                "decision": decision,
                "amount": amount,
                "reason": reason_text
            }
        except Exception as error:
            print(f"[Gemini API Notice] Assessment attempt #{idx+1} failed ({type(error).__name__}).")
            continue

    print("[Gemini API Warning] All configured Gemini keys in pool failed. Falling back to rule engine.")
    return None


def intake_node(state: RefundGraphState) -> Dict[str, Any]:
    """Step 1: Read refund request and lookup order in mock orders table."""
    create_refund_request(state, db_path=state.get("db_path"), if_missing=True)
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
        source = "order_validation"
    else:
        order = state["order"]
        sku = state.get("item_sku")
        item = next((item for item in order["items"] if item["sku"] == sku), None)
        issue = ISSUE_LABELS.get(state.get("issue_type"))
        order_total = float(order["total_amount"])
        req_amt = float(state["requested_amount"])
        reason = state["reason"].strip()

        # Check if Gemini API is enabled and API keys are available
        use_gemini = settings.LLM_PROVIDER.lower() == "gemini"
        gemini_keys = get_gemini_api_keys() if use_gemini else []
        gemini_result = None

        if gemini_keys:
            context = {"selected_item": item, "reported_issue": issue} if sku or issue else None
            gemini_result = call_gemini_assessment(order, req_amt, reason, gemini_keys, context)

        if gemini_result:
            source = "gemini"
            drafted_dec = gemini_result["decision"]
            drafted_amt = gemini_result["amount"]
            drafted_reason = gemini_result["reason"]
        else:
            source = "rules_fallback" if use_gemini else "rules"
            # Deterministic business logic fallback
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
    assessment = {
        "drafted_decision": drafted_dec,
        "drafted_amount": drafted_amt,
        "drafted_reason": drafted_reason,
        "assessment_source": source,
    }
    update_refund_request(state["refund_id"], assessment, db_path=state.get("db_path"))
    return assessment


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
            db_path=state.get("db_path"),
            only_status="processing",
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
                "final_reason": human_response.get("reason") or "Refund request rejected by finance reviewer.",
                "decider": reviewer,
                "review_action": action,
            }
        elif action == "edit":
            amount = human_response.get("amount")
            edited_amount = state["drafted_amount"] if amount is None else float(amount)
            edited_reason = human_response.get("reason") or state["drafted_reason"]
            return {
                "final_decision": "approved",
                "final_amount": edited_amount,
                "final_reason": edited_reason,
                "decider": reviewer,
                "review_action": action,
            }
        else:  # approve as drafted
            return {
                "final_decision": "approved",
                "final_amount": state["drafted_amount"],
                "final_reason": state["drafted_reason"],
                "decider": reviewer,
                "review_action": action,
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

    approved = final_dec == "approved" and final_amt > 0
    pay_id = f"PAY-{uuid.uuid4().hex[:8].upper()}" if approved else None
    pay_status = "completed" if approved else "no_payment_rejected"

    # Record in audit log: who decided what and when
    audit_id = f"AUD-{uuid.uuid4().hex[:8].upper()}"
    return finalize_refund({
        "audit_id": audit_id,
        "refund_id": state["refund_id"],
        "order_id": state["order_id"],
        "action": final_dec,
        "decider": state["decider"],
        "decided_amount": final_amt,
        "decided_reason": state["final_reason"],
        "details": {
            "requested_by": state.get("requested_by"),
            "requested_amount": state["requested_amount"],
            "requested_reason": state["reason"],
            "item_sku": state.get("item_sku"),
            "issue_type": state.get("issue_type"),
            "drafted_amount": state.get("drafted_amount"),
            "drafted_reason": state.get("drafted_reason"),
            "assessment_source": state.get("assessment_source"),
            "review_action": state.get("review_action"),
            "payment_id": pay_id,
            "payment_status": pay_status
        }
    }, db_path=db_path)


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
            f"Your refund request for order {state['order_id']} could not be approved. No refund was issued.\n"
            "If you have more information about the issue, please contact support with your order number and a description of what happened."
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
