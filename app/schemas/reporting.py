from datetime import date, datetime
import uuid

from pydantic import BaseModel

from app.models.enums import LedgerTxType, SplitExecutionStatus, SplitTriggerType, VirtualAccountStatus, WalletCategory
from app.schemas.split import SplitExecutionResponse


class DashboardSalaryAccount(BaseModel):
    account_number: str
    account_name: str
    bank_name: str
    status: VirtualAccountStatus


class DashboardWalletItem(BaseModel):
    id: uuid.UUID
    name: str
    category: WalletCategory
    balance_kobo: int
    target_amount_kobo: int | None
    target_progress_percent: float | None


class DashboardSplitSummary(BaseModel):
    id: uuid.UUID
    trigger_type: SplitTriggerType
    source_amount_kobo: int
    total_allocated_kobo: int
    remainder_kobo: int
    status: SplitExecutionStatus
    created_at: datetime


class TransactionItemResponse(BaseModel):
    id: uuid.UUID
    reference: str
    tx_type: LedgerTxType
    amount_kobo: int
    currency: str
    status: str
    description: str | None
    created_at: datetime


class PaginatedTransactionsResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[TransactionItemResponse]


class TransactionReceiptResponse(BaseModel):
    transaction_id: uuid.UUID
    reference: str
    tx_type: LedgerTxType
    amount_kobo: int
    currency: str
    status: str
    description: str | None
    source: str
    destination: str
    provider_reference: str | None
    created_at: datetime


class DashboardResponse(BaseModel):
    kyc_tier: int
    email_verified: bool
    salary_account: DashboardSalaryAccount | None
    collection_balance_kobo: int
    total_wallet_balance_kobo: int
    total_salary_received_kobo: int
    total_allocated_kobo: int
    next_expected_salary_date: date | None
    wallets: list[DashboardWalletItem]
    recent_splits: list[DashboardSplitSummary]
    recent_transactions: list[TransactionItemResponse]
