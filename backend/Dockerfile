# CoETL API image.
#
# Python 3.12 on Debian trixie, pinned to a patch release so a rebuild installs the same
# interpreter. Python 3.10 - what this service was first written against - reaches end of life on
# 2026-10-31.
#
# Two stages, matching the Airflow image: `runtime` is what the stack runs, `test` adds the test
# dependencies on top of it. Compose builds the last stage unless a target is named, so the
# service must ask for `target: runtime` explicitly - otherwise it would ship pytest.

FROM python:3.12.15-slim-trixie AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Unprivileged from the start: nothing this service does needs root, and the image is the only
# place that can be fixed once it is running.
#
# Group 0 is deliberate rather than incidental. Generated DAG files are written to a volume the
# Airflow containers share, and the Airflow image owns that path as `airflow:root` with group
# write - which is how it supports being run under an arbitrary uid. Joining group 0 is what lets
# this service write there without running as root or borrowing Airflow's uid.
RUN useradd --create-home --uid 10001 --gid 0 coetl

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=coetl:0 api /app/api

USER coetl

EXPOSE 8000

# No reloader: it watches the filesystem, holds the source tree open and restarts the process on
# a write, none of which belongs in a deployed service.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]


# Test dependencies, on top of the runtime, so the suite runs against exactly the packages the
# service runs against.
FROM runtime AS test

USER root
COPY requirements-dev.txt /app/requirements-dev.txt
RUN pip install --no-cache-dir -r /app/requirements-dev.txt
USER coetl
