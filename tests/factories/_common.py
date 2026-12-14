"""Helpers shared by the test factories."""

import uuid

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


def new_laa_reference() -> str:
    return f"INQ-{uuid.uuid4().hex[:3].upper()}-{uuid.uuid4().hex[:3].upper()}"


def new_claim_reference() -> str:
    return f"INQC-{uuid.uuid4().hex[:4].upper()}-{uuid.uuid4().hex[:4].upper()}"


def new_invoice_number() -> str:
    return f"INV-{uuid.uuid4().hex[:12].upper()}"
