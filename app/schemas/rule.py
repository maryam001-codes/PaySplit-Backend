from datetime import datetime
import uuid

from pydantic import BaseModel, Field, model_validator

from app.models.enums import AllocationMethod, DestinationType, SplitRuleStatus


class SplitRuleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    destination_type: DestinationType
    wallet_id: uuid.UUID | None = None
    beneficiary_id: uuid.UUID | None = None
    allocation_method: AllocationMethod
    amount_kobo: int | None = Field(default=None, gt=0)
    percentage_bps: int | None = Field(default=None, gt=0, le=10000)
    priority: int = Field(ge=1, le=10)
    activate: bool = False

    @model_validator(mode="after")
    def validate_xor_fields(self) -> "SplitRuleCreateRequest":
        if self.destination_type == DestinationType.WALLET:
            if self.wallet_id is None or self.beneficiary_id is not None:
                raise ValueError("Wallet rule must set wallet_id and leave beneficiary_id empty.")
        elif self.beneficiary_id is None or self.wallet_id is not None:
            raise ValueError("Beneficiary rule must set beneficiary_id and leave wallet_id empty.")

        if self.allocation_method == AllocationMethod.FIXED:
            if self.amount_kobo is None or self.percentage_bps is not None:
                raise ValueError("Fixed rule must set amount_kobo and leave percentage_bps empty.")
        elif self.percentage_bps is None or self.amount_kobo is not None:
            raise ValueError("Percentage rule must set percentage_bps (1..10000) and leave amount_kobo empty.")
        return self


class SplitRuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    allocation_method: AllocationMethod | None = None
    amount_kobo: int | None = Field(default=None, gt=0)
    percentage_bps: int | None = Field(default=None, gt=0, le=10000)
    priority: int | None = Field(default=None, ge=1, le=10)


class SplitRuleResponse(BaseModel):
    id: uuid.UUID
    name: str
    destination_type: DestinationType
    wallet_id: uuid.UUID | None
    beneficiary_id: uuid.UUID | None
    allocation_method: AllocationMethod
    amount_kobo: int | None
    percentage_bps: int | None
    priority: int
    status: SplitRuleStatus
    created_at: datetime


class SplitPreviewRequest(BaseModel):
    salary_amount_kobo: int = Field(gt=0)


class SplitPreviewItem(BaseModel):
    rule_id: uuid.UUID
    rule_name: str
    destination_type: DestinationType
    priority: int
    requested_amount_kobo: int
    available_amount_kobo: int
    allocated_amount_kobo: int
    status: str


class SplitPreviewResponse(BaseModel):
    salary_amount_kobo: int
    total_allocated_kobo: int
    remainder_kobo: int
    items: list[SplitPreviewItem]
