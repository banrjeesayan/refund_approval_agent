from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel, ConfigDict, Field

ISSUE_LABELS = {
    "damaged": "Arrived damaged",
    "defective": "Does not work",
    "wrong_item": "Wrong item received",
    "missing": "Item missing",
    "changed_mind": "Return requested",
    "other": "Other issue",
}


class RefundCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    order_id: str = Field(
        ...,
        description="ID of the order to refund, e.g. ORD-1001",
        json_schema_extra={"example": "ORD-1001"}
    )
    amount: float = Field(
        ...,
        gt=0,
        multiple_of=0.01,
        allow_inf_nan=False,
        description="Requested refund amount in USD",
        json_schema_extra={"example": 120.00}
    )
    reason: str = Field(
        ...,
        min_length=3,
        description="Customer-provided refund reason",
        json_schema_extra={"example": "Item arrived damaged"}
    )
    item_sku: Optional[str] = Field(None, min_length=1, description="Affected item SKU. Omit for a whole-order request.")
    issue_type: Optional[Literal["damaged", "defective", "wrong_item", "missing", "changed_mind", "other"]] = None


class RefundDecisionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    action: Literal["approve", "edit", "reject"] = Field(
        ...,
        description="Reviewer decision: approve as drafted, edit amount/reason, or reject"
    )
    amount: Optional[float] = Field(
        None, gt=0, multiple_of=0.01, allow_inf_nan=False, description="Updated amount for an edit"
    )
    reason: Optional[str] = Field(None, description="Updated reason or explanation of review decision")


class RefundItem(BaseModel):
    refund_id: str
    requested_by: Optional[str] = None
    order_id: str
    status: str
    requested_amount: float
    reason: str
    item_sku: Optional[str] = None
    issue_type: Optional[str] = None
    drafted_decision: Optional[str] = None
    drafted_amount: Optional[float] = None
    drafted_reason: Optional[str] = None
    assessment_source: Optional[str] = None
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
