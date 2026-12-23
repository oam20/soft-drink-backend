from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authorization.policies import require_permission
from apps.authorization.services import record_audit
from apps.notifications.models import EmailLog
from apps.notifications.tasks import dispatch_email_log_task
from shared.authentication import CsrfProtectedMixin
from shared.exceptions import DomainError
from shared.security import get_client_ip


def _serialize_email_log(row: EmailLog) -> dict:
    return {
        "id": row.id,
        "to_email": row.to_email,
        "template": row.template,
        "subject": row.subject,
        "status": row.status,
        "provider_id": row.provider_id,
        "error": row.error,
        "created_at": row.created_at.isoformat(),
    }


class AdminEmailLogsView(APIView):
    def get(self, request):
        require_permission(request.user, "logs:read")
        status_filter = request.query_params.get("status") or None
        qs = EmailLog.objects.all().order_by("-created_at")
        if status_filter:
            qs = qs.filter(status=status_filter)
        return Response([_serialize_email_log(row) for row in qs[:50]])


class AdminEmailRetryView(CsrfProtectedMixin, APIView):
    def post(self, request, log_id: int):
        actor = require_permission(request.user, "logs:read")
        row = EmailLog.objects.filter(id=log_id).first()
        if not row:
            raise DomainError(status_code=404, code="NOT_FOUND", message="Email log not found.")
        row.status = EmailLog.STATUS_QUEUED
        row.error = None
        row.save(update_fields=["status", "error"])
        dispatch_email_log_task.delay(row.id)
        row.refresh_from_db()
        record_audit(
            actor=actor,
            action="notifications.email.retry",
            entity_type="email_log",
            entity_id=str(row.id),
            before=None,
            after={"to_email": row.to_email, "status": row.status},
            ip=get_client_ip(request),
        )
        return Response(_serialize_email_log(row))
