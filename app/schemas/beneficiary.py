from datetime import datetime
import uuid

from pydantic import BaseModel, Field, field_validator

from app.models.enums import BeneficiaryCategory


class BeneficiaryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: BeneficiaryCategory
    bank_code: str = Field(min_length=2, max_length=20)
    bank_name: str = Field(min_length=2, max_length=100)
    account_number: str = Field(min_length=10, max_length=10)
    narration: str | None = Field(default=None, max_length=140)

    @field_validator("account_number")
    @classmethod
    def validate_account_number(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned.isdigit() or len(cleaned) != 10:
            raise ValueError("Account number must be 10 digits.")
        return cleaned


class BeneficiaryUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    category: BeneficiaryCategory | None = None
    bank_code: str | None = Field(default=None, min_length=2, max_length=20)
    bank_name: str | None = Field(default=None, min_length=2, max_length=100)
    account_number: str | None = Field(default=None, min_length=10, max_length=10)
    narration: str | None = Field(default=None, max_length=140)

    @field_validator("account_number")
    @classmethod
    def validate_account_number(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned.isdigit() or len(cleaned) != 10:
            raise ValueError("Account number must be 10 digits.")
        return cleaned


class BeneficiaryResponse(BaseModel):
    id: uuid.UUID
    name: str
    category: BeneficiaryCategory
    bank_code: str
    bank_name: str
    account_number_masked: str
    account_name: str
    narration: str | None
    linked_rule_id: uuid.UUID | None
    created_at: datetime
