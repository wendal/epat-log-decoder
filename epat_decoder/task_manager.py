"""Task manager for async EPAT processing jobs.

Manages a FIFO queue of decode tasks with a single background worker thread
that processes them sequentially (EPAT is a single-instance GUI).
"""

import logging
import os
import queue
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

VALID_OUTPUTS = {"csv", "siglog", "pcap"}


class TaskStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


@dataclass
class Task:
    task_id: str
    status: TaskStatus = TaskStatus.PENDING
    outputs: list[str] = field(default_factory=lambda: ["csv", "siglog", "pcap"])
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    error: Optional[str] = None
    progress: Optional[str] = None
    input_dir: Optional[str] = None
    output_dir: Optional[str] = None
    result_zip: Optional[str] = None
    bin_filename: Optional[str] = None
    comdb_filename: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "status": self.status.value,
            "outputs": self.outputs,
            "created_at": self.created_at.isoformat(),
            "error": self.error,
            "progress": self.progress,
        }


class TaskManager:
    """Manages decode tasks with a single-threaded EPAT worker."""

    def __init__(self, epat_dir: str, cleanup_hours: float = 1.0):
        self._epat_dir = epat_dir
        self._cleanup_hours = cleanup_hours
        self._tasks: dict[str, Task] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._base_dir = Path(tempfile.gettempdir()) / "epat-tasks"
        self._base_dir.mkdir(exist_ok=True)
        self._running = False
        self._worker_thread: Optional[threading.Thread] = None
        self._cleanup_thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Start the worker and cleanup threads."""
        self._running = True
        self._worker_thread = threading.Thread(
            target=self._worker_loop, name="epat-worker", daemon=True
        )
        self._worker_thread.start()
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop, name="epat-cleanup", daemon=True
        )
        self._cleanup_thread.start()
        logger.info("TaskManager started (epat_dir=%s)", self._epat_dir)

    def stop(self) -> None:
        """Stop worker and cleanup threads."""
        self._running = False
        # Unblock the worker if it's waiting on the queue
        self._queue.put("")
        if self._worker_thread:
            self._worker_thread.join(timeout=5)
        if self._cleanup_thread:
            self._cleanup_thread.join(timeout=5)
        logger.info("TaskManager stopped")

    def submit_task(
        self, zip_data: bytes, outputs: list[str]
    ) -> Task:
        """Validate and enqueue a new task from uploaded zip data.

        Args:
            zip_data: Raw bytes of the uploaded zip file.
            outputs: List of desired output formats.

        Returns:
            The created Task object.

        Raises:
            ValueError: If zip contents are invalid or outputs unrecognized.
        """
        # Validate outputs
        invalid = set(outputs) - VALID_OUTPUTS
        if invalid:
            raise ValueError(f"Invalid output format(s): {', '.join(invalid)}")
        if not outputs:
            raise ValueError("At least one output format required")

        task_id = uuid.uuid4().hex[:12]
        task_dir = self._base_dir / task_id
        input_dir = task_dir / "input"
        output_dir = task_dir / "output"
        input_dir.mkdir(parents=True)
        output_dir.mkdir(parents=True)

        # Save and extract zip
        zip_path = task_dir / "upload.zip"
        zip_path.write_bytes(zip_data)

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(input_dir)
        except zipfile.BadZipFile:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise ValueError("Uploaded file is not a valid zip archive")

        # Find bin and comdb files (may be in subdirectories)
        bin_file = None
        comdb_file = None
        for f in input_dir.rglob("*"):
            if f.is_file():
                name_lower = f.name.lower()
                if name_lower.endswith(".bin") and bin_file is None:
                    bin_file = f
                elif name_lower == "comdb.txt" and comdb_file is None:
                    comdb_file = f

        if bin_file is None:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise ValueError("Zip must contain a .bin file (e.g., rawlog.bin)")
        if comdb_file is None:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise ValueError("Zip must contain comdb.txt")

        task = Task(
            task_id=task_id,
            outputs=outputs,
            input_dir=str(input_dir),
            output_dir=str(output_dir),
            bin_filename=str(bin_file),
            comdb_filename=str(comdb_file),
        )

        with self._lock:
            self._tasks[task_id] = task

        self._queue.put(task_id)
        logger.info("Task %s enqueued (outputs=%s)", task_id, outputs)
        return task

    def get_task(self, task_id: str) -> Optional[Task]:
        with self._lock:
            return self._tasks.get(task_id)

    def delete_task(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.pop(task_id, None)
        if task is None:
            return False
        # Clean up files
        task_dir = self._base_dir / task_id
        shutil.rmtree(task_dir, ignore_errors=True)
        logger.info("Task %s deleted", task_id)
        return True

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    @property
    def current_task_id(self) -> Optional[str]:
        with self._lock:
            for t in self._tasks.values():
                if t.status == TaskStatus.PROCESSING:
                    return t.task_id
        return None

    def _worker_loop(self) -> None:
        """Process tasks from the queue one at a time."""
        while self._running:
            try:
                task_id = self._queue.get(timeout=2)
            except queue.Empty:
                continue

            if not task_id:  # Poison pill for shutdown
                break

            task = self.get_task(task_id)
            if task is None:
                continue

            try:
                self._process_task(task)
            except Exception as e:
                logger.exception("Task %s failed: %s", task_id, e)
                task.status = TaskStatus.FAILED
                task.error = str(e)
                task.progress = None

    def _process_task(self, task: Task) -> None:
        """Run EPAT automation to produce requested outputs."""
        from .epat_automation import EpatController, EpatError

        task.status = TaskStatus.PROCESSING
        task.progress = "Starting EPAT..."
        logger.info("Processing task %s", task.task_id)

        output_dir = Path(task.output_dir)
        controller = EpatController(self._epat_dir)

        try:
            # Set comdb
            task.progress = "Setting comdb database..."
            controller.set_comdb(task.comdb_filename)

            # Start EPAT
            task.progress = "Starting EPAT..."
            controller.start_or_attach()

            # Import bin file
            task.progress = "Importing log file..."
            controller.import_file(task.bin_filename)
            time.sleep(3)  # Let UniLogViewer fully populate

            # Export CSV
            if "csv" in task.outputs:
                task.progress = "Exporting CSV..."
                csv_path = str(output_dir / "unilog.csv")
                controller.save_csv_via_menu(csv_path)
                logger.info("Task %s: CSV exported", task.task_id)

            # Export SigLog text
            if "siglog" in task.outputs:
                task.progress = "Exporting SigLog text..."
                siglog_path = str(output_dir / "siglog.txt")
                controller.save_siglog_text(siglog_path)
                logger.info("Task %s: SigLog exported", task.task_id)

            # Export PCAP
            if "pcap" in task.outputs:
                task.progress = "Exporting PCAP..."
                pcap_path = str(output_dir / "capture.pcap")
                result = controller.save_pcap(pcap_path)
                if result:
                    logger.info("Task %s: PCAP exported", task.task_id)
                else:
                    logger.warning(
                        "Task %s: No SN Trace data for PCAP export", task.task_id
                    )

        finally:
            task.progress = "Closing EPAT..."
            try:
                controller.close()
            except Exception:
                logger.warning("Task %s: failed to close EPAT", task.task_id)

        # Package results into zip
        task.progress = "Packaging results..."
        result_zip = self._base_dir / task.task_id / "result.zip"
        with zipfile.ZipFile(result_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in output_dir.iterdir():
                if f.is_file():
                    zf.write(f, f.name)

        task.result_zip = str(result_zip)
        task.status = TaskStatus.DONE
        task.progress = None
        logger.info("Task %s completed", task.task_id)

    def _cleanup_loop(self) -> None:
        """Periodically remove expired tasks."""
        while self._running:
            time.sleep(600)  # Check every 10 minutes
            if not self._running:
                break
            self._cleanup_expired()

    def _cleanup_expired(self) -> None:
        """Remove tasks older than cleanup_hours."""
        cutoff = time.time() - (self._cleanup_hours * 3600)
        to_delete = []

        with self._lock:
            for tid, task in self._tasks.items():
                if task.status in (TaskStatus.DONE, TaskStatus.FAILED):
                    if task.created_at.timestamp() < cutoff:
                        to_delete.append(tid)

        for tid in to_delete:
            self.delete_task(tid)
            logger.info("Cleaned up expired task %s", tid)
