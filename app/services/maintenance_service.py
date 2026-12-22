"""Small, provider-neutral maintenance jobs for local and hosted deployments."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import utc_now
from app.models import StockReservation


def expire_stock_reservations(db: Session) -> int:
    """Mark timed-out active reservations as expired and return the count."""
    reservations = list(
        db.scalars(
            select(StockReservation).where(
                StockReservation.status == "active",
                StockReservation.expires_at <= utc_now(),
            )
        )
    )
    for reservation in reservations:
        reservation.status = "expired"
    db.commit()
    return len(reservations)
