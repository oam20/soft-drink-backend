from celery import shared_task

from apps.inventory.services import expire_stale_reservations


@shared_task(name="apps.inventory.tasks.expire_stale_reservations_task")
def expire_stale_reservations_task() -> int:
    return expire_stale_reservations()
