---
name: test-factories
description: Rules for creating test data in laa-inquests-api. Use this when writing or changing tests that need an Application, Claim, Client, HistoryEvent or any other table model, domain object or read model, and when adding a new model that tests will use.
---

# Test factories

Never construct a table model (`Application(...)`, `Claim(...)`, `HistoryEvent(...)`) directly in a test, and never write `session.add(Model(...))` to set up data. Use the factories in `tests/factories/`. When a model changes, only its factory is updated.

```python
from tests.factories import create_application, create_claim
```

## `build_*` and `create_*`

Every entity that tests use has two functions with the same override style. `ApplicationProceeding` is built with `build_application_proceeding` and saved through `create_application`, and `User` has no factory because no test uses it yet:

- `build_<entity>(**overrides)` returns an unsaved instance. Use it for tests that never touch the database, or to build an object the code under test receives or a test compares against.
- `create_<entity>(session, **overrides)` saves the instance, commits and returns it refreshed. Pass `commit=False` to flush only. Use it to set up database rows.
- `create_many(session, create_<entity>, items)` creates one record per overrides dict and commits once. Use it instead of a loop followed by `session.commit()` in a test, for example `create_many(session, create_claim, ({"application_id": id} for id in ids))`.

Overrides use the model's own field names (`status_id`, `claim_type_id`), not aliases. Always pass the values a test asserts on, and rely on the defaults for the rest.

## What each module holds

| Module | Contents |
| --- | --- |
| `tests/factories/application.py` | Address, Provider, Client, Deceased, CoronersLetter, Proceeding, PublicBody, ApplicationProceeding, ApplicationPublicBody, Application, DuplicateApplicationRecord |
| `tests/factories/claim.py` | Claim (and `build_poa_claim`), ClaimDecision, DecisionReason, ClaimDecisionAmount, ClaimEvidence, ClaimPaymentExtract, ClaimCostTemplate, ClaimInquestOutcome |
| `tests/factories/history.py` | HistoryEvent |
| `tests/factories/audit.py` | ReportAudit, ViewApplicationPagesAudit |
| `tests/factories/domain.py` | Domain objects and read models: `build_domain_claim`, `build_final_bill_domain_claim`, `build_domain_coroners_letter`, `build_domain_claim_evidence`, `build_certificate`, `build_application_backlog_record` |

Import everything from `tests.factories`. Do not import from the submodules.

## Database rows: `create_application`

`create_application(session)` saves a minimal application with its own provider, client and deceased.

- Customise the created records with `provider_overrides`, `client_overrides`, `deceased_overrides` and `proceeding_overrides`.
- The provider defaults to the authenticated test user (`TEST_USER_FIRM_CODE`, `TEST_USER_OFFICE_ID`, `TEST_USER_EMAIL` from `tests/constants.py`), so provider endpoints accept the application. Pass `provider_overrides` only for a value that should differ, such as another office or firm in a negative test. Do not restate the test user.
- Share records between applications by passing `client=`, `deceased=` or `provider=`.
- Link seeded public bodies with `public_body_ids=[PublicBodyId.HOME_OFFICE]`.
- Pass `substantive_cost_limitation=N` when a test needs a particular cost limit. The application gets its own `Proceeding` row, so the shared seeded row is never edited.
- Other overrides apply to the Application (`laa_reference`, `status`, `coroners_letter_id`...). A unique `laa_reference` is generated unless you pass one.
- It links the seeded proceeding by id and sets no certificate dates, so it never inserts reference rows. Do not pass a `Proceeding` or `PublicBody` object.

Pass parent keys as overrides: `create_claim(session, application_id=application.application_id)`.

## In-memory objects: `build_application`

`build_application()` returns a complete graph (client with addresses, deceased, provider, proceeding with certificate dates, public bodies) with fixed values such as `INQ-YYY-YYY`. Replace any part by passing it: `build_application(client=build_client(client_first_name="Alex"))`.

In-memory `build_client()` and `build_deceased()` carry ids because read models need them. Never add a `build_*` result of a table model to a session. Use `create_*`, which leaves the ids to the database.

## Rules

- Use the `seeded_application` fixture when a test only needs some application owned by the test user and its details don't matter. The database starts with reference data only, so the fixture creates that application for the test and nothing else exists unless you create it. Create your own with `create_application` when the test asserts on the application's values (names, decision state, dates), counts or lists applications, or changes its state before acting, so it does not depend on what the seed contains. Never look the seed up with `select(Application).first()`.
- Do not hard-code primary keys (`application_id=1`). Use the id of the object you created.
- Do not create a second factory for the same model in a test file. If a test needs a variation, pass overrides, or add a preset next to the factory (like `build_poa_claim`).
- A test-local helper is fine for a scenario (for example "a paid POA claim with two extracts") but it must call the factories.
- The only places that construct table models directly are `tests/factories/`, `tests/conftest.py` and tests of the models themselves.

## Adding a model

1. Add `build_<model>` and `create_<model>` to the module for its resource. `create_*` calls `build_*`, so defaults live in one place.
2. Defaults must be valid and unique. Generate references with the helpers in `tests/factories/_common.py`. Do not use fixed ids.
3. Export both from `tests/factories/__init__.py`.
4. Use them in the tests. Do not write the factory without a test that uses it.
