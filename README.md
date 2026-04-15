# EPAT Log Decoder

Command-line tool to decode EigenComm/移芯 EPAT diagnostic logs offline.

## Features

- **`decode`** — Decode ULF files directly to CSV using comdb.txt database
- **`convert`** — Full pipeline: rawlog.bin → EPAT → CSV + SigLog text + PCAP (Windows, automated)
- **`serve`** — HTTP API server for remote log decoding (submit zip, get results)

## Installation

```bash
# Basic (decode only, cross-platform)
pip install -e .

# With EPAT automation support (Windows)
pip install -e ".[automation]"

# With HTTP API server
pip install -e ".[server]"

# With dev tools
pip install -e ".[dev]"
```

## Usage

### Decode a ULF file

```bash
epat-decode decode input.ulf -c comdb.txt -o output.csv
```

### Convert rawlog.bin via EPAT

```bash
# Auto-detect EPAT installation
epat-decode convert rawlog.bin -c comdb.txt -o output.csv

# Specify EPAT path
epat-decode convert rawlog.bin -c comdb.txt -o output.csv --epat-dir D:\tools\EPAT_V1.3.291.627

# Also export SigLog text and PCAP
epat-decode convert rawlog.bin -c comdb.txt -o output.csv --siglog siglog.txt --pcap capture.pcap
```

### Options

| Option | Description |
|--------|-------------|
| `-c, --comdb` | Path to comdb.txt log database (required) |
| `-o, --output` | Output CSV path (default: input.csv) |
| `--siglog PATH` | Export SigLog signaling text to file (convert only) |
| `--pcap PATH` | Export PCAP protocol capture to file (convert only) |
| `-v, --verbose` | Show progress on stderr |
| `--epat-dir` | EPAT installation directory (convert only) |

## How It Works

1. **rawlog.bin** contains compressed diagnostic logs (yrcompress/LZO1X)
2. **EPAT** (closed-source GUI tool) decompresses and converts to ULF format
3. This tool automates EPAT via WM_COMMAND messages and GUI interaction
4. **CSV export** uses the right-click "Save All As CSV" menu on UniLogViewer
5. **SigLog/PCAP export** uses SigLogger.dll menu commands (WM_COMMAND 32009/32008)
6. Output includes all EPAT-decoded fields with full fidelity

### HTTP API Server

```bash
# Start the server
epat-decode serve --port 8590

# Swagger docs available at http://localhost:8590/docs
```

**API Endpoints:**

| Method | Path | Description |
|--------|------|-------------|
| `POST /tasks` | Upload zip (bin + comdb.txt), returns task_id | Submit decode job |
| `GET /tasks/{id}` | Poll task status (pending/processing/done/failed) | Check progress |
| `GET /tasks/{id}/result` | Download result zip (csv/siglog/pcap) | Get results |
| `DELETE /tasks/{id}` | Delete task and temp files | Cleanup |
| `GET /health` | Server health and queue status | Health check |

**Example:**
```bash
# Submit a task
curl -X POST http://localhost:8590/tasks?outputs=csv,siglog,pcap \
  -F "file=@logs.zip"

# Check status
curl http://localhost:8590/tasks/{task_id}

# Download results
curl -o result.zip http://localhost:8590/tasks/{task_id}/result
```

## Requirements

- Python ≥ 3.10
- For `convert`/`serve`: Windows + EPAT installation + pywin32 + pyautogui
- For `serve`: + fastapi + uvicorn
- For `decode`: Any OS, no external dependencies
