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
seed data, see `seeded_template_db` in `tests/conftest.py`. The seed is built with the factories in `tests/factories/`:
reference data (the `IQ042` proceeding and two public bodies) and one application, `SEED_LAA_REFERENCE`
(`INQ-123-456`), whose provider is `TEST_USER_FIRM_CODE`, `TEST_USER_OFFICE_ID` and `TEST_USER_EMAIL`. The auth mock in
the `client` fixture represents the same user, so these constants are defined once in `tests/constants.py`.
A test that only needs some application owned by the test user can request the `seeded_application` fixture, which finds
the seed by `SEED_LAA_REFERENCE`, instead of querying for the first application. Create your own with `create_application`
when the test asserts on the application's values (names, decision state, dates), counts or lists applications, or
changes the application's state before acting, so it does not depend on what the seed contains.
View the SQLModel documentation [here](https://sqlmodel.tiangolo.com/).

## Test factories
Never construct a table model (`Application(...)`, `Claim(...)`, ...) or call `session.add(Model(...))` in a test. Create
test data with the factories in `tests/factories/`. When a model changes, only its factory needs updating. The only
exceptions are the factories themselves, `tests/conftest.py` and tests of a model's own behaviour (for example
`tests/unit/test_timestamp.py`).

Each entity that tests use has two functions with the same override style:

- `build_<entity>(**overrides)` returns an unsaved instance.
- `create_<entity>(session, **overrides)` saves the instance, commits and returns it refreshed. Pass `commit=False` to
  flush without committing.
- `create_many(session, create_<entity>, items)` creates one record for each overrides dict in `items` and commits once,
  so a test never needs its own loop and `session.commit()`:
  `create_many(session, create_claim, ({"application_id": id} for id in ids))`. It returns the created records.

`ApplicationProceeding` is built with `build_application_proceeding` and saved through `create_application`. There is no
`User` factory because no test uses one yet.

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
`client_overrides`, `deceased_overrides` and `proceeding_overrides`, or pass an existing `client`, `deceased` or
`provider` to share it between applications. `public_body_ids` links seeded public bodies. Parent keys such as
`application_id` and `claim_id` are passed as overrides.

`create_application` saves a minimal application: it links the seeded proceeding by id, has no certificate dates and no
public bodies unless you ask for them, and gets a unique `laa_reference`. Its provider is the authenticated test user
(`TEST_USER_FIRM_CODE`, `TEST_USER_OFFICE_ID`, `TEST_USER_EMAIL`), so provider endpoints accept it. Pass
`provider_overrides` only for a value that should differ, such as another office in a negative test. For a test that needs
a particular cost limit, pass `substantive_cost_limitation=N`: the application gets its own `Proceeding` row, so the
shared seeded row is never edited.

## Unit tests that don't use the database
`build_application()` returns a complete in-memory graph (client with addresses, deceased, provider, proceeding with
certificate dates, public bodies) with fixed, recognisable values such as `INQ-YYY-YYY`. Replace any part by passing it,
for example `build_application(client=build_client(client_first_name="Alex"))`.

Other in-memory builders cover presets (`build_poa_claim`, `build_correspondence_address`, `build_office_address`),
domain objects (`build_domain_claim`, `build_final_bill_domain_claim`, `build_domain_coroners_letter`,
`build_domain_claim_evidence`) and read models (`build_certificate`, `build_application_backlog_record`).

In-memory `build_client()` and `build_deceased()` have ids because read models need them. `create_client()` and
`create_deceased()` leave the ids to the database, so never add a `build_*` result for these to a session. Use `create_*`.

When you add a model, add its `build_` and `create_` functions to `tests/factories/` and export them from
`tests/factories/__init__.py`.

## Claim assessment regression checks

Pay-in-full and rejection accept only `SUBMITTED` claims; repeated decisions return
HTTP 409. The existing E2E files cover both repeat-decision cases, and the claim
repository unit tests check the assessment locking query. SQLite does not exercise
row locking: concurrency verification requires independent PostgreSQL sessions,
with one assessment held before commit and a competing assessment returning a
conflict after that commit. Use a disposable database, not existing application data.