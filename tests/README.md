# How to run tests
Tests are run using Pytest and can be run using:
```bash
pytest
```

# How to write API tests
Tests which send requests to an endpoint should use the client fixture defined in `tests/conftest.py`.

This client is a `fastapi.TestClient` object which allows you to mock sending requests without an HTTP or socket connection.

### Using the TestClient
To implement this client add it as an argument to your test function as shown:
```python
from fastapi.testclient import TestClient


def test_endpoint(client: TestClient):
    pass
```

This TestClient implements sending requests similarly to the requests module.

```python
from fastapi.testclient import TestClient


def test_endpoint(client: TestClient):
    response = client.get("/endpoint")
    assert response.status_code == 200
```

```python
from fastapi.testclient import TestClient


def test_endpoint(client: TestClient):
    response = client.post("/endpoint", json={"key": "value"})
    assert response.status_code == 201
```
View the full documentation for the TestClient [here](https://fastapi.tiangolo.com/reference/testclient/).

## Mocking the database
When we run unit tests we do not want to be writing to be writing to a permanent database.

We instead mock the database using an in-memory sqlite database, which is destroyed after each test.

This is handled for us when we use the client pytest fixture, discussed above. This TestClient overwrites the database
used by each endpoint.

If you want direct access to this in-memory database for your tests you simply need to include the session fixture
defined in `tests/conftest.py`.

```python
from sqlmodel import Session

from app.models.application.index import Application
from tests.factories import create_application


def test_database(session: Session):
    application = create_application(session)  # Written to the database

    db_application = session.get(Application, application.application_id)
    assert db_application == application
```
This session is a `sqlmodel.Session` object, it inherits from the SQLAlchemy session class. It already contains some
seed data, see `seeded_template_db` in `tests/conftest.py`.
View the SQLModel documentation [here](https://sqlmodel.tiangolo.com/).

## Test factories
Create test data with the factories in `tests/factories/`, not by constructing table models in the test. When a model
changes, only its factory needs updating.

Each entity has two functions with the same override style:

- `build_<entity>(**overrides)` returns an unsaved instance.
- `create_<entity>(session, **overrides)` saves the instance, commits and returns it refreshed. Pass `commit=False` to
  flush without committing.

Overrides use the model's field names and replace the defaults. Defaults are valid and unique, so you can create several
records in one test without collisions.

```python
from tests.factories import create_application, create_claim


def test_claim(session):
    application = create_application(
        session,
        provider_overrides={"firm_code": "0A123B"},
        deceased_overrides={"coroners_reference": "COR-1"},
    )
    claim = create_claim(session, application_id=application.application_id)
```

`create_application` also creates the provider, client and deceased. Customise them with `provider_overrides`,
`client_overrides`, `deceased_overrides` and `proceeding_overrides`. Parent keys such as `application_id` and `claim_id`
are passed as overrides.

When you add a model, add its `build_` and `create_` functions to `tests/factories/` and export them from
`tests/factories/__init__.py`.

`tests/unit/factories.py` still holds the older in-memory `create_base_*` helpers used by some unit tests. They are being
moved into `tests/factories/`.

## Claim assessment regression checks

Pay-in-full and rejection accept only `SUBMITTED` claims; repeated decisions return
HTTP 409. The existing E2E files cover both repeat-decision cases, and the claim
repository unit tests check the assessment locking query. SQLite does not exercise
row locking: concurrency verification requires independent PostgreSQL sessions,
with one assessment held before commit and a competing assessment returning a
conflict after that commit. Use a disposable database, not existing application data.