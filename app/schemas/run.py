#app/schemas/run.py

from datetime import datetime
from pydantic import BaseModel
from typing import Literal, Optional

RunStatus = Literal["pending", "running", "completed", "failed"]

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
    status: Optional[RunStatus] = None
    score: Optional[float] = None
    model_name: Optional[str] = None
    prompt: Optional[str] = None
    model_output: Optional[str] = None
    failure_reason: Optional[str] = None







    
