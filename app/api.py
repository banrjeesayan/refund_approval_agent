import uuid
from typing import List, Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Depends, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from langgraph.types import Command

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
    OrderItem,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize SQLite database and seed mock orders
    init_db()
    yield


app = FastAPI(
    title="Refund Approval Agent API",
    description="LangGraph-powered refund workflow with human-in-the-loop review and audit logging.",
    version="1.0.0",
    lifespan=lifespan
)

# Mount static files and templates
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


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
def review_page(request: Request):
    """HTML Review Page listing pending refunds with Approve, Edit, Reject buttons."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "threshold": settings.APPROVAL_THRESHOLD,
            "app_env": settings.APP_ENV
        }
    )


@app.post("/refunds", response_model=RefundItem, status_code=status.HTTP_201_CREATED, tags=["Refunds"])
def start_refund(request: RefundCreateRequest):
    """
    Starts a new refund graph workflow.
    - If amount <= threshold: auto-approved, executed, and completed immediately.
    - If amount > threshold: pauses at gate, waiting for human reviewer.
    """
    # Verify order exists
    order = get_order(request.order_id)
    if not order:
        raise HTTPException(
            status_code=404,
            detail=f"Order '{request.order_id}' not found in mock orders database."
        )

    refund_id = f"REF-{uuid.uuid4().hex[:8].upper()}"

    # Initial state for DB record
    create_refund_request({
        "refund_id": refund_id,
        "order_id": request.order_id,
        "requested_amount": request.amount,
        "reason": request.reason,
        "status": "processing"
    })

    graph = get_graph()
    config = {"configurable": {"thread_id": refund_id}}

    initial_state = {
        "refund_id": refund_id,
        "order_id": request.order_id,
        "requested_amount": request.amount,
        "reason": request.reason,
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

    # Inspect state to check if paused at gate interrupt
    post_state = graph.get_state(config)
    record = get_refund_request(refund_id)

    if not record:
        raise HTTPException(status_code=500, detail="Failed to retrieve refund record.")

    return record


@app.get("/refunds/pending", response_model=List[RefundItem], tags=["Refunds"])
def get_pending_refunds():
    """Lists all refund runs currently paused at the gate waiting for human review."""
    return list_pending_refunds()


@app.post("/refunds/{refund_id}/decision", response_model=RefundItem, tags=["Refunds"])
def submit_decision(refund_id: str, decision: RefundDecisionRequest):
    """
    Submits a human reviewer decision on a pending refund.
    - action: 'approve' (as drafted), 'edit' (custom amount/reason), or 'reject'.
    Resumes the paused graph from the checkpoint to execute and notify.
    """
    record = get_refund_request(refund_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Refund '{refund_id}' not found.")

    if record["status"] != "pending_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Refund '{refund_id}' is not pending approval (current status: {record['status']})."
        )

    if decision.action == "edit" and (decision.amount is None or decision.amount <= 0):
        raise HTTPException(
            status_code=422,
            detail="A valid positive 'amount' is required when editing a refund."
        )

    graph = get_graph()
    config = {"configurable": {"thread_id": refund_id}}
    state = graph.get_state(config)

    if not state.next:
        raise HTTPException(
            status_code=400,
            detail=f"Graph for refund '{refund_id}' is not in an interruptible/paused state."
        )

    resume_payload = {
        "action": decision.action,
        "amount": decision.amount,
        "reason": decision.reason or record.get("drafted_reason"),
        "reviewer": decision.reviewer or "finance_reviewer"
    }

    # Resume graph execution from gate interrupt
    graph.invoke(Command(resume=resume_payload), config)

    updated_record = get_refund_request(refund_id)
    return updated_record


@app.get("/refunds", response_model=List[RefundItem], tags=["Refunds"])
def list_all_refund_requests():
    """Returns all refund requests across all statuses."""
    return list_all_refunds()


@app.get("/refunds/{refund_id}", response_model=RefundItem, tags=["Refunds"])
def get_single_refund(refund_id: str):
    """Retrieves full details of a specific refund request."""
    record = get_refund_request(refund_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Refund '{refund_id}' not found.")
    return record


@app.get("/audit-logs", response_model=List[AuditLogItem], tags=["Finance & Audit"])
def list_audit_trail():
    """Retrieves finance audit logs showing who decided what and when."""
    return get_audit_logs()


@app.get("/orders", response_model=List[OrderItem], tags=["Orders"])
def list_mock_orders():
    """Lists all orders in the mock orders table."""
    return list_orders()
