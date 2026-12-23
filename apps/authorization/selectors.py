from apps.authorization.models import AuditLog


def list_audit_logs(*, limit: int = 30) -> list[dict]:
    rows = AuditLog.objects.all()[:limit]
    return [
        {
            "id": row.id,
            "actor_id": str(row.actor_id) if row.actor_id else None,
            "action": row.action,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "before": row.before,
            "after": row.after,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
