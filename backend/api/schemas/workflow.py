"""The shape of a workflow as the editor submits it."""

from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from api.utils.task_catalog import is_known

MAX_TASKS = 100
MAX_FIELDS = 50
MAX_VALUE_LENGTH = 10_000

# A cron expression of five fields, or one of Airflow's presets. Nothing else is a schedule.
_SCHEDULE = re.compile(
    r"^(@(once|hourly|daily|weekly|monthly|yearly|annually)|"
    r"[0-9*/,\-?LW#A-Za-z]+( [0-9*/,\-?LW#A-Za-z]+){4})$"
)


class ConfigField(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    value: str | int | float | bool | None = None
    type: str = Field(default="string", max_length=30)
    options: Optional[list[str]] = Field(default=None, max_length=100)

    @field_validator("value")
    @classmethod
    def limit_value(cls, value):
        if isinstance(value, str) and len(value) > MAX_VALUE_LENGTH:
            raise ValueError(f"A value may be at most {MAX_VALUE_LENGTH} characters")
        return value


class Task(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=100)
    type: str = Field(min_length=1, max_length=100)
    subtype: Optional[str] = Field(default=None, max_length=100)
    config: list[ConfigField] = Field(default_factory=list, max_length=MAX_FIELDS)
    dependencies: list[str] = Field(default_factory=list, max_length=MAX_TASKS)

    @model_validator(mode="after")
    def must_be_a_component_the_editor_offers(self) -> "Task":
        if not is_known(self.type, self.subtype, self.content):
            raise ValueError("Unknown component")
        return self


class WorkflowAirflow(BaseModel):
    dag_id: str = Field(min_length=1, max_length=100)
    schedule: Optional[str] = Field(default=None, max_length=100)
    start_date: Optional[str] = Field(default=None, max_length=40)
    tasks: list[Task] = Field(min_length=1, max_length=MAX_TASKS)

    @field_validator("schedule")
    @classmethod
    def must_be_a_schedule(cls, value: str | None) -> str | None:
        if value is not None and not _SCHEDULE.fullmatch(value.strip()):
            raise ValueError("Schedule must be a cron expression or a preset such as @daily")
        return value
