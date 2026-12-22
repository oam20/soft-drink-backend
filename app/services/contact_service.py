from sqlalchemy import select
from sqlalchemy.orm import Session
from uuid import UUID
from app.models import ContactMessage, EmailLog, TopicRoute
from app.schemas.phase5 import ContactMessageInput
from app.core.security import utc_now


DEFAULT_TOPIC_ROUTES = {
    "general": "support@example.com",
    "order_support": "support@example.com",
    "partnerships": "partnerships@example.com",
    "press": "press@example.com",
    "careers": "careers@example.com",
}


def create_message(db: Session, payload: ContactMessageInput, source_ip: str | None) -> ContactMessage:
    message = ContactMessage(
        name=payload.name.strip(),
        email=str(payload.email).lower(),
        phone=payload.phone,
        topic=payload.topic,
        message=payload.message.strip(),
        source_ip=source_ip,
    )
    db.add(message)
    recipient = db.get(TopicRoute, payload.topic)
    recipient_email = recipient.recipient_email if recipient and recipient.is_active else DEFAULT_TOPIC_ROUTES[payload.topic]
    db.flush()
    db.add(EmailLog(
        to_email=recipient_email,
        template="contact_team_notification",
        subject=f"New {payload.topic.replace('_', ' ')} enquiry",
        status="queued",
    ))
    db.add(EmailLog(
        to_email=str(payload.email).lower(),
        template="contact_acknowledgement",
        subject="We received your enquiry",
        status="queued",
    ))
    db.commit()
    db.refresh(message)
    return message


def list_messages(db: Session, status: str | None = None, limit: int = 100) -> list[ContactMessage]:
    stmt = select(ContactMessage).order_by(ContactMessage.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(ContactMessage.status == status)
    return list(db.scalars(stmt))


def update_status(db: Session, message_id, status: str) -> ContactMessage:
    message = db.get(ContactMessage, UUID(str(message_id)))
    if not message:
        raise ValueError("contact_not_found")
    message.status = status
    message.updated_at = utc_now()
    db.commit()
    db.refresh(message)
    return message
