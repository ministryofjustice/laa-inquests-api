from sqlmodel import Session, select

from app.models.application.index import Application


def get_application_id(session: Session, laa_reference: str | int) -> int:
    return session.exec(
        select(Application.application_id).where(
            Application.laa_reference == laa_reference
        )
    ).one()
