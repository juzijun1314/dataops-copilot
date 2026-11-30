from os import getenv


TEST_POSTGRES_URL = getenv("TEST_POSTGRES_URL") or getenv(
    "POSTGRES_TEST_DATABASE_URL"
)
POSTGRES_SKIP_REASON = (
    "TEST_POSTGRES_URL is required for PostgreSQL integration"
)
