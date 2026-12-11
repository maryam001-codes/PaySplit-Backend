from datetime import datetime, timezone
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.destination import Wallet
from app.models.enums import (
    LedgerAccountType,
    LedgerDirection,
    LedgerTxType,
    SplitItemStatus,
)
from app.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.models.split import SplitExecutionItem, SplitRule
from app.models.user import User
from app.schemas.wallet import (
    WalletCreateRequest,
    WalletDetailResponse,
    WalletMoveToSalaryRequest,
    WalletMoveToSalaryResponse,
    WalletResponse,
    WalletUpdateRequest,
)
from app.services.audit_service import AuditService
from app.services.ledger_service import LedgerService, PostingLine


def _progress_percent(balance_kobo: int, target_kobo: int | None) -> float | None:
    if not target_kobo or target_kobo <= 0:
        return None
    return round(min(100.0, (balance_kobo / target_kobo) * 100.0), 2)


class WalletService:
    """Manages user savings wallets and internal wallet-to-salary ledger transfers."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._ledger = LedgerService(db)
        self._audit = AuditService(db)

    def _get_owned_wallet(self, user: User, wallet_id: uuid.UUID) -> Wallet:
        wallet = self._db.scalar(
            select(Wallet).where(
                Wallet.id == wallet_id,
                Wallet.user_id == user.id,
                Wallet.deleted_at.is_(None),
            )
        )
        if wallet is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found.")
        return wallet

    def _get_wallet_ledger_account(self, wallet: Wallet) -> LedgerAccount:
        acct = self._db.scalar(select(LedgerAccount).where(LedgerAccount.wallet_id == wallet.id))
        if acct is None:
            acct = LedgerAccount(
                user_id=wallet.user_id,
                account_type=LedgerAccountType.USER_WALLET,
                wallet_id=wallet.id,
                currency="NGN",
            )
            self._db.add(acct)
            self._db.flush()
        return acct

    def _linked_rule_id(self, wallet_id: uuid.UUID) -> uuid.UUID | None:
        return self._db.scalar(
            select(SplitRule.id).where(
                SplitRule.wallet_id == wallet_id,
                SplitRule.deleted_at.is_(None),
            )
        )

    def create_wallet(
        self, user: User, payload: WalletCreateRequest, ip_address: str | None = None
    ) -> WalletResponse:
        wallet = Wallet(
            user_id=user.id,
            name=payload.name.strip(),
            category=payload.category,
            target_amount_kobo=payload.target_amount_kobo,
            description=payload.description.strip() if payload.description else None,
        )
        self._db.add(wallet)
        self._db.flush()
        self._get_wallet_ledger_account(wallet)
        self._audit.log(
            action="wallet.created",
            resource_type="wallet",
            actor_user_id=user.id,
            resource_id=wallet.id,
            ip_address=ip_address,
            details={"category": wallet.category.value},
        )
        self._db.commit()
        self._db.refresh(wallet)
        return WalletResponse(
            id=wallet.id,
            name=wallet.name,
            category=wallet.category,
            target_amount_kobo=wallet.target_amount_kobo,
            target_progress_percent=_progress_percent(0, wallet.target_amount_kobo),
            description=wallet.description,
            balance_kobo=0,
            linked_rule_id=None,
            created_at=wallet.created_at,
        )

    def list_wallets(self, user: User) -> list[WalletResponse]:
        wallets = self._db.scalars(
            select(Wallet)
            .where(Wallet.user_id == user.id, Wallet.deleted_at.is_(None))
            .order_by(Wallet.created_at.asc())
        ).all()
        results: list[WalletResponse] = []
        for w in wallets:
            acct = self._get_wallet_ledger_account(w)
            balance = self._ledger.get_balance_kobo(acct.id)
            results.append(
                WalletResponse(
                    id=w.id,
                    name=w.name,
                    category=w.category,
                    target_amount_kobo=w.target_amount_kobo,
                    target_progress_percent=_progress_percent(balance, w.target_amount_kobo),
                    description=w.description,
                    balance_kobo=balance,
                    linked_rule_id=self._linked_rule_id(w.id),
                    created_at=w.created_at,
                )
            )
        return results

    def get_wallet_detail(self, user: User, wallet_id: uuid.UUID) -> WalletDetailResponse:
        wallet = self._get_owned_wallet(user, wallet_id)
        acct = self._get_wallet_ledger_account(wallet)
        balance = self._ledger.get_balance_kobo(acct.id)
        allocated = int(
            self._db.scalar(
                select(func.coalesce(func.sum(LedgerEntry.amount_kobo), 0)).where(
                    LedgerEntry.ledger_account_id == acct.id,
                    LedgerEntry.direction == LedgerDirection.CREDIT,
                )
            )
            or 0
        )
        moved_back = int(
            self._db.scalar(
                select(func.coalesce(func.sum(LedgerEntry.amount_kobo), 0))
                .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.ledger_transaction_id)
                .where(
                    LedgerEntry.ledger_account_id == acct.id,
                    LedgerEntry.direction == LedgerDirection.DEBIT,
                    LedgerTransaction.tx_type == LedgerTxType.WALLET_TO_SALARY,
                )
            )
            or 0
        )
        return WalletDetailResponse(
            id=wallet.id,
            name=wallet.name,
            category=wallet.category,
            target_amount_kobo=wallet.target_amount_kobo,
            target_progress_percent=_progress_percent(balance, wallet.target_amount_kobo),
            description=wallet.description,
            balance_kobo=balance,
            linked_rule_id=self._linked_rule_id(wallet.id),
            created_at=wallet.created_at,
            total_allocated_kobo=allocated,
            total_moved_back_kobo=moved_back,
        )

    def update_wallet(
        self, user: User, wallet_id: uuid.UUID, payload: WalletUpdateRequest, ip_address: str | None = None
    ) -> WalletResponse:
        wallet = self._get_owned_wallet(user, wallet_id)
        if payload.name is not None:
            wallet.name = payload.name.strip()
        if payload.category is not None:
            wallet.category = payload.category
        if payload.clear_target:
            wallet.target_amount_kobo = None
        elif payload.target_amount_kobo is not None:
            wallet.target_amount_kobo = payload.target_amount_kobo
        if payload.description is not None:
            wallet.description = payload.description.strip()

        self._audit.log(
            action="wallet.updated",
            resource_type="wallet",
            actor_user_id=user.id,
            resource_id=wallet.id,
            ip_address=ip_address,
        )
        self._db.commit()
        self._db.refresh(wallet)
        acct = self._get_wallet_ledger_account(wallet)
        balance = self._ledger.get_balance_kobo(acct.id)
        return WalletResponse(
            id=wallet.id,
            name=wallet.name,
            category=wallet.category,
            target_amount_kobo=wallet.target_amount_kobo,
            target_progress_percent=_progress_percent(balance, wallet.target_amount_kobo),
            description=wallet.description,
            balance_kobo=balance,
            linked_rule_id=self._linked_rule_id(wallet.id),
            created_at=wallet.created_at,
        )

    def delete_wallet(self, user: User, wallet_id: uuid.UUID, ip_address: str | None = None) -> None:
        wallet = self._get_owned_wallet(user, wallet_id)
        acct = self._get_wallet_ledger_account(wallet)
        if self._ledger.get_balance_kobo(acct.id) > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete a wallet with a non-zero balance.",
            )
        pending_items = self._db.scalar(
            select(func.count(SplitExecutionItem.id)).where(
                SplitExecutionItem.wallet_id == wallet.id,
                SplitExecutionItem.status == SplitItemStatus.PENDING,
            )
        )
        if pending_items:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete a wallet with pending split transactions.",
            )

        wallet.deleted_at = datetime.now(timezone.utc)
        self._audit.log(
            action="wallet.deleted",
            resource_type="wallet",
            actor_user_id=user.id,
            resource_id=wallet.id,
            ip_address=ip_address,
        )
        self._db.commit()

    def move_to_salary_account(
        self,
        user: User,
        wallet_id: uuid.UUID,
        payload: WalletMoveToSalaryRequest,
        ip_address: str | None = None,
    ) -> WalletMoveToSalaryResponse:
        wallet = self._get_owned_wallet(user, wallet_id)
        wallet_acct = self._get_wallet_ledger_account(wallet)
        collection_acct = self._ledger.get_or_create_collection_account(user.id)

        self._ledger.lock_account(wallet_acct.id)
        balance = self._ledger.get_balance_kobo(wallet_acct.id)
        if payload.amount_kobo > balance:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Requested amount exceeds available wallet balance.",
            )

        idem = f"wallet-to-salary:{user.id}:{wallet.id}:{payload.idempotency_key}"
        tx = self._ledger.post_transaction(
            reference=f"W2S-{uuid.uuid4().hex[:12].upper()}",
            tx_type=LedgerTxType.WALLET_TO_SALARY,
            idempotency_key=idem,
            description=f"Move from wallet '{wallet.name}' to salary collection account",
            lines=[
                PostingLine(wallet_acct.id, LedgerDirection.DEBIT, payload.amount_kobo),
                PostingLine(collection_acct.id, LedgerDirection.CREDIT, payload.amount_kobo),
            ],
        )
        self._audit.log(
            action="wallet.moved_to_salary",
            resource_type="wallet",
            actor_user_id=user.id,
            resource_id=wallet.id,
            ip_address=ip_address,
            details={"amount_kobo": payload.amount_kobo, "ledger_tx_id": str(tx.id)},
        )
        self._db.commit()
        return WalletMoveToSalaryResponse(
            ledger_transaction_id=tx.id,
            reference=tx.reference,
            amount_kobo=payload.amount_kobo,
            wallet_balance_kobo=self._ledger.get_balance_kobo(wallet_acct.id),
            collection_balance_kobo=self._ledger.get_balance_kobo(collection_acct.id),
        )
