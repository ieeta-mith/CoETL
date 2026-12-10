"""Submitting a workflow, and uploading the input files it reads.

These routes act for the signed-in user: a workflow is compiled into their own namespace, or into the
organization's when it is one they make for an organization, and an upload lands under their own folder
or the organization's.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from api.schemas.workflow import WorkflowAirflow
from api.services.storage import StorageError, UploadStorage
from api.services.workflows import (
    NotPermitted,
    StoreError,
    WorkflowExists,
    WorkflowNotFound,
    WorkflowStore,
)
from api.utils.access import (
    ORGANIZATION_CONNECTIONS,
    Access,
    organization_for_new,
    organization_query,
    owner_query,
    resolve,
)
from api.utils.airflow_api import AirflowAPIError
from api.utils.auth import CurrentUser, get_current_user
from api.utils.connections import ConnectionRejected
from api.utils.connections import prepare as prepare_connections
from api.utils.dag_factory import (
    DagValidationError,
    build_dag_id,
    dag_file_modified,
    dag_file_relative,
    generate_dag,
    remove_dag,
    render_dag,
)
from api.utils.definitions import same_structure
from api.utils.organization_roles import Role as OrganizationRole
from api.utils.schedule import ScheduleRejected, execution_mode
from api.utils.uploads import MAX_UPLOAD_BYTES, UploadRejected, validate_filename

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])

# How many names a copy tries ("<name> copy", "<name> copy 2", ...) before giving up.
MAX_COPY_ATTEMPTS = 50


def get_storage(request: Request) -> UploadStorage:
    return request.app.state.storage


SLUG = Path(pattern=r"^[a-z0-9_]{1,100}$", description="The workflow's name as it appears in its DAG id")

# What an uploaded workflow file may weigh: far more than any real workflow, far less than a problem.
MAX_WORKFLOW_FILE_BYTES = 1024 * 1024


def get_store(request: Request) -> WorkflowStore:
    return request.app.state.workflows


def _definition(workflow: dict) -> dict:
    """What is stored of a workflow: everything but its name, which has a column of its own."""
    return {key: value for key, value in workflow.items() if key != "dag_id"}


def _slug_of(name: str) -> str:
    try:
        return build_dag_id(name)
    except DagValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


def _summary(row: dict) -> dict:
    return {key: row.get(key) for key in ("id", "name", "slug", "status", "created_at", "last_edit", "last_run")}


def _organization(row: dict) -> dict | None:
    """The organization a workflow belongs to, as a page shows it, or None for a personal workflow."""
    organization = row.get("organizations")
    if not organization:
        return None
    return {"id": organization.get("id"), "name": organization.get("name")}


def _detail(access: Access) -> dict:
    row = access.row
    definition = row.get("definition") or {}
    detail = {
        **_summary(row),
        "schedule": definition.get("schedule"),
        "start_date": definition.get("start_date"),
        "tasks": definition.get("tasks", []),
        # Whose namespace it is in, who made it and what the caller may do with it, for a page to show
        # only what it can offer.
        "owner_id": access.owner_id,
        "created_by": row.get("user_id"),
        "organization": _organization(row),
        "deletion_requested_at": row.get("deletion_requested_at"),
        "role": access.role.value,
        "permissions": access.standing.permissions(),
    }
    if not access.can("logs"):
        # How the workflow last ran is part of its execution logs, which not every role may see.
        detail["status"] = None
        detail["last_run"] = None
    return detail


async def _prepare(
    request: Request, user: CurrentUser, workflow: dict, owner_id: str | None = None, refusal: str | None = None
) -> tuple[dict, list]:
    """Validate a workflow and take its connection details out, without changing anything.

    Nothing is stored or written before this has accepted the workflow, so a workflow that is going
    to be refused leaves no trace. A workflow belongs to its namespace, so that is whose connections
    it is checked and compiled with; someone who may not set them up (`refusal` says why) may use them
    by name but not create or replace one, since that is changing where the owner's data is sent.
    """
    state = request.app.state
    owner = owner_id or user.id
    try:
        # Resolving a host name blocks, so this runs off the event loop.
        redacted, connections = await run_in_threadpool(
            prepare_connections, workflow, owner, state.database_hosts
        )
        await run_in_threadpool(render_dag, redacted, owner)
    except ConnectionRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except DagValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if connections and refusal:
        raise HTTPException(status.HTTP_403_FORBIDDEN, refusal)
    return redacted, connections


async def _publish(request: Request, owner_id: str, redacted: dict, connections: list) -> str:
    """Store the workflow's connections with Airflow and write its DAG. Returns the DAG's id."""
    state = request.app.state
    for connection in connections:
        await state.airflow.upsert_connection(
            connection.connection_id,
            host=connection.host,
            port=connection.port,
            schema=connection.schema,
            login=connection.login,
            password=connection.password,
        )
        logger.info("Stored database connection %s", connection.connection_id)
    try:
        return await run_in_threadpool(
            lambda: generate_dag(redacted, owner_id, output_dir=state.settings.dag_output_dir)
        )
    except OSError as exc:
        logger.error("Could not write a DAG for user %s: %s", owner_id, type(exc).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not save the workflow") from exc


async def _create(
    request: Request,
    user: CurrentUser,
    workflow: dict,
    store: WorkflowStore,
    organization_id: str | None = None,
) -> dict:
    """Save a new workflow and compile it, as the caller's own or as an organization's.

    A name that is already taken in that namespace is refused first. An organization's workflow is in
    the organization's namespace, whoever makes it; the connections it sets up are the organization's
    too, so only its owner and admins may set one up.
    """
    name = workflow["dag_id"].strip()
    slug = _slug_of(name)
    workflow = {**workflow, "dag_id": name}
    namespace = user.id
    refusal = None
    if organization_id is not None:
        role = await organization_for_new(request, user, organization_id)
        namespace = organization_id.lower()
        if role not in (OrganizationRole.OWNER, OrganizationRole.ADMIN):
            refusal = ORGANIZATION_CONNECTIONS
    redacted, connections = await _prepare(request, user, workflow, namespace, refusal)

    try:
        await store.create(user, name, slug, _definition(redacted), organization_id and namespace)
    except WorkflowExists as exc:
        taken = "You already have a workflow with this name"
        if organization_id is not None:
            taken = "The organization already has a workflow with this name"
        raise HTTPException(status.HTTP_409_CONFLICT, taken) from exc
    except NotPermitted as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You do not have permission to do that in this organization"
        ) from exc
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc

    try:
        dag_id = await _publish(request, namespace, redacted, connections)
    except Exception:
        # The row was made for a workflow that could not be compiled; leave nothing half-saved.
        try:
            await store.delete(user, slug, namespace)
        except (WorkflowNotFound, StoreError):
            logger.error("Could not roll back workflow %s for user %s", slug, user.id)
        raise

    logger.info("Created workflow %s in namespace %s for user %s", slug, namespace, user.id)
    return {"status": "success", "message": "Workflow compiled", "dag_id": dag_id, "name": name, "slug": slug}


@router.get("/all")
async def list_workflows(
    current_user: CurrentUser = Depends(get_current_user), store: WorkflowStore = Depends(get_store)
) -> list[dict]:
    try:
        return [_summary(row) for row in await store.list(current_user)]
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc


@router.post("/new")
async def submit_workflow(
    workflow: WorkflowAirflow,
    request: Request,
    organization: str | None = organization_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Save a new workflow and compile it into a DAG in the caller's namespace, or the organization's.

    Database connections are taken out of the workflow first and stored with Airflow under the
    namespace's own ids, so no host, login or password is written into the DAG or the database.
    """
    return await _create(request, current_user, workflow.model_dump(), store, organization)


