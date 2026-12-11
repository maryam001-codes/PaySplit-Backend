from datetime import datetime
import uuid

from pydantic import BaseModel, Field

from app.models.enums import WalletCategory


class WalletCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: WalletCategory
    target_amount_kobo: int | None = Field(default=None, gt=0)
    description: str | None = Field(default=None, max_length=500)


class WalletUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    category: WalletCategory | None = None
    target_amount_kobo: int | None = Field(default=None, gt=0)
    clear_target: bool = False
    description: str | None = Field(default=None, max_length=500)


class WalletResponse(BaseModel):
    id: uuid.UUID
    name: str
    category: WalletCategory
    target_amount_kobo: int | None
    target_progress_percent: float | None
    description: str | None
    balance_kobo: int
    linked_rule_id: uuid.UUID | None
    created_at: datetime


class WalletDetailResponse(WalletResponse):
    total_allocated_kobo: int
    total_moved_back_kobo: int


class WalletMoveToSalaryRequest(BaseModel):
    amount_kobo: int = Field(gt=0)
    idempotency_key: str = Field(min_length=4, max_length=128)


class WalletMoveToSalaryResponse(BaseModel):
    ledger_transaction_id: uuid.UUID
    reference: str
    amount_kobo: int
    wallet_balance_kobo: int
    collection_balance_kobo: int
