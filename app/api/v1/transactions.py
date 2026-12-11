from datetime import datetime
import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_verified_user
from app.db.session import get_db
from app.models.enums import LedgerTxType
from app.models.user import User
from app.schemas.reporting import PaginatedTransactionsResponse, TransactionReceiptResponse
from app.services.statement_service import StatementService

router = APIRouter(prefix="/api/v1", tags=["transactions-statements"])


@router.get("/transactions", response_model=PaginatedTransactionsResponse)
def list_transactions(
    tx_type: LedgerTxType | None = None,
    search: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> PaginatedTransactionsResponse:
    return StatementService(db).list_transactions(
        user,
        tx_type=tx_type,
        search=search,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/transactions/{tx_id}/receipt", response_model=TransactionReceiptResponse)
def get_transaction_receipt(
    tx_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> TransactionReceiptResponse:
    return StatementService(db).get_receipt(user, tx_id)


@router.get("/statements/export.csv")
def export_statement_csv(
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> Response:
    csv_data = StatementService(db).export_statement_csv(user, date_from=date_from, date_to=date_to)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="paysplit-statement.csv"'},
    )
