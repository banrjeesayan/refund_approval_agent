import uuid
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import List
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from langgraph.types import Command

from app.auth import Account, current_account, finance_only, router as auth_router, support_only, validate_account_settings
from app.config import settings
from app.database import (
    init_db,
    get_order,
    list_orders,
    create_refund_request,
    get_refund_request,
    list_pending_refunds,
    list_all_refunds,
    get_audit_logs,
)
from app.graph import get_compiled_graph
from app.models import (
    RefundCreateRequest,
    RefundDecisionRequest,
    RefundItem,
    AuditLogItem,
    ISSUE_LABELS,
    OrderItem,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_account_settings()
    # Initialize SQLite database and seed mock orders
    init_db()
    app.state.asset_versions = {
        name: sha256(path.read_bytes()).hexdigest()[:12] if path.is_file() else "unbuilt"
        for name, path in {
            "css": Path("app/static/css/style.css"),
            "js": Path("app/static/dist/refund-desk.js"),
        }.items()
    }
    yield


app = FastAPI(
    title="Refund Approval Agent API",
    description="LangGraph-powered refund workflow with human-in-the-loop review and audit logging.",
    version="1.0.0",
    lifespan=lifespan
)
app.include_router(auth_router)

# Mount static files and templates
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
decision_locks = tuple(Lock() for _ in range(64))


def get_graph():
    return get_compiled_graph()


@app.get("/health", tags=["Health"])
def health_check():
    """Health check endpoint to verify service and database connectivity."""
    try:
        orders = list_orders()
        return {
            "status": "ok",
            "threshold": settings.APPROVAL_THRESHOLD,
            "database": "connected",
            "mock_orders_count": len(orders)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database unhealthy: {str(e)}")


@app.get("/", response_class=HTMLResponse, tags=["UI"])
@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def review_page(request: Request):
    """HTML Review Page listing pending refunds with Approve, Edit, Reject buttons."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "threshold": settings.APPROVAL_THRESHOLD,
            "issue_labels": ISSUE_LABELS,
            "asset_versions": request.app.state.asset_versions,
        },
        headers={"Cache-Control": "no-cache"},
    )


@app.post("/refunds", response_model=RefundItem, status_code=status.HTTP_201_CREATED, tags=["Refunds"])
def start_refund(request: RefundCreateRequest, account: Account = Depends(support_only)):
    """
    Starts a new refund graph workflow.
    Drafts above the threshold pause for human review. Other drafts resolve automatically.
    """
    # Verify order exists
    order = get_order(request.order_id)
    if not order:
        raise HTTPException(
            status_code=404,
            detail=f"Order '{request.order_id}' not found in mock orders database."
        )
    if request.item_sku:
        item = next((item for item in order["items"] if item["sku"] == request.item_sku), None)
        if item is None:
            raise HTTPException(status_code=422, detail="Select an item from the chosen order.")
        item_total = round(item["price"] * item["qty"], 2)
        if request.amount > item_total:
            raise HTTPException(status_code=422, detail=f"The selected item total is ${item_total:,.2f}.")

    refund_id = f"REF-{uuid.uuid4().hex[:8].upper()}"

    # Initial state for DB record
    create_refund_request({
        "refund_id": refund_id,
        "requested_by": account.username,
        "order_id": request.order_id,
        "requested_amount": request.amount,
        "reason": request.reason,
        "item_sku": request.item_sku,
        "issue_type": request.issue_type,
        "status": "processing"
    })

    graph = get_graph()
    config = {"configurable": {"thread_id": refund_id}}

    initial_state = {
        "refund_id": refund_id,
        "requested_by": account.username,
        "order_id": request.order_id,
        "requested_amount": request.amount,
        "reason": request.reason,
        "item_sku": request.item_sku,
        "issue_type": request.issue_type,
        "threshold": settings.APPROVAL_THRESHOLD,
        "db_path": settings.DATABASE_PATH,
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

    # Execute graph run
    graph.invoke(initial_state, config)

    record = get_refund_request(refund_id)

    if not record:
        raise HTTPException(status_code=500, detail="Failed to retrieve refund record.")

    return record


@app.get("/refunds/pending", response_model=List[RefundItem], tags=["Refunds"])
def get_pending_refunds(account: Account = Depends(finance_only)):
    """Lists all refund runs currently paused at the gate waiting for human review."""
    return [refund for refund in list_pending_refunds() if refund["requested_by"] != account.username]


@app.post("/refunds/{refund_id}/decision", response_model=RefundItem, tags=["Refunds"])
def submit_decision(refund_id: str, decision: RefundDecisionRequest, account: Account = Depends(finance_only)):
    """
    Submits a human reviewer decision on a pending refund.
    - action: 'approve' (as drafted), 'edit' (custom amount/reason), or 'reject'.
    Resumes the paused graph from the checkpoint to execute and notify.
    """
    # Serialize checkpoint resumes for the same refund within this worker.
    with decision_locks[hash(refund_id) % len(decision_locks)]:
        return resume_refund(refund_id, decision, account)


def resume_refund(refund_id: str, decision: RefundDecisionRequest, account: Account):
    record = get_refund_request(refund_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Refund '{refund_id}' not found.")
    if record["requested_by"] == account.username:
        raise HTTPException(status_code=403, detail="A different reviewer must decide this refund.")

    if record["status"] != "pending_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Refund '{refund_id}' is not pending approval (current status: {record['status']})."
        )

    if decision.action == "edit":
        if decision.amount is None and not decision.reason:
            raise HTTPException(status_code=422, detail="Enter an updated amount or reason.")
        order_total = record["order_details"]["total_amount"]
        limit = min(record["requested_amount"], order_total)
        amount = decision.amount if decision.amount is not None else record["drafted_amount"]
        if not 0 < amount <= limit:
            raise HTTPException(status_code=422, detail=f"Enter a refund amount up to ${limit:,.2f}.")
    elif decision.action == "approve":
        limit = min(record["requested_amount"], record["order_details"]["total_amount"])
        if not 0 < record["drafted_amount"] <= limit:
            raise HTTPException(status_code=422, detail=f"Edit the draft to a refund amount up to ${limit:,.2f}.")

    graph = get_graph()
    config = {"configurable": {"thread_id": refund_id}}
    state = graph.get_state(config)

    if not state.interrupts:
        raise HTTPException(
            status_code=400,
            detail=f"Graph for refund '{refund_id}' is not in an interruptible/paused state."
        )

    resume_payload = {
        "action": decision.action,
        "amount": decision.amount,
        "reason": decision.reason,
        "reviewer": account.username,
    }

    # Resume graph execution from gate interrupt
    graph.invoke(Command(resume=resume_payload), config)

    updated_record = get_refund_request(refund_id)
    return updated_record


@app.get("/refunds", response_model=List[RefundItem], tags=["Refunds"])
def list_all_refund_requests(account: Account = Depends(current_account)):
    """Returns the requester's own refunds, or all refunds for finance."""
    return list_all_refunds(requested_by=account.username if account.role == "support" else None)


@app.get("/refunds/{refund_id}", response_model=RefundItem, tags=["Refunds"])
def get_single_refund(refund_id: str, account: Account = Depends(current_account)):
    """Retrieves full details of a specific refund request."""
    record = get_refund_request(refund_id)
    if not record or (account.role == "support" and record["requested_by"] != account.username):
        raise HTTPException(status_code=404, detail=f"Refund '{refund_id}' not found.")
    return record


@app.get("/audit-logs", response_model=List[AuditLogItem], tags=["Finance & Audit"])
def list_audit_trail(account: Account = Depends(finance_only)):
    """Retrieves finance audit logs showing who decided what and when."""
    return get_audit_logs()


@app.get("/orders", response_model=List[OrderItem], tags=["Orders"])
def list_mock_orders(account: Account = Depends(current_account)):
    """Lists all orders in the mock orders table."""
    return list_orders()
