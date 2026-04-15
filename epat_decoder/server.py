"""FastAPI HTTP server for remote EPAT log decoding.

Provides a REST API to submit decode tasks and retrieve results.
EPAT tasks are processed sequentially via a single worker thread.
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File, Query
from fastapi.responses import FileResponse, JSONResponse

from .task_manager import TaskManager, VALID_OUTPUTS

logger = logging.getLogger(__name__)

# Module-level task manager, set by create_app()
_task_manager: TaskManager | None = None

MAX_UPLOAD_SIZE = 100 * 1024 * 1024  # 100MB


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start/stop the task manager with the app."""
    if _task_manager:
        _task_manager.start()
    yield
    if _task_manager:
        _task_manager.stop()


def create_app(epat_dir: str, cleanup_hours: float = 1.0) -> FastAPI:
    """Create and configure the FastAPI application.

    Args:
        epat_dir: Path to the EPAT Bin directory.
        cleanup_hours: Hours to retain completed task results.
    """
    global _task_manager
    _task_manager = TaskManager(epat_dir, cleanup_hours)

    app = FastAPI(
        title="EPAT Log Decoder API",
        description="Decode EigenComm EPAT diagnostic logs via HTTP",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.get("/health")
    async def health():
        return {
            "status": "ok",
            "queue_size": _task_manager.queue_size,
            "current_task": _task_manager.current_task_id,
        }

    @app.post("/tasks", status_code=202)
    async def create_task(
        file: UploadFile = File(...),
        outputs: str = Query(
            default="csv,siglog,pcap",
            description="Comma-separated output formats: csv, siglog, pcap",
        ),
    ):
        # Parse and validate outputs
        output_list = [o.strip().lower() for o in outputs.split(",") if o.strip()]
        invalid = set(output_list) - VALID_OUTPUTS
        if invalid:
            raise HTTPException(400, f"Invalid output format(s): {', '.join(invalid)}")
        if not output_list:
            raise HTTPException(400, "At least one output format required")

        # Read and validate file size
        data = await file.read()
        if len(data) > MAX_UPLOAD_SIZE:
            raise HTTPException(413, f"File too large (max {MAX_UPLOAD_SIZE // 1024 // 1024}MB)")

        # Submit task
        try:
            task = _task_manager.submit_task(data, output_list)
        except ValueError as e:
            raise HTTPException(400, str(e))

        return task.to_dict()

    @app.get("/tasks/{task_id}")
    async def get_task(task_id: str):
        task = _task_manager.get_task(task_id)
        if task is None:
            raise HTTPException(404, "Task not found")
        return task.to_dict()

    @app.get("/tasks/{task_id}/result")
    async def get_result(task_id: str):
        task = _task_manager.get_task(task_id)
        if task is None:
            raise HTTPException(404, "Task not found")
        if task.status.value != "done":
            raise HTTPException(
                409,
                f"Task is {task.status.value}, not yet complete"
                + (f": {task.error}" if task.error else ""),
            )
        if not task.result_zip or not Path(task.result_zip).exists():
            raise HTTPException(500, "Result file missing")
        return FileResponse(
            task.result_zip,
            media_type="application/zip",
            filename=f"epat-result-{task_id}.zip",
        )

    @app.delete("/tasks/{task_id}", status_code=204)
    async def delete_task(task_id: str):
        if not _task_manager.delete_task(task_id):
            raise HTTPException(404, "Task not found")
        return None

    return app
