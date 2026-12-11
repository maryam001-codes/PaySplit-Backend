from enum import Enum


class AuthTokenType(str, Enum):
    EMAIL_VERIFY = "email_verify"
    PASSWORD_RESET = "password_reset"
    REFRESH = "refresh"


class KycIdType(str, Enum):
    BVN = "bvn"
    NIN = "nin"


class KycStatus(str, Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    PENDING_REVIEW = "pending_review"
    ACTION_REQUIRED = "action_required"
    APPROVED = "approved"
    REJECTED = "rejected"


class VirtualAccountStatus(str, Enum):
    PENDING = "pending"
    ACTIVE = "active"
    FAILED = "failed"


class WalletCategory(str, Enum):
    SAVINGS = "savings"
    EMERGENCY = "emergency"
    RENT = "rent"
    BILLS = "bills"
    EDUCATION = "education"
    TRAVEL = "travel"
    INVESTMENT = "investment"
    OTHER = "other"


class BeneficiaryCategory(str, Enum):
    FAMILY = "family"
    PERSONAL = "personal"
    RENT = "rent"
    UTILITIES = "utilities"
    EDUCATION = "education"
    BILLS = "bills"
    OTHER = "other"


class DestinationType(str, Enum):
    WALLET = "wallet"
    BENEFICIARY = "beneficiary"


class AllocationMethod(str, Enum):
    FIXED = "fixed"
    PERCENTAGE = "percentage"


class SplitRuleStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"


class IncomingCreditStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    FAILED = "failed"


class SplitTriggerType(str, Enum):
    AUTOMATIC = "automatic"
    MANUAL = "manual"


class SplitExecutionStatus(str, Enum):
    PENDING = "pending"
    SUCCESSFUL = "successful"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"


class SplitItemStatus(str, Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED_INSUFFICIENT_FUNDS = "skipped_insufficient_funds"
    SKIPPED_LIMIT_EXCEEDED = "skipped_limit_exceeded"


class OutboundTransferStatus(str, Enum):
    PENDING = "pending"
    RETRYING = "retrying"
    SUCCESS = "success"
    FAILED = "failed"


class LedgerAccountType(str, Enum):
    USER_SALARY_COLLECTION = "user_salary_collection"
    USER_WALLET = "user_wallet"
    SYSTEM_PAYIN_CLEARING = "system_payin_clearing"
    SYSTEM_PAYOUT_CLEARING = "system_payout_clearing"
    SYSTEM_EXTERNAL_SETTLED = "system_external_settled"


class LedgerTxType(str, Enum):
    SALARY_PAYIN = "salary_payin"
    WALLET_ALLOCATION = "wallet_allocation"
    WALLET_TO_SALARY = "wallet_to_salary"
    PAYOUT_RESERVE = "payout_reserve"
    PAYOUT_SETTLE = "payout_settle"
    PAYOUT_REVERSAL = "payout_reversal"


class LedgerDirection(str, Enum):
    DEBIT = "debit"
    CREDIT = "credit"
