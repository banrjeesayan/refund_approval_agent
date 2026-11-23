from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel, Field


class RefundCreateRequest(BaseModel):
    order_id: str = Field(
        ...,
        description="ID of the order to refund, e.g. ORD-1001",
        json_schema_extra={"example": "ORD-1001"}
    )
    amount: float = Field(
        ...,
        gt=0,
        description="Requested refund amount in USD",
        json_schema_extra={"example": 120.00}
    )
    reason: str = Field(
        ...,
        min_length=3,
        description="Customer-provided refund reason",
        json_schema_extra={"example": "Item arrived damaged"}
    )


class RefundDecisionRequest(BaseModel):
    action: Literal["approve", "edit", "reject"] = Field(
        ...,
        description="Reviewer decision: approve as drafted, edit amount/reason, or reject"
    )
    amount: Optional[float] = Field(None, gt=0, description="Updated amount (required if action is edit)")
    reason: Optional[str] = Field(None, description="Updated reason or explanation of review decision")
    reviewer: Optional[str] = Field("finance_reviewer", description="Identifier of the human reviewer")


class RefundItem(BaseModel):
    refund_id: str
    order_id: str
    status: str
    requested_amount: float
    reason: str
    drafted_decision: Optional[str] = None
    drafted_amount: Optional[float] = None
    drafted_reason: Optional[str] = None
    final_decision: Optional[str] = None
    final_amount: Optional[float] = None
    final_reason: Optional[str] = None
    decider: Optional[str] = None
    payment_status: Optional[str] = None
    customer_message: Optional[str] = None
    created_at: str
    updated_at: str
    requires_human_approval: bool = False
    order_details: Optional[Dict[str, Any]] = None


class AuditLogItem(BaseModel):
    audit_id: str
    refund_id: str
    order_id: str
    action: str
    decider: str
    decided_amount: float
    decided_reason: str
    timestamp: str
    details: Optional[Dict[str, Any]] = None


class OrderItem(BaseModel):
    order_id: str
    customer_name: str
    customer_email: str
    total_amount: float
    currency: str
    items: List[Dict[str, Any]]
    status: str
    created_at: str
