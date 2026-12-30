from django.utils import timezone

from core.actors import Actor

from .models import Activity, WorkEvent


def record(actor: Actor, operation: str, target: str) -> None:
    Activity.objects.create(
        actor_id=actor.id,
        actor=actor.name,
        operation=operation[:200],
        target=target[:1000],
        created_at=timezone.now(),
    )


def work(actor: Actor, kind: str, reference: str, seconds: int | None = None) -> None:
    WorkEvent.objects.create(
        actor_id=actor.id,
        actor=actor.name,
        kind=kind,
        reference=reference,
        seconds=seconds,
        created_at=timezone.now(),
    )
