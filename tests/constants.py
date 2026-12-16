"""Values shared by the test database seed, the auth mock and the tests.

``conftest.py`` seeds the application ``SEED_LAA_REFERENCE`` for the provider below,
and its auth mock represents the same user. Import these instead of repeating the
literals, so the seed, the mock and the assertions cannot drift apart.
"""

SEED_LAA_REFERENCE = "INQ-123-456"

# The user the mocked Entra token represents, and the provider the seed gives its
# application.
TEST_USER_FIRM_CODE = "0A123B"
TEST_USER_OFFICE_ID = "0U651L"
TEST_USER_EMAIL = "test@example.com"
