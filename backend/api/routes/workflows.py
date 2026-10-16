"""Submitting a workflow, and uploading the input files it reads.

Both routes act for the signed-in user and no one else: a workflow is compiled into that user's
own namespace, and an upload lands under that user's own folder.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from api.schemas.workflow import WorkflowAirflow
from api.services.storage import StorageError, UploadStorage
from api.utils.auth import CurrentUser, get_current_user
from api.utils.connections import ConnectionRejected
from api.utils.connections import prepare as prepare_connections
from api.utils.dag_factory import DagValidationError, generate_dag
from api.utils.uploads import MAX_UPLOAD_BYTES, UploadRejected, validate_filename

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


def get_storage(request: Request) -> UploadStorage:
    return request.app.state.storage


@router.post("/new")
async def submit_workflow(
    workflow: WorkflowAirflow,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, str]:
    """Compile a workflow into a DAG in the caller's namespace.

    The same name from the same user replaces the earlier DAG; another user's is never touched,
    since the user id is part of the DAG's id and of the path it is written to.

    Database connections are taken out of the workflow first and stored with Airflow under the
    caller's own ids, so no host, login or password is written into the DAG.
    """
    state = request.app.state

    try:
        # Resolving a host name blocks, so this runs off the event loop.
        redacted, connections = await run_in_threadpool(
            prepare_connections, workflow.model_dump(), current_user.id, state.database_hosts
        )
    except ConnectionRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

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
        dag_id = await run_in_threadpool(
            lambda: generate_dag(redacted, current_user.id, output_dir=state.settings.dag_output_dir)
        )
    except DagValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except OSError as exc:
        logger.error("Could not write a DAG for user %s: %s", current_user.id, type(exc).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not save the workflow") from exc

    return {"status": "success", "message": "Workflow compiled", "dag_id": dag_id}


@router.post("/file_input")
async def upload_input_file(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    storage: UploadStorage = Depends(get_storage),
) -> dict[str, str | int]:
    """Store a file a workflow's tasks can read.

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

    # The request was already held to the size limit as it arrived; this reads at most one byte
    # more than the limit, so a mistake there cannot turn into an unbounded read here.
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is too large")
    if not content:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File is empty")

    try:
        await storage.upload(current_user, filename, content, content_type)
    except StorageError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not store the file") from exc

    logger.info("Stored an upload for user %s (%d bytes)", current_user.id, len(content))
    return {"status": "saved", "filename": filename, "size": len(content)}
