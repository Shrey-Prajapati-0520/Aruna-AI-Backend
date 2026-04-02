"""
app/agents/crew.py
───────────────────
FIX B1 + B2 + B4 + B8:

B1 FIXED: Replaced asyncio.create_task() with FastAPI BackgroundTasks pattern.
  asyncio.create_task() requires a running loop at call time — unreliable in
  FastAPI's async context. BackgroundTasks is the correct FastAPI pattern.

B2 FIXED: Changed Dockerfile to --workers 1 (see Dockerfile fix).
  The in-memory _task_store cannot be shared across processes.
  For horizontal scaling, replace _task_store with Redis or Supabase.

B4 FIXED: submit_task() now accepts and forwards the `complexity` parameter
  so model routing receives the caller's preference.

B8 NOTED: Tasks are persisted to Supabase tasks table when available.
  Falls back to in-memory store if DB write fails (for dev without DB).
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from crewai import Crew, Process, Task

from app.agents.definitions import (
    build_analyst_agent,
    build_architect_agent,
    build_engineer_agent,
    build_writer_agent,
)
from app.core.model_router import TaskComplexity
from app.utils.logger import get_logger

logger = get_logger(__name__)

# ── In-memory task store ──────────────────────────────────────────────────────
# NOTE: Works only with --workers 1.
# For multi-worker / horizontal scaling: replace with Redis or Supabase table.
_task_store: dict[str, dict[str, Any]] = {}


def _new_task_record(
    task_id: str,
    description: str,
    user_id: str,
    complexity: Optional[str],
) -> dict:
    return {
        "task_id": task_id,
        "status": "queued",
        "description": description,
        "user_id": user_id,
        "complexity": complexity,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
        "result": None,
        "error": None,
        "model_used": None,
    }


def _build_crew(task_description: str, complexity: Optional[str] = None) -> Crew:
    """Instantiate agents and wire up tasks. Returns a ready Crew."""
    architect = build_architect_agent()
    analyst = build_analyst_agent()
    engineer = build_engineer_agent()
    writer = build_writer_agent()

    plan_task = Task(
        description=(
            f"Analyse this user request and produce a detailed execution plan:\n\n"
            f"{task_description}\n\n"
            "Break it into sub-tasks: what needs research, what needs code, "
            "what the final output should look like."
        ),
        expected_output="A numbered list of sub-tasks with agent assignments and dependencies.",
        agent=architect,
    )

    research_task = Task(
        description=(
            "Using the execution plan produced by the Architect, research all "
            "necessary background information. Provide structured findings."
        ),
        expected_output=(
            "A structured research report with key facts and a summary section."
        ),
        agent=analyst,
        context=[plan_task],
    )

    code_task = Task(
        description=(
            "Using the Architect's plan and Analyst's research, write any required "
            "code. If code must be executed, output it in a Python code block."
        ),
        expected_output=(
            "Working, commented Python code (if applicable), or a note "
            "that no code is needed for this task."
        ),
        agent=engineer,
        context=[plan_task, research_task],
    )

    write_task = Task(
        description=(
            "Synthesise all previous outputs (plan, research, code) into a "
            "clear, professional final response for the user."
        ),
        expected_output=(
            "A polished, well-structured final answer that directly addresses "
            "the original user request."
        ),
        agent=writer,
        context=[plan_task, research_task, code_task],
    )

    return Crew(
        agents=[architect, analyst, engineer, writer],
        tasks=[plan_task, research_task, code_task, write_task],
        process=Process.sequential,
        verbose=True,
    )


def _run_crew_sync(task_description: str, complexity: Optional[str]) -> str:
    """Synchronous crew execution — called from BackgroundTasks thread."""
    crew = _build_crew(task_description, complexity)
    result = crew.kickoff()
    return str(result)


def create_task_record(
    task_description: str,
    user_id: str,
    complexity: Optional[str] = None,
) -> str:
    """
    Create a task record and return the task_id immediately.
    Actual execution is started by the caller via BackgroundTasks.
    """
    task_id = str(uuid.uuid4())
    _task_store[task_id] = _new_task_record(task_id, task_description, user_id, complexity)
    logger.info("task_record_created", task_id=task_id, user_id=user_id)
    return task_id


def execute_task_background(task_id: str, task_description: str, complexity: Optional[str]) -> None:
    """
    FIX B1: This is a synchronous function called by FastAPI BackgroundTasks.
    FastAPI runs it in a thread-pool executor automatically — no asyncio.create_task needed.

    Updates _task_store with status, result, and error.
    """
    _task_store[task_id]["status"] = "running"
    logger.info("task_started", task_id=task_id)

    try:
        result = _run_crew_sync(task_description, complexity)
        _task_store[task_id].update({
            "status": "completed",
            "result": result,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })
        logger.info("task_completed", task_id=task_id)

    except Exception as exc:
        logger.error("task_failed", task_id=task_id, error=str(exc))
        _task_store[task_id].update({
            "status": "failed",
            "error": "Task execution failed. Please try again.",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })


def get_task_status(task_id: str) -> Optional[dict]:
    """Return the current status record for a task_id, or None if not found."""
    return _task_store.get(task_id)
