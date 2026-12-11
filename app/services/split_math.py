from dataclasses import dataclass
from datetime import datetime
import uuid

from app.models.enums import AllocationMethod, DestinationType


@dataclass(frozen=True)
class RuleInput:
    """Pure, ORM-independent representation of an active split rule."""

    rule_id: uuid.UUID
    name: str
    destination_type: DestinationType
    wallet_id: uuid.UUID | None
    beneficiary_id: uuid.UUID | None
    allocation_method: AllocationMethod
    amount_kobo: int | None
    percentage_bps: int | None
    priority: int
    created_at: datetime


@dataclass(frozen=True)
class PlannedAllocation:
    """Planned allocation outcome for a single rule."""

    rule: RuleInput
    requested_amount_kobo: int
    available_amount_kobo: int
    allocated_amount_kobo: int
    skipped_insufficient_funds: bool


@dataclass(frozen=True)
class SplitPlan:
    """Deterministic allocation plan for a given source amount and available funds."""

    source_amount_kobo: int
    starting_available_kobo: int
    total_allocated_kobo: int
    remainder_kobo: int
    items: list[PlannedAllocation]


def compute_requested_kobo(
    *,
    method: AllocationMethod,
    amount_kobo: int | None,
    percentage_bps: int | None,
    source_amount_kobo: int,
) -> int:
    """Compute requested integer kobo using floor rounding for percentage rules."""
    if method == AllocationMethod.FIXED:
        if amount_kobo is None or amount_kobo <= 0:
            raise ValueError("Fixed rule requires positive amount_kobo.")
        return amount_kobo
    if percentage_bps is None or percentage_bps <= 0 or percentage_bps > 10000:
        raise ValueError("Percentage rule requires percentage_bps in (0, 10000].")
    return (source_amount_kobo * percentage_bps) // 10000


def simulate_split_plan(
    *,
    rules: list[RuleInput],
    source_amount_kobo: int,
    available_kobo: int | None = None,
) -> SplitPlan:
    """Evaluate rules in ascending priority (tie-breaker: created_at ASC, rule_id ASC)."""
    remaining = source_amount_kobo if available_kobo is None else available_kobo
    ordered = sorted(rules, key=lambda r: (r.priority, r.created_at, str(r.rule_id)))
    items: list[PlannedAllocation] = []
    total_allocated = 0

    for rule in ordered:
        requested = compute_requested_kobo(
            method=rule.allocation_method,
            amount_kobo=rule.amount_kobo,
            percentage_bps=rule.percentage_bps,
            source_amount_kobo=source_amount_kobo,
        )
        if requested <= 0 or requested > remaining:
            items.append(
                PlannedAllocation(
                    rule=rule,
                    requested_amount_kobo=requested,
                    available_amount_kobo=remaining,
                    allocated_amount_kobo=0,
                    skipped_insufficient_funds=True,
                )
            )
            continue

        items.append(
            PlannedAllocation(
                rule=rule,
                requested_amount_kobo=requested,
                available_amount_kobo=remaining,
                allocated_amount_kobo=requested,
                skipped_insufficient_funds=False,
            )
        )
        remaining -= requested
        total_allocated += requested

    return SplitPlan(
        source_amount_kobo=source_amount_kobo,
        starting_available_kobo=source_amount_kobo if available_kobo is None else available_kobo,
        total_allocated_kobo=total_allocated,
        remainder_kobo=remaining,
        items=items,
    )