@router.post("/upload")
async def upload_workflow(
    request: Request,
    organization: str | None = organization_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Save a workflow from a JSON file, as downloaded from another workflow.

    Read by hand, after the caller is authenticated, for the same reason as an input file.
    """
    try:
        form = await request.form(max_files=1, max_fields=1)
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Expected a multipart upload with one file") from exc
    file = form.get("file")
    if not isinstance(file, UploadFile):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Expected a multipart upload with one file")
    if not (file.filename or "").lower().endswith(".json"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only JSON files are accepted")

    content = await file.read(MAX_WORKFLOW_FILE_BYTES + 1)
    if len(content) > MAX_WORKFLOW_FILE_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is too large")
    try:
        document = json.loads(content.decode("utf-8"))
        workflow = WorkflowAirflow(**document)
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        # A validation error is worded for the field; it is not given the value that failed.
        detail = "The file is not a valid workflow"
        if isinstance(exc, ValidationError):
            detail = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail) from exc

    return await _create(request, current_user, workflow.model_dump(), store, organization)


@router.get("/{slug}")
async def get_workflow(
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    access = await resolve(store, current_user, slug, owner)
    access.require("view")
    detail = _detail(access)
    sees_runs = access.can("logs")
    detail["paused"] = await _is_paused(request, access.owner_id, slug) if detail["schedule"] and sees_runs else None
    return detail


async def _is_paused(request: Request, owner_id: str, slug: str) -> bool | None:
    """Whether the workflow's schedule is paused, or None if Airflow cannot say.

    A page that shows a workflow is not stopped by Airflow being slow to answer.
    """
    try:
        dag = await request.app.state.airflow.get_dag(build_dag_id(slug, owner_id))
    except AirflowAPIError:
        logger.warning("Could not tell whether workflow %s of user %s is paused", slug, owner_id)
        return None
    return bool(dag.get("is_paused"))


@router.put("/{slug}")
async def update_workflow(
    workflow: WorkflowAirflow,
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Replace a workflow's tasks and recompile it. A workflow keeps the name it was made with."""
    access = await resolve(store, current_user, slug, owner)
    access.require("structure")
    if _slug_of(workflow.dag_id.strip()) != slug:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A workflow cannot be renamed")

    body = workflow.model_dump()
    redacted, connections = await _prepare(request, current_user, body, access.owner_id, access.connections_refusal)
    try:
        row = await store.update(current_user, slug, _definition(redacted), access.owner_id)
    except WorkflowNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workflow not found") from exc
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc

    # Compiled under the name it was saved with, so the DAG and the row never disagree about it.
    dag_id = await _publish(request, access.owner_id, {**redacted, "dag_id": row["name"]}, connections)
    logger.info("Updated workflow %s of user %s as %s", slug, access.owner_id, current_user.id)
    return {"status": "success", "message": "Workflow compiled", "dag_id": dag_id, "name": row["name"], "slug": slug}


@router.post("/{slug}/execute")
async def execute_workflow(
    workflow: WorkflowAirflow,
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Run a workflow now, or leave it to run at the time or times it names.

    The values submitted are what runs: they are validated as a new workflow is, saved as the
    workflow's definition (without connection details) and compiled, so the DAG, the stored
    definition and a download of it all agree. A workflow with no schedule is run at once; one with
    a schedule is left for Airflow to run, and any schedule it had before is replaced by this one.
    """
    access = await resolve(store, current_user, slug, owner)
    # Running with new values saves them: it takes the right to run the workflow and to modify its
    # parameters, which is not the right to change its structure.
    access.require("run")
    access.require("parameters")
    owner_id = access.owner_id
    if _slug_of(workflow.dag_id.strip()) != slug:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A workflow cannot be renamed")
    try:
        mode = execution_mode(workflow.schedule, workflow.start_date)
    except ScheduleRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    redacted, connections = await _prepare(
        request, current_user, workflow.model_dump(), owner_id, access.connections_refusal
    )
    if not access.can("structure") and not same_structure(access.row.get("definition") or {}, redacted):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You can change a workflow's parameters, not its structure"
        )
    try:
        row = await store.update(current_user, slug, _definition(redacted), owner_id)
    except WorkflowNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workflow not found") from exc
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc

    state = request.app.state
    dag_id = await _publish(request, owner_id, {**redacted, "dag_id": row["name"]}, connections)

    # Airflow has to have read the file as it now stands before a run is started from it.
    modified = await run_in_threadpool(
        dag_file_modified, dag_id, owner_id, output_dir=state.settings.dag_output_dir
    )
    dag = await state.airflow.wait_for_dag_parse(
        dag_id,
        modified,
        file=dag_file_relative(dag_id, owner_id, output_dir=state.settings.dag_output_dir),
    )
    # Compiling again does not change whether a DAG is paused, so a workflow whose schedule was paused
    # would be given a new one that never runs. Choosing a schedule is asking for it to run.
    if dag.get("is_paused"):
        await state.airflow.set_paused(dag_id, False)

    if mode != "now":
        await _record(store, current_user, slug, "queued", owner=owner_id)
        logger.info("Scheduled workflow %s of user %s as %s (%s)", slug, owner_id, current_user.id, mode)
        message = "Workflow scheduled" if mode == "later" else "Workflow scheduled to repeat"
        return {"status": "success", "message": message, "dag_id": dag_id, "mode": mode, "run": None}

    started = datetime.now(UTC)
    run = await state.airflow.trigger_dag_run(dag_id)
    run_id = run["dag_run_id"]
    await _record(store, current_user, slug, "running", started, owner_id)
    reached = await state.airflow.wait_for_dag_run(dag_id, run_id)
    await _record(store, current_user, slug, reached, owner=owner_id)
    logger.info("Ran workflow %s of user %s as %s: %s", slug, owner_id, current_user.id, reached)
    return {
        "status": "success",
        "message": "Workflow ran" if reached == "success" else "Workflow started",
        "dag_id": dag_id,
        "mode": mode,
        "run": {"dag_run_id": run_id, "state": reached},
    }


async def _set_schedule_paused(
    request: Request, user: CurrentUser, store: WorkflowStore, slug: str, owner: str | None, paused: bool
) -> dict:
    access = await resolve(store, user, slug, owner)
    access.require("run")
    if not (access.row.get("definition") or {}).get("schedule"):
        raise HTTPException(status.HTTP_409_CONFLICT, "This workflow has no schedule")

    try:
        await request.app.state.airflow.set_paused(build_dag_id(slug, access.owner_id), paused)
    except AirflowAPIError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(status.HTTP_409_CONFLICT, "Airflow has not loaded this workflow yet") from exc
        raise
    await _record(store, user, slug, "paused" if paused else "queued", owner=access.owner_id)
    logger.info(
        "%s the schedule of workflow %s of user %s as %s",
        "Paused" if paused else "Resumed", slug, access.owner_id, user.id,
    )
    return {"status": "success", "paused": paused}


@router.post("/{slug}/schedule/pause")
async def pause_schedule(
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Stop a workflow's schedule from starting runs. A run started by hand still works."""
    return await _set_schedule_paused(request, current_user, store, slug, owner, True)


@router.post("/{slug}/schedule/resume")
async def resume_schedule(
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Let a paused schedule start runs again. Runs it missed while paused are not made up."""
    return await _set_schedule_paused(request, current_user, store, slug, owner, False)


async def _record(
    store: WorkflowStore, user: CurrentUser, slug: str, status_: str, ran_at=None, owner: str | None = None
) -> None:
    """Note the run on the workflow. It is a label, so failing to write it does not fail the run."""
    try:
        await store.record_run(user, slug, status_, ran_at, owner)
    except (WorkflowNotFound, StoreError):
        logger.warning("Could not record the state of workflow %s for user %s", slug, user.id)


@router.delete("/{slug}")
async def delete_workflow(
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict[str, str]:
    """Delete a workflow and its DAG.

    A personal workflow is its owner's to delete; an organization's is its owner's and admins', and
    the person who made it asks for that instead. The DAG goes first. A workflow that is deleted but
    whose DAG stays would keep running on its schedule, so if the file cannot be removed the workflow
    is kept and the call fails.
    """
    access = await resolve(store, current_user, slug, owner)
    access.require("delete")

    try:
        await run_in_threadpool(
            remove_dag, slug, access.owner_id, output_dir=request.app.state.settings.dag_output_dir
        )
    except OSError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not remove the workflow's DAG") from exc

    try:
        await store.delete(current_user, slug, access.owner_id)
    except WorkflowNotFound:
        pass
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc

    logger.info("Deleted workflow %s of namespace %s as %s", slug, access.owner_id, current_user.id)
    return {"status": "success", "message": "Workflow deleted"}


async def _set_deletion_requested(
    store: WorkflowStore, user: CurrentUser, slug: str, owner: str | None, requested: bool
) -> dict:
    access = await resolve(store, user, slug, owner)
    if access.organization is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only a workflow of an organization can be put up for deletion"
        )
    # Asking is the creator's; taking the request back, or turning it down, is theirs or whoever can delete.
    if not (access.standing.request_deletion or (not requested and access.can("delete"))):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do that with this workflow")
    try:
        row = await store.set_deletion_requested(user, slug, requested, access.owner_id)
    except WorkflowNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workflow not found") from exc
    except NotPermitted as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You do not have permission to do that with this workflow"
        ) from exc
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc
    logger.info(
        "%s deletion of workflow %s of namespace %s as %s",
        "Asked for" if requested else "Withdrew the request for", slug, access.owner_id, user.id,
    )
    return {"status": "success", "deletion_requested_at": row.get("deletion_requested_at")}


@router.post("/{slug}/deletion-request")
async def request_deletion(
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Ask for an organization's workflow to be deleted. An owner or admin of the organization decides."""
    return await _set_deletion_requested(store, current_user, slug, owner, True)


@router.delete("/{slug}/deletion-request")
async def withdraw_deletion_request(
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Take a request for deletion back, or turn it down: the workflow is kept."""
    return await _set_deletion_requested(store, current_user, slug, owner, False)


@router.post("/{slug}/copy")
async def copy_workflow(
    request: Request,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    organization: str | None = organization_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Save a copy of a workflow under a new name: "<name> copy", then "<name> copy 2", and so on.

    The copy is the caller's own unless they name an organization to make it for, whoever the original
    belongs to: it runs with the connections and files of whose it is, not the original owner's.
    """
    access = await resolve(store, current_user, slug, owner)
    access.require("copy")
    row = access.row

    # The stored definition is not trusted because it was stored: it is checked as a submission is.
    try:
        original = WorkflowAirflow(**{**(row.get("definition") or {}), "dag_id": row["name"]}).model_dump()
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "This workflow can no longer be copied as it stands"
        ) from exc

    for attempt in range(1, MAX_COPY_ATTEMPTS + 1):
        suffix = " copy" if attempt == 1 else f" copy {attempt}"
        name = row["name"][: 100 - len(suffix)] + suffix
        try:
            return await _create(request, current_user, {**original, "dag_id": name}, store, organization)
        except HTTPException as exc:
            if exc.status_code != status.HTTP_409_CONFLICT:
                raise
    raise HTTPException(status.HTTP_409_CONFLICT, "Too many copies of this workflow already exist")


@router.get("/{slug}/download")
async def download_workflow(
    slug: str = SLUG,
    owner: str | None = owner_query(),
    current_user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> JSONResponse:
    """The workflow as a JSON document that can be uploaded again. Connection details are not in it."""
    access = await resolve(store, current_user, slug, owner)
    access.require("view")
    row = access.row

    return JSONResponse(
        {"dag_id": row["name"], **(row.get("definition") or {})},
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )


@router.post("/file_input")
async def upload_input_file(
    request: Request,
    organization: str | None = organization_query(),
    current_user: CurrentUser = Depends(get_current_user),
    storage: UploadStorage = Depends(get_storage),
) -> dict[str, str | int]:
    """Store a file a workflow's tasks can read: the caller's own, or an organization's they may make workflows in.

    The body is read here, by hand, rather than declared as a `File` parameter: a declared one is
    parsed before the caller is authenticated, which would hand the multipart parser to anyone who
    can reach the API. Read after the `current_user` dependency has run, only a signed-in user's
    body is ever parsed.
    """
    try:
        form = await request.form(max_files=1, max_fields=1)
    except Exception as exc:
        logger.info("Could not read an upload from user %s: %s", current_user.id, type(exc).__name__)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Expected a multipart upload with one file") from exc
    file = form.get("file")
    if not isinstance(file, UploadFile):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Expected a multipart upload with one file")

    try:
        filename, content_type = validate_filename(file.filename)
    except UploadRejected as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if organization is not None:
        await organization_for_new(request, current_user, organization)

    # The request was already held to the size limit as it arrived; this reads at most one byte
    # more than the limit, so a mistake there cannot turn into an unbounded read here.
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is too large")
    if not content:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File is empty")

    try:
        await storage.upload(current_user, filename, content, content_type, organization and organization.lower())
    except StorageError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not store the file") from exc

    logger.info("Stored an upload for user %s (%d bytes)", current_user.id, len(content))
    return {"status": "saved", "filename": filename, "size": len(content)}
