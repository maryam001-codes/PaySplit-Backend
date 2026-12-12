from datetime import datetime
import re
import uuid

from pydantic import BaseModel, Field, field_validator

from app.models.enums import KycIdType, KycStatus, VirtualAccountStatus


class ProfileUpdateRequest(BaseModel):
    country: str = Field(min_length=2, max_length=2)
    phone_number: str = Field(min_length=7, max_length=20)

    @field_validator("country")
    @classmethod
    def uppercase_country(cls, v: str) -> str:
        code = v.strip().upper()
        if not code.isalpha() or len(code) != 2:
            raise ValueError("Country must be a 2-letter ISO code.")
        return code

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        cleaned = v.strip().replace(" ", "").replace("-", "")
        if not re.fullmatch(r"(\+?234|0)[789][01]\d{8}|\+[1-9]\d{6,14}", cleaned):
            raise ValueError("Invalid phone number format.")
        return cleaned


class ProfileResponse(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    email: str
    country: str | None
    phone_number: str | None
    email_verified: bool
    kyc_tier: int
    expected_salary_day: int | None


class KycStartRequest(BaseModel):
    id_type: KycIdType
    id_number: str = Field(min_length=11, max_length=11)

    @field_validator("id_number")
    @classmethod
    def validate_digits(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned.isdigit() or len(cleaned) != 11:
            raise ValueError("BVN/NIN must be exactly 11 digits.")
        return cleaned


class KycStatusResponse(BaseModel):
    status: KycStatus
    provider: str | None = None
    id_type: KycIdType | None = None
    id_number_masked: str | None = None
    liveness_status: str | None = None
    rejection_reason: str | None = None
    kyc_tier: int
    next_step: str | None = None
    updated_at: datetime | None = None


class VirtualAccountResponse(BaseModel):
    account_number: str
    account_name: str
    bank_name: str
    currency: str
    status: VirtualAccountStatus
    provider: str


class ExpectedSalaryDateRequest(BaseModel):
    expected_salary_day: int = Field(ge=1, le=31)


class ExpectedSalaryDateResponse(BaseModel):
    expected_salary_day: int


class ProvisionSalaryAccountRequest(KycStartRequest):
    """BVN or NIN for providers that need it to reserve an NGN account.

    It must match the identity that passed KYC. It is forwarded to the payment
    provider once and never stored or logged by PaySplit.
    """
