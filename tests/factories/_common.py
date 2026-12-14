"""Helpers shared by the test factories."""

import uuid
from collections.abc import Callable, Iterable
from typing import Any

from sqlmodel import Session, SQLModel


def persist[ModelT: SQLModel](
    session: Session, instance: ModelT, *, commit: bool = True
) -> ModelT:
    """Add the instance to the session, then commit (or only flush) and refresh it."""
    session.add(instance)
    if commit:
        session.commit()
    else:
        session.flush()
    session.refresh(instance)
    return instance


def create_many[ModelT: SQLModel](
    session: Session,
    create: Callable[..., ModelT],
    items: Iterable[dict[str, Any]],
    *,
    commit: bool = True,
) -> list[ModelT]:
    """Create one record per overrides dict with ``create``, committing once at the end.

    ``create`` is any ``create_*`` factory, for example
    ``create_many(session, create_claim, [{"application_id": 1}, {"application_id": 2}])``.
    """
    created = [create(session, commit=False, **item) for item in items]
    if commit:
        session.commit()
    return created


def new_laa_reference() -> str:
    return f"INQ-{uuid.uuid4().hex[:3].upper()}-{uuid.uuid4().hex[:3].upper()}"


def new_claim_reference() -> str:
    return f"INQC-{uuid.uuid4().hex[:4].upper()}-{uuid.uuid4().hex[:4].upper()}"


def new_invoice_number() -> str:
    return f"INV-{uuid.uuid4().hex[:12].upper()}"
