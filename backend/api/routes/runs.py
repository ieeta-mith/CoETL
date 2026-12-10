"""What a workflow's runs did: when, how each went, and what each task produced.

Everything here is read from Airflow, which is where runs live, and is limited to the workflows the
caller may open twice over: the database has to show them the workflow (their own, or one shared with
them), and the DAG that is asked about is named from that workflow's owner, so there is no id a caller
can send that reaches the run of a workflow they cannot see. What a task returned is the data the
workflow worked on, and only the roles that may see it are shown it. The history itself is the
execution logs, which not every role may access.

A run's and a task's records carry far more than a person needs (host names, worker settings, the
run's configuration), so only the fields the history shows are passed on.
"""

from __future__ import annotations

import asyncio
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status

from api.services.workflows import StoreError, WorkflowStore
from api.utils.access import _UUID, owner_query, resolve, standing_of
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


@router.get("/workflows/{slug}/runs")
async def list_runs(
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """A page of the workflow's runs, latest first: the ones it was started for and the ones its schedule made."""
    access = await resolve(store, user, slug, owner)
    access.require("logs")
    dag_id = build_dag_id(slug, access.owner_id)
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
    owner: str | None = owner_query(),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """One run, and how each of its tasks went, in the order the workflow lists them."""
    access = await resolve(store, user, slug, owner)
    access.require("logs")
    row = access.row
    dag_id = build_dag_id(slug, access.owner_id)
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
    owner: str | None = owner_query(),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """A bounded look at what one task returned. It is fetched on request, one task at a time."""
    access = await resolve(store, user, slug, owner)
    access.require("results")
    dag_id = build_dag_id(slug, access.owner_id)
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
    slugs: str = Query("", description="The caller's own workflows, by name, separated by commas"),
    shared: str = Query("", description="Workflows shared with the caller, as <owner>~<name>, separated by commas"),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict[str, dict]:
    """The most recent run of each named workflow that has one, keyed by the name it was asked for as.

    An own workflow's DAG is named from the caller's id, so a name that is not theirs simply has no
    run. A shared one, or an organization's, is looked up only if the database shows the caller that they
    have a way into it.
    A workflow whose run cannot be read is left out rather than failing the rest.
    """
    own = list(dict.fromkeys(part for part in slugs.split(",") if part))
    others = list(dict.fromkeys(part for part in shared.split(",") if part))
    parsed: list[tuple[str, str, str]] = []
    for entry in others:
        owner, _, slug = entry.partition("~")
        if not _UUID.fullmatch(owner) or not _SLUG.fullmatch(slug):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Name shared workflows as <owner>~<name>")
        parsed.append((entry, owner.lower(), slug))
    if (
        len(own) + len(parsed) == 0
        or len(own) + len(parsed) > MAX_LATEST
        or not all(_SLUG.fullmatch(part) for part in own)
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Name between 1 and {MAX_LATEST} workflows")

    targets = [(slug, build_dag_id(slug, user.id)) for slug in own]
    if parsed:
        try:
            # Only the workflows whose execution logs the caller's role may access.
            visible = {
                (row.get("namespace_id") or row["user_id"], row["slug"])
                for row in [*await store.list_shared(user), *await store.list_organization(user)]
                if (held := standing_of(row, user)) is not None and held.can("logs")
            }
        except StoreError:
            visible = set()
        targets += [(key, build_dag_id(slug, owner)) for key, owner, slug in parsed if (owner, slug) in visible]

    airflow = request.app.state.airflow
    gate = asyncio.Semaphore(LATEST_CONCURRENCY)

    async def latest(key: str, dag_id: str) -> tuple[str, dict | None]:
        async with gate:
            try:
                runs, _ = await airflow.get_dag_runs(dag_id, limit=1)
            except AirflowAPIError:
                logger.warning("Could not read the latest run of workflow %s for user %s", key, user.id)
                return key, None
        return key, _pick(runs[0], RUN_FIELDS) if runs else None

    return {key: run for key, run in await asyncio.gather(*(latest(k, d) for k, d in targets)) if run}
