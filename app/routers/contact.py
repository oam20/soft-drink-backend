from fastapi import APIRouter, Depends, Request, Query, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import require_admin, verify_csrf
from app.core.problems import ProblemException
from app.core.security import rate_limiter
from app.models import User
from app.schemas.phase5 import ContactMessageInput, ContactMessageOut, ContactStatusUpdate
from app.services import contact_service

router = APIRouter(prefix="/contact", tags=["Contact"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    return forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")


@router.post("", response_model=ContactMessageOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_contact(payload: ContactMessageInput, request: Request, db: Session = Depends(get_db)):
    if payload.website:
        raise ProblemException(status_code=400, code="spam_detected", title="Unable to submit enquiry")
    ip = _client_ip(request)
    rate_limiter.check(f"contact:{ip}", limit=5, window_seconds=3600)
    return contact_service.create_message(db, payload, ip)


@router.get("/admin/messages", response_model=list[ContactMessageOut])
def list_contact_messages(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    return contact_service.list_messages(db, status=status_filter)


@router.patch("/admin/messages/{message_id}", response_model=ContactMessageOut, dependencies=[Depends(verify_csrf)])
def update_contact_status(
    message_id: str,
    payload: ContactStatusUpdate,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    try:
        return contact_service.update_status(db, message_id, payload.status)
    except ValueError as exc:
        raise ProblemException(status_code=404, code="not_found", title="Contact message not found") from exc
