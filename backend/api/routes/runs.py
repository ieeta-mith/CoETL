"""What a workflow's runs did: when, how each went, and what each task produced.

Everything here is read from Airflow, which is where runs live, and is limited to the caller's own
workflows twice over: the workflow has to be one the caller owns, and the DAG that is asked about is
named from the caller's own id, so there is no id a caller can send that reaches another user's run.

A run's and a task's records carry far more than a person needs (host names, worker settings, the
run's configuration), so only the fields the history shows are passed on.
"""

from __future__ import annotations

import asyncio
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status

from api.services.workflows import StoreError, WorkflowNotFound, WorkflowStore
from api.utils.airflow_api import AirflowAPIError, ResponseTooLarge
from api.utils.auth import CurrentUser, get_current_user
from api.utils.dag_factory import build_dag_id
from api.utils.previews import preview

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["runs"])

SLUG_PATTERN = r"^[a-z0-9_]{1,100}$"
SLUG = Path(pattern=SLUG_PATTERN, description="The workflow's name as it appears in its DAG id")
# What Airflow calls a run: "manual__2026-10-19T09:26:26.554393+00:00", "scheduled__...".
RUN_ID = Path(pattern=r"^[A-Za-z0-9_.:+\-]{1,250}$", description="A run's id")
# A task's id is a name the compiler turned into an identifier.
TASK_ID = Path(pattern=r"^[A-Za-z0-9_]{1,100}$", description="A task's id")

RUN_FIELDS = ("dag_run_id", "run_type", "state", "logical_date", "run_after", "start_date", "end_date", "duration")
TASK_FIELDS = ("task_id", "state", "start_date", "end_date", "duration", "try_number")

# The most of a task's result that is read to make a preview of it. Larger than any input file can
# become as JSON, and no larger, so a result that is over it is one nothing here could have made.
MAX_RESULT_BYTES = 64 * 1024 * 1024

MAX_LATEST = 25
LATEST_CONCURRENCY = 5

_SLUG = re.compile(SLUG_PATTERN)


def get_store(request: Request) -> WorkflowStore:
    return request.app.state.workflows


def _pick(record: dict, fields: tuple[str, ...]) -> dict:
    return {field: record.get(field) for field in fields}


async def _owned(store: WorkflowStore, user: CurrentUser, slug: str) -> dict:
    """The caller's workflow, or a 404 that is the same whether it is someone else's or nobody's."""
    try:
        return await store.get(user, slug)
    except WorkflowNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workflow not found") from exc
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc


@router.get("/workflows/{slug}/runs")
async def list_runs(
    request: Request,
    slug: str = SLUG,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """A page of the workflow's runs, latest first: the ones it was started for and the ones its schedule made."""
    await _owned(store, user, slug)
    dag_id = build_dag_id(slug, user.id)
    try:
        runs, total = await request.app.state.airflow.get_dag_runs(dag_id, limit=limit, offset=offset)
    except AirflowAPIError as exc:
        if exc.status_code != status.HTTP_404_NOT_FOUND:
            raise
        # Airflow has not read the workflow yet, so it has no runs.
        runs, total = [], 0
    return {"runs": [_pick(run, RUN_FIELDS) for run in runs], "total": total}


@router.get("/workflows/{slug}/runs/{run_id}")
async def get_run(
    request: Request,
    slug: str = SLUG,
    run_id: str = RUN_ID,
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """One run, and how each of its tasks went, in the order the workflow lists them."""
    row = await _owned(store, user, slug)
    dag_id = build_dag_id(slug, user.id)
    airflow = request.app.state.airflow
    try:
        run = await airflow.get_dag_run(dag_id, run_id)
        tasks = await airflow.get_task_instances(dag_id, run_id)
    except AirflowAPIError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found") from exc
        raise

    order = {task.get("id"): position for position, task in enumerate((row.get("definition") or {}).get("tasks", []))}
    tasks.sort(key=lambda task: order.get(task.get("task_id"), len(order)))
    return {"run": _pick(run, RUN_FIELDS), "tasks": [_pick(task, TASK_FIELDS) for task in tasks]}


@router.get("/workflows/{slug}/runs/{run_id}/tasks/{task_id}/output")
async def get_task_output(
    request: Request,
    slug: str = SLUG,
    run_id: str = RUN_ID,
    task_id: str = TASK_ID,
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """A bounded look at what one task returned. It is fetched on request, one task at a time."""
    await _owned(store, user, slug)
    dag_id = build_dag_id(slug, user.id)
    try:
        found, value = await request.app.state.airflow.get_task_return_value(
            dag_id, run_id, task_id, max_bytes=MAX_RESULT_BYTES
        )
    except ResponseTooLarge:
        logger.info("Result of task %s in workflow %s is too large to preview", task_id, slug)
        return {"task_id": task_id, "has_output": True, "preview": {"kind": "too_large"}}
    except AirflowAPIError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found") from exc
        raise

    if not found:
        return {"task_id": task_id, "has_output": False, "preview": None}
    return {"task_id": task_id, "has_output": True, "preview": preview(value)}


@router.get("/runs/latest")
async def latest_runs(
    request: Request,
    slugs: str = Query(..., description="Workflow names, separated by commas"),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, dict]:
    """The most recent run of each named workflow of the caller's, for the ones that have one.

    The DAG that is asked about is named from the caller's id, so a name that is not the caller's
    simply has no run. A workflow whose run cannot be read is left out rather than failing the rest.
    """
    wanted = list(dict.fromkeys(part for part in slugs.split(",") if part))
    if not wanted or len(wanted) > MAX_LATEST or not all(_SLUG.fullmatch(part) for part in wanted):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Name between 1 and {MAX_LATEST} workflows")

    airflow = request.app.state.airflow
    gate = asyncio.Semaphore(LATEST_CONCURRENCY)

    async def latest(slug: str) -> tuple[str, dict | None]:
        async with gate:
            try:
                runs, _ = await airflow.get_dag_runs(build_dag_id(slug, user.id), limit=1)
            except AirflowAPIError:
                logger.warning("Could not read the latest run of workflow %s for user %s", slug, user.id)
                return slug, None
        return slug, _pick(runs[0], RUN_FIELDS) if runs else None

    return {slug: run for slug, run in await asyncio.gather(*(latest(s) for s in wanted)) if run}
