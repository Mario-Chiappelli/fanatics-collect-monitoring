"""Shared configuration and validation."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class StrictConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class JobConfig(StrictConfig):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,79}$")
    type: str
    enabled: bool = True


def read_config(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Job configuration must be a YAML mapping")  # noqa: TRY004 - invalid file contents
    return value
