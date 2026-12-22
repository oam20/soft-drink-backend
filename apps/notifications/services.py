from django.db import transaction

from apps.notifications.models import EmailLog
from apps.notifications.tasks import dispatch_email_log_task


def queue_email(
    *,
    to_email: str,
    template: str,
    subject: str,
    payload: dict | None = None,
) -> EmailLog:
    row = EmailLog.objects.create(
        to_email=to_email.strip().lower(),
        template=template,
        subject=subject,
        payload=payload,
        status=EmailLog.STATUS_QUEUED,
    )
    transaction.on_commit(lambda: dispatch_email_log_task.delay(row.id))
    return row


def queue_contact_emails(*, recipient_email: str, sender_email: str, topic: str) -> None:
    queue_email(
        to_email=recipient_email,
        template="contact_team_notification",
        subject=f"New {topic.replace('_', ' ')} enquiry",
        payload={"sender_email": sender_email, "topic": topic},
    )
    queue_email(
        to_email=sender_email,
        template="contact_acknowledgement",
        subject="We received your enquiry",
        payload={"topic": topic},
    )
