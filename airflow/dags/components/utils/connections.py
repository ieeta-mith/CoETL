"""The ids Airflow stores a user's database connections under.

Airflow keeps every connection in one store shared by everything that runs. A user's connection is
stored under an id made from their own id and the name their workflow chose, and a task only ever
looks up that scoped id - so the names a workflow uses are its owner's, and a workflow cannot name
a connection somebody else created or one the operator configured for something else.

The API builds the same id when it stores a connection, with the same rule; a test holds the two
together.
"""

from __future__ import annotations

import re

NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
USER_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def scoped_connection_id(user_id: str | None, name: str) -> str:
    """Airflow's id for the connection `name` of user `user_id`."""
    if not user_id or not USER_ID.fullmatch(user_id):
        raise ValueError("A database connection belongs to a user, and none was given")
    if not NAME.fullmatch(name or ""):
        raise ValueError("Connection name may only use letters, digits, '-' and '_'")
    return f"user_{user_id.replace('-', '_')}__{name}"
