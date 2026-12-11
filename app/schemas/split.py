from datetime import datetime
import uuid

from pydantic import BaseModel, Field

from app.models.enums import DestinationType, SplitExecutionStatus, SplitItemStatus, SplitTriggerType


class SplitExecutionItemResponse(BaseModel):
    id: uuid.UUID
    split_rule_id: uuid.UUID
    destination_type: DestinationType
    wallet_id: uuid.UUID | None
    beneficiary_id: uuid.UUID | None
    priority_snapshot: int
    allocation_method_snapshot: str
    requested_amount_kobo: int
    available_amount_kobo: int
    allocated_amount_kobo: int
    status: SplitItemStatus
    skip_or_fail_reason: str | None


class SplitExecutionResponse(BaseModel):
    id: uuid.UUID
    incoming_credit_id: uuid.UUID | None
    trigger_type: SplitTriggerType
    source_amount_kobo: int
    total_allocated_kobo: int
    remainder_kobo: int
    status: SplitExecutionStatus
    created_at: datetime
    completed_at: datetime | None
    items: list[SplitExecutionItemResponse]


class SimulatePayInRequest(BaseModel):
    amount_kobo: int = Field(gt=0)
    reference: str | None = Field(default=None, min_length=4, max_length=64)


class SimulatePayInResponse(BaseModel):
    provider: str
    provider_tx_ref: str
    account_number: str
    amount_kobo: int
    status: str
