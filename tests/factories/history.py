"""Factories for application history events."""

from sqlmodel import Session

from app.models.history.enums import ActorType, HistoryEventReference
from app.models.history.index import HistoryEvent
from tests.factories._common import persist


def build_history_event(**overrides) -> HistoryEvent:
    """Build a history event; the caller supplies ``application_id`` to persist it."""
    defaults = {
        "event_reference": HistoryEventReference.CASE_NOTE_ADDED,
        "actor": "provider@example.com",
        "actor_type": ActorType.PROVIDER,
        "event_data": None,
    }
    return HistoryEvent(**(defaults | overrides))


def create_history_event(
    session: Session, *, commit: bool = True, **overrides
) -> HistoryEvent:
    return persist(session, build_history_event(**overrides), commit=commit)
