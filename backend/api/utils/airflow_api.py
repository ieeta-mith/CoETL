"""Client for the Airflow REST API v2.

Airflow 3 removed the v1 API and its Basic-auth backend. Access is a bearer token now: the
credentials are exchanged once at `POST /auth/token`, which sits alongside the versioned API
rather than under it, and the returned token is sent on every subsequent call. The token is
cached for the life of the client and re-fetched when Airflow rejects it, so a token expiring
mid-session costs one retry rather than an error.

Failures are raised as `AirflowAPIError`, which carries the status to return to the caller and
nothing else. Airflow's own response body is logged, never propagated: it describes internal
paths and configuration, and the user asking for a workflow's runs has no use for it.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 30.0

# How long to wait for the DAG processor to pick up a newly written DAG file, and how long to
# watch a run before handing back whatever state it has reached.
DAG_REGISTRATION_TIMEOUT = 300.0
DAG_REGISTRATION_INTERVAL = 5.0
# A rewritten DAG file is read again within the scheduler's file interval; this allows a little more.
DAG_PARSE_TIMEOUT = 90.0
DAG_PARSE_INTERVAL = 2.0
RUN_COMPLETION_TIMEOUT = 60.0
RUN_COMPLETION_INTERVAL = 5.0

TERMINAL_RUN_STATES = frozenset({"success", "failed"})


class AirflowAPIError(RuntimeError):
    """Airflow could not be reached, or answered with an error."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class AirflowClient:
    """Thin async wrapper over the endpoints CoETL uses.

    Scheduling policy and DAG naming live with the code that owns them; this class only speaks
    HTTP to Airflow.
    """

    def __init__(
        self,
        api_base: str,
        token_url: str,
        username: str,
        password: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._api_base = api_base.rstrip("/")
        self._token_url = token_url
        self._username = username
        self._password = password
        self._client = httpx.AsyncClient(transport=transport, timeout=timeout)
        self._token: str | None = None
        # Serialises token fetches so a burst of requests on a cold client performs one exchange
        # rather than one per request.
        self._token_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _fetch_token(self) -> str:
        try:
            response = await self._client.post(
                self._token_url,
                json={"username": self._username, "password": self._password},
            )
        except httpx.RequestError as exc:
            logger.error("Could not reach the Airflow token endpoint: %s", exc)
            raise AirflowAPIError("Airflow is unavailable", status_code=503) from exc

        if response.status_code >= 400:
            logger.error("Airflow rejected the service credentials (%s)", response.status_code)
            raise AirflowAPIError("Airflow authentication failed", status_code=502)

        token = response.json().get("access_token")
        if not token:
            logger.error("Airflow returned no access token")
            raise AirflowAPIError("Airflow authentication failed", status_code=502)
        return token

    async def _authorization(self, *, refresh: bool = False) -> str:
        async with self._token_lock:
            if refresh or self._token is None:
                self._token = await self._fetch_token()
            return self._token

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """Send an authenticated request, refreshing the token once if it is refused."""
        url = f"{self._api_base}{path}"
        token = await self._authorization()

        for attempt in range(2):
            try:
                response = await self._client.request(
                    method, url, headers={"Authorization": f"Bearer {token}"}, **kwargs
                )
            except httpx.RequestError as exc:
                logger.error("Request to Airflow failed: %s %s: %s", method, path, exc)
                raise AirflowAPIError("Airflow is unavailable", status_code=503) from exc

            if response.status_code == 401 and attempt == 0:
                logger.info("Airflow token rejected; requesting a new one")
                token = await self._authorization(refresh=True)
                continue
            return response

        raise AirflowAPIError("Airflow authentication failed", status_code=502)

    async def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self._request(method, path, **kwargs)
        if response.status_code >= 400:
            logger.error(
                "Airflow answered %s for %s %s: %s",
                response.status_code,
                method,
                path,
                response.text[:500],
            )
            status = response.status_code if response.status_code in (404, 409) else 502
            raise AirflowAPIError("Airflow request failed", status_code=status)
        return response.json()

    async def upsert_connection(
        self,
        connection_id: str,
        *,
        host: str,
        port: int,
        schema: str,
        login: str,
        password: str,
        conn_type: str = "postgres",
    ) -> None:
        """Create a connection, or replace it if one with this id exists.

        Airflow stores the password encrypted and returns it masked. Its error answers for this
        endpoint can repeat what was submitted, so they are never logged or passed on: the status
        is all that is kept.
        """
        body = {
            "connection_id": connection_id,
            "conn_type": conn_type,
            "host": host,
            "port": port,
            "schema": schema,
            "login": login,
            "password": password,
        }
        response = await self._request("POST", "/connections", json=body)
        if response.status_code == 409:
            response = await self._request("PATCH", f"/connections/{connection_id}", json=body)
        if response.status_code >= 400:
            logger.error("Airflow refused to store a connection (%s)", response.status_code)
            raise AirflowAPIError("Could not store the database connection", status_code=502)

    async def get_dag(self, dag_id: str) -> dict:
        """Fetch a DAG's metadata."""
        return await self._json("GET", f"/dags/{dag_id}")

    async def wait_for_dag(
        self,
        dag_id: str,
        *,
        timeout: float = DAG_REGISTRATION_TIMEOUT,
        interval: float = DAG_REGISTRATION_INTERVAL,
    ) -> bool:
        """Wait until a newly written DAG file has been parsed and registered.

        A DAG file appears on disk before Airflow knows about it, so triggering it straight after
        writing it races the DAG processor.
        """
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            response = await self._request("GET", f"/dags/{dag_id}")
            if response.status_code == 200:
                return True
            if response.status_code != 404:
                logger.error("Unexpected %s while polling for DAG", response.status_code)
                raise AirflowAPIError("Airflow request failed", status_code=502)
            if asyncio.get_running_loop().time() + interval >= deadline:
                logger.error("DAG %s was not registered within %ss", dag_id, timeout)
                raise AirflowAPIError("Workflow was not registered in time", status_code=504)
            await asyncio.sleep(interval)

    async def wait_for_dag_parse(
        self,
        dag_id: str,
        since: datetime,
        *,
        file: str | None = None,
        timeout: float = DAG_PARSE_TIMEOUT,
        interval: float = DAG_PARSE_INTERVAL,
    ) -> dict:
        """Wait until Airflow has read the DAG file as it was at `since`, and found it loadable.

        A run triggered right after a file is rewritten starts from whichever version Airflow last
        read, which is the old one until the file is read again. A file that cannot be imported
        leaves the old version in place and its parse time unchanged; the only sign is an import
        error recorded against the file, so `file` (its path inside the DAGs folder) is how a file
        that failed to load is told from one that has not been read yet.
        """
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            response = await self._request("GET", f"/dags/{dag_id}")
            if response.status_code == 200:
                dag = response.json()
                parsed = _as_time(dag.get("last_parsed_time"))
                if parsed is not None and parsed >= since:
                    if dag.get("has_import_errors"):
                        logger.error("DAG %s could not be imported by the scheduler", dag_id)
                        raise AirflowAPIError("The workflow could not be loaded", status_code=502)
                    return dag
            elif response.status_code != 404:
                logger.error("Unexpected %s while waiting for DAG %s to be read", response.status_code, dag_id)
                raise AirflowAPIError("Airflow request failed", status_code=502)

            if file and await self._failed_to_import(file, since):
                logger.error("DAG %s could not be imported by the scheduler", dag_id)
                raise AirflowAPIError("The workflow could not be loaded", status_code=502)
            if asyncio.get_running_loop().time() + interval >= deadline:
                logger.error("DAG %s was not read again within %ss", dag_id, timeout)
                raise AirflowAPIError("The workflow was not loaded in time", status_code=504)
            await asyncio.sleep(interval)

    async def _failed_to_import(self, file: str, since: datetime) -> bool:
        """Whether Airflow recorded an import error for `file` after `since`.

        The error's text is never read: it quotes the file's source and paths.
        """
        response = await self._request("GET", "/importErrors", params={"filename_pattern": file})
        if response.status_code >= 400:
            logger.warning("Airflow answered %s listing import errors", response.status_code)
            return False
        for error in response.json().get("import_errors", []):
            # The pattern is a loose match; only the file itself counts.
            raised = _as_time(error.get("timestamp"))
            if error.get("filename") == file and raised is not None and raised >= since:
                return True
        return False

    async def trigger_dag_run(
        self, dag_id: str, *, conf: dict | None = None, run_id: str | None = None
    ) -> dict:
        """Start a run immediately.

        `logical_date` is a required field of the v2 request body. Sending it as null is what
        marks the run as triggered rather than tied to a scheduling interval.
        """
        payload: dict[str, Any] = {"logical_date": None}
        if conf is not None:
            payload["conf"] = conf
        if run_id is not None:
            payload["dag_run_id"] = run_id
        return await self._json("POST", f"/dags/{dag_id}/dagRuns", json=payload)

    async def get_dag_run(self, dag_id: str, dag_run_id: str) -> dict:
        """Fetch one run."""
        return await self._json("GET", f"/dags/{dag_id}/dagRuns/{dag_run_id}")

    async def get_dag_runs(self, dag_id: str, *, limit: int = 10) -> list[dict]:
        """Fetch recent runs, most recent first."""
        payload = await self._json(
            "GET",
            f"/dags/{dag_id}/dagRuns",
            params={"limit": limit, "order_by": "-logical_date"},
        )
        return payload.get("dag_runs", [])

    async def wait_for_dag_run(
        self,
        dag_id: str,
        dag_run_id: str,
        *,
        timeout: float = RUN_COMPLETION_TIMEOUT,
        interval: float = RUN_COMPLETION_INTERVAL,
    ) -> str:
        """Watch a run until it finishes or the wait runs out, returning the state reached."""
        deadline = asyncio.get_running_loop().time() + timeout
        state = "queued"
        while True:
            run = await self.get_dag_run(dag_id, dag_run_id)
            state = run.get("state", state)
            if state in TERMINAL_RUN_STATES:
                return state
            if asyncio.get_running_loop().time() + interval >= deadline:
                return state
            await asyncio.sleep(interval)

    async def get_task_instances(self, dag_id: str, dag_run_id: str) -> list[dict]:
        """Fetch the task instances of a run."""
        payload = await self._json(
            "GET", f"/dags/{dag_id}/dagRuns/{dag_run_id}/taskInstances"
        )
        return payload.get("task_instances", [])

    async def get_task_xcom_entries(
        self, dag_id: str, dag_run_id: str, task_id: str
    ) -> list[dict]:
        """Fetch a task's XCom entries with their values.

        The collection endpoint returns keys without values, so each entry is fetched
        individually. A task that pushed nothing has no XComs, which is not an error.
        """
        base = f"/dags/{dag_id}/dagRuns/{dag_run_id}/taskInstances/{task_id}/xcomEntries"

        response = await self._request("GET", base)
        if response.status_code == 404:
            return []
        if response.status_code >= 400:
            logger.error("Airflow answered %s listing XComs", response.status_code)
            raise AirflowAPIError("Airflow request failed", status_code=502)

        entries = []
        for entry in response.json().get("xcom_entries", []):
            key = entry.get("key")
            value = None
            if key:
                detail = await self._request("GET", f"{base}/{key}")
                if detail.status_code == 200:
                    value = detail.json().get("value")
                else:
                    logger.warning(
                        "Could not read XCom %s (%s)", key, detail.status_code
                    )
            entries.append({**entry, "value": value})
        return entries


def _as_time(value: Any) -> datetime | None:
    """An ISO-8601 timestamp from Airflow as an aware datetime, or None if there is none."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def build_client(settings) -> AirflowClient:
    """Build a client from resolved settings."""
    return AirflowClient(
        api_base=settings.airflow_api_base,
        token_url=settings.airflow_token_url,
        username=settings.airflow_username,
        password=settings.airflow_password,
    )
