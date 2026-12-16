from unittest.mock import ANY, MagicMock

import pytest
from sqlmodel import select

from app.adapters.audit_repository_adapter import AuditRepositoryAdapter
from app.auth.rbac import Role
from app.models.audit.enums import ApplicationPageType
from app.models.audit.index import ViewApplicationPagesAudit
from app.routers.dependencies import auditer_permission_checker
from app.use_cases.exceptions import AuditError
from tests.constants import TEST_USER_EMAIL
from tests.factories import build_view_application_pages_audit

# Viewing an application page is audited before permission is enforced:
#
# | Permission | Audit                          | Outcome                      |
# | ---------- | ------------------------------ | ---------------------------- |
# | Granted    | Succeeds                       | 200, page returned           |
# | Denied     | Succeeds                       | 403, audit persisted         |
# | Granted    | Fails (setup, write or commit) | 500, no application response |
# | Denied     | Fails (setup, write or commit) | 403, no application response |

# (path_suffix, page)
APPLICATION_PAGES = [
    pytest.param("", ApplicationPageType.OVERVIEW, id="overview"),
    pytest.param("/certificate", ApplicationPageType.CERTIFICATE, id="certificate"),
]

# (has_permission, audit_failure, expected_status)
AUDIT_OUTCOMES = [
    pytest.param(True, None, 200, id="permitted-audit_succeeds"),
    pytest.param(False, None, 403, id="denied-audit_succeeds"),
    pytest.param(True, "setup", 500, id="permitted-setup_fails"),
    pytest.param(False, "setup", 403, id="denied-setup_fails"),
    pytest.param(True, "write", 500, id="permitted-write_fails"),
    pytest.param(False, "write", 403, id="denied-write_fails"),
    pytest.param(True, "commit", 500, id="permitted-commit_fails"),
    pytest.param(False, "commit", 403, id="denied-commit_fails"),
]


def _assert_application_returned(response, laa_reference):
    assert response.json()["laaReference"] == laa_reference


def _assert_application_blocked(response, expected_status):
    assert "laaReference" not in response.json()
    if expected_status == 403:
        assert response.json() == {"detail": "Forbidden: Missing required permission"}


def _assert_audit_persisted(session, page, laa_reference):
    audit_entries = session.exec(select(ViewApplicationPagesAudit)).all()
    assert len(audit_entries) == 1
    assert audit_entries[0].user_email_address == TEST_USER_EMAIL
    assert audit_entries[0].laa_reference == laa_reference
    assert audit_entries[0].page == page


@pytest.mark.parametrize("path_suffix,page", APPLICATION_PAGES)
@pytest.mark.parametrize("has_permission,audit_failure,expected_status", AUDIT_OUTCOMES)
def test_view_application_page_outcome_depends_on_permission_and_audit(
    client,
    session,
    seeded_application,
    monkeypatch,
    path_suffix,
    page,
    has_permission,
    audit_failure,
    expected_status,
):
    session.expire_on_commit = False
    audit_repository = MagicMock(wraps=AuditRepositoryAdapter(session=session))
    audit_factory = MagicMock(return_value=audit_repository)
    if audit_failure == "setup":
        audit_factory.side_effect = RuntimeError("Audit setup failed")
    elif audit_failure == "write":
        audit_repository.audit_event.side_effect = AuditError("Audit write failed")
    elif audit_failure == "commit":
        audit_repository.commit.side_effect = AuditError("Audit commit failed")

    monkeypatch.setattr(
        auditer_permission_checker, "AuditRepositoryAdapter", audit_factory
    )
    user_role = (
        Role.APPLICATIONS_CASEWORKER
        if has_permission
        else Role.PROVIDER_APPLICATION_USER
    )

    response = client.get(
        f"/applications/{seeded_application.laa_reference}{path_suffix}",
        headers={"Authorization": f"Bearer {user_role.value}"},
    )

    assert response.status_code == expected_status
    audit_factory.assert_called_once()
    if audit_failure != "setup":
        audit_repository.audit_event.assert_called_once_with(
            build_view_application_pages_audit(
                id=ANY,
                timestamp=ANY,
                user_email_address=TEST_USER_EMAIL,
                laa_reference=seeded_application.laa_reference,
                page=page,
            )
        )

    if expected_status == 200:
        _assert_application_returned(response, seeded_application.laa_reference)
    else:
        _assert_application_blocked(response, expected_status)

    if audit_failure is None:
        _assert_audit_persisted(session, page, seeded_application.laa_reference)
    else:
        assert session.exec(select(ViewApplicationPagesAudit)).all() == []
