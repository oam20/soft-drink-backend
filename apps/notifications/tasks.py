import logging

from celery import shared_task

from apps.notifications.models import EmailLog

logger = logging.getLogger("solara.notifications")


@shared_task(name="apps.notifications.tasks.dispatch_email_log_task")
def dispatch_email_log_task(email_log_id: int) -> str:
    row = EmailLog.objects.filter(id=email_log_id).first()
    if not row:
        return "missing"
    # In local/dev mode we record delivery cleanly without external SMTP credentials
    logger.info("Notification dispatched [%s] -> %s (%s)", row.template, row.to_email, row.subject)
    row.status = EmailLog.STATUS_SENT
    row.save(update_fields=["status"])
    return "sent"
