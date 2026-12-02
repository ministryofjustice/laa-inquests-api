import importlib
import os
from unittest.mock import patch

import pytest

from app import db
from app.config import Config
from app.db import db_connect_args


@pytest.mark.skipif(
    "DB_SSLMODE" in os.environ, reason="DB_SSLMODE is set in this environment"
)
def test_db_connect_args_defaults_to_require():
    assert db_connect_args() == {"sslmode": "require"}


def test_db_connect_args_uses_configured_sslmode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(Config, "DB_SSLMODE", "prefer")

    assert db_connect_args() == {"sslmode": "prefer"}


def test_engine_is_created_with_connect_args():
    with patch("sqlmodel.create_engine") as mock_create_engine:
        importlib.reload(db)

    try:
        assert (
            mock_create_engine.call_args.kwargs["connect_args"] == db.db_connect_args()
        )
    finally:
        importlib.reload(db)
