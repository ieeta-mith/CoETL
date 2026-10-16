# CoETL Airflow image.
#
# Airflow 3.3.1 on Python 3.12. Airflow 2.x reached end of life on 2026-04-22 and receives no
# further security patches.
#
# Two stages. `runtime` is what the stack runs; `test` adds the test dependencies on top of it.
# Compose builds the last stage unless a target is named, so every runtime service must ask for
# `target: runtime` explicitly - otherwise it would ship pytest.

# The set of versions Airflow tests together. Declared once here so the two stages cannot drift
# onto different constraint sets; re-declared inside each stage, as build args require.
ARG AIRFLOW_CONSTRAINTS=https://raw.githubusercontent.com/apache/airflow/constraints-3.3.1/constraints-3.12.txt

FROM apache/airflow:3.3.1-python3.12 AS runtime

ENV AIRFLOW_HOME=/opt/airflow \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# The base image drops to the unprivileged `airflow` user (uid 50000); dependencies are installed
# as that user so nothing in the image is owned by root.
USER airflow

# Created here, not just in Compose: Docker initialises an empty named volume from the image's
# directory, ownership included. Without this the auth volume would be created root-owned and the
# unprivileged airflow user could not write the password file into it.
RUN mkdir -p /opt/airflow/auth

COPY --chown=airflow:root requirements-airflow.txt /opt/airflow/requirements-airflow.txt

# Pinning to the constraints file, rather than resolving freely, is what makes this build
# reproducible and keeps the transitive dependencies (werkzeug, jinja2, cryptography, flask,
# requests) on their patched versions.
ARG AIRFLOW_CONSTRAINTS
RUN pip install --no-cache-dir \
      --constraint "${AIRFLOW_CONSTRAINTS}" \
      -r /opt/airflow/requirements-airflow.txt

# The components the generated DAGs import, as a package on the import path. They are not placed
# under /opt/airflow/dags: that directory is a volume the API writes DAG files into, and a volume
# is filled from the image once and never refreshed, so a component copied there would be stale
# after the first rebuild.
ENV PYTHONPATH=/opt/airflow/lib
COPY --chown=airflow:root dags/components /opt/airflow/lib/components

# No DAGs are copied into the image: the DAG files are written at run time.


# Test dependencies, on top of the runtime. Built from `runtime` rather than from the base image
# so the tests run against exactly the packages the code runs against.
FROM runtime AS test

# Node is what Supabase's own key generator signs with, and the tests run the local stack's
# environment generator, which calls it. It is in the test stage only; nothing that runs gets it.
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*
USER airflow

COPY --chown=airflow:root requirements-dev.txt /opt/airflow/requirements-dev.txt

# The same constraints file as above, so the packages pytest shares with the runtime (pluggy,
# packaging) are not resolved onto different versions here than the code uses in production.
ARG AIRFLOW_CONSTRAINTS
RUN pip install --no-cache-dir \
      --constraint "${AIRFLOW_CONSTRAINTS}" \
      -r /opt/airflow/requirements-dev.txt
