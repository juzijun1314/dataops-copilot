FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

ARG PYTHON_PACKAGE_INDEX=https://pypi.org/simple

COPY requirements.runtime.txt requirements.lock ./

# Install third-party dependencies in a layer that changes only when the
# dependency declaration changes. The application runs directly from /app,
# so packaging the local project into a wheel is unnecessary here.
RUN pip install \
    --index-url "${PYTHON_PACKAGE_INDEX}" \
    --require-hashes \
    --requirement requirements.lock \
    && pip check

COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./

RUN useradd --create-home --uid 10001 appuser
USER appuser

CMD ["uvicorn", "app.api_app:app", "--host", "0.0.0.0", "--port", "8000"]
