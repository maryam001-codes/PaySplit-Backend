from datetime import datetime
import uuid

from pydantic import BaseModel

from app.models.enums import OutboundTransferStatus


class TransferResponse(BaseModel):
    id: uuid.UUID
    beneficiary_id: uuid.UUID
    split_execution_item_id: uuid.UUID | None
    provider: str
    provider_reference: str | None
    idempotency_key: str
    amount_kobo: int
    currency: str
    status: OutboundTransferStatus
    retry_count: int
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime
