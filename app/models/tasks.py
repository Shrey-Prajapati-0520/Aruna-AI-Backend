"""
app/models/tasks.py
────────────────────
Pydantic request/response models for task execution endpoints.
"""

from typing import Literal, Optional

from pydantic import BaseModel, field_validator


class RunTaskRequest(BaseModel):
    task: str
    complexity: Optional[Literal["simple", "medium", "complex"]] = None

    @field_validator("task")
    @classmethod
    def task_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Task description cannot be empty.")
        return v


class RunTaskResponse(BaseModel):
    task_id: str
    status: str
    message: str


class AgentStatusResponse(BaseModel):
    task_id: str
    status: Literal["queued", "running", "completed", "failed"]
    description: Optional[str] = None
    result: Optional[str] = None
    error: Optional[str] = None
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
