# CoETL Airflow image.
#
# Airflow 3.3.1 on Python 3.12. Airflow 2.x reached end of life on 2026-04-22 and receives no
# further security patches.
FROM apache/airflow:3.3.1-python3.12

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

# The constraints file is the set of versions Airflow tests together. Pinning to it, rather than
# resolving freely, is what makes this build reproducible and keeps the transitive dependencies
# (werkzeug, jinja2, cryptography, flask, requests) on their patched versions.
RUN pip install --no-cache-dir \
      --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-3.3.1/constraints-3.12.txt" \
      -r /opt/airflow/requirements-airflow.txt

# No DAGs are copied in: this image is the runtime only. Workflow DAGs are mounted at runtime and
# the ETL components arrive in a later milestone.
