"""Database connections: kept out of the workflow, and kept apart per user.

A `Create connection` task carries a host and a login and password. Written into the generated DAG
those would sit in plain text on disk, and stored with the workflow they would be shown to everyone
who can open it. So the API takes them out before the workflow is compiled and stores them where
Airflow keeps connections - encrypted, and shown masked wherever they are read back. The task that
remains carries only the connection's name; at run time it checks the connection exists.

A connection's id in Airflow is made from the user's id and the name the workflow chose, so every
user has their own set of names. Airflow's connection store is shared by everything that runs, and
without that a workflow could name - and use - a connection somebody else created, or one the
operator configured for something else.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from api.utils.db_hosts import DatabaseHostPolicy, HostRefused
from api.utils.task_catalog import normalise

COMPONENT = ("loading", "postgres", "create_connection")

# The connection's name as the workflow gives it. Plain, because it becomes part of an id.
NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# What the editor collects for this component that the API consumes, by the name each field has
# once the compiler has turned its label into a parameter name. Only `conn_id` reaches the task.
CONSUMED_FIELDS = {
    "create_connection": frozenset({"conn_type", "host", "schema", "login", "password", "port"}),
}

CONNECTION_TYPE = "postgres"


class ConnectionRejected(ValueError):
    """The connection described in a workflow is not acceptable, and why."""


@dataclass(frozen=True)
class ConnectionSpec:
    connection_id: str
    host: str
    port: int
    schema: str
    login: str = field(repr=False)
    password: str = field(repr=False)


def scoped_connection_id(user_id: str, name: str) -> str:
    """Airflow's id for the connection `name` of user `user_id`."""
    if not NAME.fullmatch(name or ""):
        raise ConnectionRejected("Connection name may only use letters, digits, '-' and '_'")
    return f"user_{user_id.replace('-', '_')}__{name}"


def _is_connection_task(task: dict) -> bool:
    return (
        normalise(task.get("type")),
        normalise(task.get("subtype")),
        normalise(task.get("content")),
    ) == COMPONENT


def _values(task: dict) -> dict[str, str]:
    values = {}
    for item in task.get("config") or []:
        value = item.get("value")
        values[normalise(item.get("name")) or ""] = "" if value is None else str(value).strip()
    return values


def prepare(
    workflow: dict, user_id: str, policy: DatabaseHostPolicy
) -> tuple[dict, list[ConnectionSpec]]:
    """Take the connections out of a workflow.

    Returns the workflow without their details, and the connections to store. Nothing is stored
    here. A connection task whose details are all blank describes nothing to store: a workflow can
    be compiled as a template and filled in later, so that is accepted, and the task will say at run
    time that its connection does not exist. A partly filled one is refused.
    """
    redacted = copy.deepcopy(workflow)
    specs: list[ConnectionSpec] = []

    for task in redacted.get("tasks", []):
        if not _is_connection_task(task):
            continue

        values = _values(task)
        name = values.get("conn_id", "")
        connection_id = scoped_connection_id(user_id, name)

        details = {key: values.get(key, "") for key in ("host", "schema", "login", "password")}
        if any(details.values()):
            missing = [key for key, value in details.items() if not value]
            if missing:
                raise ConnectionRejected(
                    f"Connection '{name}' is incomplete: {', '.join(missing)} must be filled in"
                )
            if (values.get("conn_type") or CONNECTION_TYPE) != CONNECTION_TYPE:
                raise ConnectionRejected("Only PostgreSQL connections are supported")
            try:
                port = int(values.get("port") or 5432)
            except ValueError:
                raise ConnectionRejected("Port must be a number") from None
            if not 1 <= port <= 65535:
                raise ConnectionRejected("Port must be between 1 and 65535")
            try:
                policy.check(details["host"])
            except HostRefused as exc:
                raise ConnectionRejected(str(exc)) from exc
            specs.append(
                ConnectionSpec(
                    connection_id=connection_id,
                    host=details["host"],
                    port=port,
                    schema=details["schema"],
                    login=details["login"],
                    password=details["password"],
                )
            )

        task["config"] = [
            item
            for item in task.get("config") or []
            if normalise(item.get("name")) not in CONSUMED_FIELDS["create_connection"]
        ]

    return redacted, specs
