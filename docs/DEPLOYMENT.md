# Deployment Guide

## Prerequisites

- **Windows 10/11** (x64) — EPAT only runs on Windows
- **Python 3.10+** (64-bit recommended)
- **EPAT** installed (e.g., `D:\tools\EPAT_V1.3.291.627`)
- **Screen resolution** 1920×1080 or higher (for GUI automation)
- **No screen lock** — EPAT automation requires an active desktop session

## Installation

```bash
git clone https://github.com/<owner>/epat-log-decoder.git
cd epat-log-decoder
pip install -e ".[server]"
```

This installs all dependencies: `fastapi`, `uvicorn`, `python-multipart`,
`pywin32`, `pyautogui`.

## Quick Start

```bash
# Start the HTTP API server
epat-decode serve --host 0.0.0.0 --port 8590

# Or use the CLI directly
epat-decode convert rawlog.bin -c comdb.txt -o output.csv --siglog siglog.txt --pcap capture.pcap
```

## EPAT Configuration

### First-Time Setup

1. Install EPAT to a known path (e.g., `D:\tools\EPAT_V1.3.291.627`)
2. Launch EPAT manually once to complete initial setup
3. Open **View → Unilog** and **View → SigLog** tabs
4. Close EPAT

The tool automatically manages EPAT configuration, but the initial
manual launch ensures all DLLs and config files are properly initialized.

### Environment Variable

Set `EPAT_DIR` to your EPAT installation path, or pass `--epat-dir`:

```bash
set EPAT_DIR=D:\tools\EPAT_V1.3.291.627
epat-decode serve --port 8590
```

## HTTP API Server

### Starting the Server

```bash
# Default: listen on 0.0.0.0:8590
epat-decode serve

# Custom port and host
epat-decode serve --host 127.0.0.1 --port 9000

# With verbose logging
epat-decode serve --port 8590 -v
```

### API Documentation

Interactive Swagger docs are available at `http://<host>:<port>/docs`
after starting the server.

### Submitting Tasks

```bash
# Create a zip containing rawlog.bin and comdb.txt
zip logs.zip rawlog.bin comdb.txt

# Submit for all outputs (csv + siglog + pcap)
curl -X POST "http://localhost:8590/tasks?outputs=csv,siglog,pcap" \
  -F "file=@logs.zip"
# Returns: {"task_id": "abc123", "status": "pending", ...}

# Check status
curl http://localhost:8590/tasks/abc123
# Returns: {"task_id": "abc123", "status": "done", ...}

# Download results
curl -o result.zip http://localhost:8590/tasks/abc123/result

# Cleanup
curl -X DELETE http://localhost:8590/tasks/abc123
```

### Output Types

| Output | Description | Always available? |
|--------|-------------|-------------------|
| `csv` | UniLog decoded CSV | Yes |
| `siglog` | SigLog signaling text | Yes (may be empty) |
| `pcap` | PCAP protocol capture | Only if SN Trace data exists |

**Note**: PCAP export depends on SN Trace data in the rawlog. If no SN
Trace data is present, the PCAP file will not be included in the result
zip (the task still succeeds).

## Task Processing

Tasks are processed sequentially (one at a time) because EPAT is a
single-instance GUI application. Each task:

1. Starts a fresh EPAT instance (`EPAT.exe -B`)
2. Updates comdb.txt in EPAT config
3. Opens UniLog and SigLog views
4. Imports the rawlog.bin file
5. Waits for import completion (status bar monitoring)
6. Exports requested outputs (CSV, SigLog text, PCAP)
7. Closes EPAT
8. Packages results into a zip

Typical processing time: **30-90 seconds** per task, depending on
rawlog size and number of outputs.

## Troubleshooting

### EPAT Not Found

```
Error: EPAT.exe not found
```

Set `EPAT_DIR` environment variable or pass `--epat-dir` to point to
the EPAT installation directory containing the `Bin/` folder.

### Import Timeout

```
Error: Import timed out
```

The rawlog.bin file may be very large. The default timeout is 120
seconds. Large files (>10MB) may need more time. Check that EPAT is
not showing an error dialog.

### PCAP Always Empty

PCAP export only contains SN Trace data. If your rawlog has no SN
Trace entries (only PS signaling), the PCAP will be empty/missing.
This is expected behavior — EPAT's SigLogger.dll has this limitation.

### Screen Lock / RDP Disconnect

GUI automation requires an active, unlocked desktop session. If using
Remote Desktop:

- Keep the session active (don't disconnect)
- Disable screen lock/screensaver on the server
- Consider using a VNC-based solution instead of RDP (RDP disconnects
  break GUI automation)

### Multiple EPAT Instances

The tool kills any existing EPAT processes before starting a new one.
If you see issues, manually kill EPAT:

```bash
taskkill /F /IM EPAT.exe
```

## Security Notes

- The server listens on `0.0.0.0` by default — restrict with firewall
  rules or `--host 127.0.0.1` for local-only access
- Uploaded files are stored in system temp directory and cleaned up
  after task deletion
- No authentication is built in — use a reverse proxy (nginx, caddy)
  for production deployments with auth requirements
