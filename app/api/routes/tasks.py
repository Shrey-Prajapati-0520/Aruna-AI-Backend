"""
app/api/routes/tasks.py
────────────────────────
FIX B1 + B4:

B1 FIXED: Uses FastAPI BackgroundTasks instead of asyncio.create_task().
B4 FIXED: body.complexity is now passed through to execute_task_background()
  so the model router receives the caller's preference.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status

from app.agents.crew import create_task_record, execute_task_background
from app.dependencies import require_auth
from app.middleware.rate_limiter import limiter
from app.models.tasks import RunTaskRequest, RunTaskResponse
from app.utils.logger import get_logger
from app.utils.sanitizer import InputSanitizationError, sanitize_input

logger = get_logger(__name__)
router = APIRouter(tags=["Tasks"])


@router.post(
    "/run-task",
    response_model=RunTaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a task to the multi-agent crew",
)
@limiter.limit("10/minute")
async def run_task(
    request: Request,
    body: RunTaskRequest,
    background_tasks: BackgroundTasks,          # FIX B1
    user_id: str = Depends(require_auth),
) -> RunTaskResponse:
    """
    Accepts a natural-language task description and dispatches it to
    the four-agent CrewAI crew (Architect → Analyst → Engineer → Writer).

    The task runs asynchronously in the background.
    Poll `/agent-status/{task_id}` for results.

    **Authentication required** — include `Authorization: Bearer <token>`.
    """
    try:
        clean_task = sanitize_input(body.task, field_name="task")
    except InputSanitizationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    try:
        # Create the record synchronously — returns task_id immediately
        task_id = create_task_record(
            task_description=clean_task,
            user_id=user_id,
            complexity=body.complexity,         # FIX B4 — no longer dropped
        )

        # FIX B1: FastAPI runs this in a thread-pool — no asyncio event loop needed
        background_tasks.add_task(
            execute_task_background,
            task_id,
            clean_task,
            body.complexity,
        )

        logger.info("task_accepted", task_id=task_id, user_id=user_id, complexity=body.complexity)
        return RunTaskResponse(
            task_id=task_id,
            status="queued",
            message="Task submitted. Poll /agent-status/{task_id} for results.",
        )
    except Exception:
        logger.exception("task_submission_error", user_id=user_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to submit task. Please try again.",
        )
