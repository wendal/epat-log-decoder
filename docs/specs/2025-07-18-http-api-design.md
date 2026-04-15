# EPAT HTTP API Design Spec

## Overview

Add an HTTP API server to epat-log-decoder that accepts diagnostic log files
(rawlog.bin + comdb.txt) via REST endpoints and returns decoded results
(CSV, SigLog text, PCAP) using EPAT GUI automation.

## Architecture

```
                      FastAPI (port 8590)
                            │
  POST /tasks ──────► TaskManager ──────► Queue
  GET /tasks/{id}          │                │
  GET /tasks/{id}/result   │         Worker Thread
  DELETE /tasks/{id}       │                │
                           │         EpatController
                           │         (one at a time)
                           │                │
                      Task Store ◄──── Results (zip)
                    (in-memory dict)
```

### Components

1. **FastAPI App** (`epat_decoder/server.py`)
   - Handles HTTP requests
   - Validates uploaded zip contents
   - Returns task status and results

2. **TaskManager** (`epat_decoder/task_manager.py`)
   - In-memory task store (dict of Task objects)
   - FIFO queue (`queue.Queue`)
   - Single background worker thread
   - Periodic cleanup of expired tasks

3. **Worker Thread**
   - Pulls tasks from queue one at a time
   - Extracts uploaded zip to temp directory
   - Calls existing `EpatController` for automation
   - Packages results into output zip
   - Updates task status

## API Endpoints

### POST /tasks

Upload a zip file containing `rawlog.bin` (or any `.bin`) and `comdb.txt`.

**Request:**
- Content-Type: multipart/form-data
- Form field `file`: zip file (max 100MB)
- Query params:
  - `outputs`: comma-separated list of desired outputs (default: `csv,siglog,pcap`)
    - `csv` — UniLog CSV export
    - `siglog` — SigLog text export
    - `pcap` — PCAP protocol capture export

**Response (202 Accepted):**
```json
{
  "task_id": "abc123",
  "status": "pending",
  "created_at": "2025-01-01T00:00:00Z",
  "outputs": ["csv", "siglog", "pcap"]
}
```

**Errors:**
- 400: Invalid zip (missing bin or comdb.txt)
- 400: Invalid output format
- 413: File too large

### GET /tasks/{task_id}

**Response (200):**
```json
{
  "task_id": "abc123",
  "status": "pending|processing|done|failed",
  "created_at": "2025-01-01T00:00:00Z",
  "outputs": ["csv", "siglog", "pcap"],
  "error": null,
  "progress": "Importing log file..."
}
```

**Errors:**
- 404: Task not found

### GET /tasks/{task_id}/result

Download the result zip file. Only available when status is `done`.

**Response (200):**
- Content-Type: application/zip
- Body: zip file containing requested outputs

The result zip structure:
```
result.zip
├── unilog.csv       (if csv requested)
├── siglog.txt       (if siglog requested)
└── capture.pcap     (if pcap requested)
```

**Errors:**
- 404: Task not found
- 409: Task not yet complete or failed

### DELETE /tasks/{task_id}

Delete task and clean up temp files.

**Response (204):** No content

### GET /health

Health check endpoint.

**Response (200):**
```json
{
  "status": "ok",
  "queue_size": 0,
  "current_task": null
}
```

## Task Lifecycle

```
pending → processing → done
                    ↘ failed
```

- **pending**: In queue, waiting for worker
- **processing**: Worker is actively processing (EPAT running)
- **done**: Results available for download
- **failed**: Error occurred, `error` field has details

## Configuration

- **Port**: 8590 (configurable via `--port`)
- **Result retention**: 1 hour (configurable via `--cleanup-hours`)
- **Max upload size**: 100MB
- **EPAT directory**: auto-detected or `--epat-dir`
- **No authentication** (internal/local network use)

## CLI Integration

```bash
# Start the API server
epat-decode serve [--port 8590] [--epat-dir PATH] [--cleanup-hours 1]
```

Added as a new `serve` subcommand alongside existing `decode` and `convert`.

## Dependencies

Add to pyproject.toml:
```toml
[project.optional-dependencies]
server = ["fastapi>=0.100", "uvicorn[standard]>=0.20", "python-multipart>=0.0.6"]
```

## Error Handling

- EPAT start failure → task marked `failed` with error message
- EPAT timeout (>120s per operation) → kill EPAT, mark `failed`
- Worker crash → task marked `failed`, worker thread restarts
- Invalid zip contents → 400 error at upload time

## File Management

- Upload zips stored in system temp dir under `epat-tasks/{task_id}/input/`
- Results stored under `epat-tasks/{task_id}/output/`
- Cleanup thread runs every 10 minutes, removes tasks older than retention period
- `DELETE /tasks/{id}` immediately removes files

## Security Notes

- No authentication (designed for local/internal use)
- File size limit prevents disk exhaustion
- Temp directory cleanup prevents accumulation
- Only zip files accepted, contents validated before processing
