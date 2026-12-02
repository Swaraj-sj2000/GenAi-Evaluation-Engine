#app/schemas/run.py

from datetime import datetime
from pydantic import BaseModel, ConfigDict, field_validator
from typing import Literal

RunStatus = Literal["pending", "queued", "running", "completed", "failed"]

class RunCreate(BaseModel):
    experiment_id: int
    prompt: str
    model_output: str
    model_name: str

class RunResponse(BaseModel):
    id: int
    experiment_id: int
    prompt: str
    model_output: str
    model_name: str
    status: RunStatus
    score: float | None = None
    correctness: float | None = None
    completeness: float | None = None
    clarity: float | None = None
    reasoning: str | None = None
    failure_reason: str | None = None
    created_at: datetime | None = None

class RunUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_name: str | None = None
    prompt: str | None = None
    model_output: str | None = None

    @field_validator("model_name", "prompt", "model_output")
    @classmethod
    def require_nonempty_text(cls, value):
        if value is None or not value.strip():
            raise ValueError("Run inputs cannot be null or blank")
        return value







    
