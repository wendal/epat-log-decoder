# EPAT Log Decoder

Command-line tool to decode EigenComm/移芯 EPAT diagnostic logs offline.

## Features

- **`decode`** — Decode ULF files directly to CSV using comdb.txt database
- **`convert`** — Full pipeline: rawlog.bin → EPAT → ULF → CSV (Windows, automated)

## Installation

```bash
# Basic (decode only, cross-platform)
pip install -e .

# With EPAT automation support (Windows)
pip install -e ".[automation]"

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

# Reuse running EPAT instance
epat-decode convert rawlog.bin -c comdb.txt -o output.csv --reuse-epat
```

### Options

| Option | Description |
|--------|-------------|
| `-c, --comdb` | Path to comdb.txt log database (required) |
| `-o, --output` | Output CSV path (default: stdout) |
| `-v, --verbose` | Show progress on stderr |
| `--epat-dir` | EPAT installation directory (convert only) |
| `--reuse-epat` | Attach to running EPAT instead of starting new (convert only) |

## How It Works

1. **rawlog.bin** contains compressed diagnostic logs (yrcompress/LZO1X)
2. **EPAT** (closed-source GUI tool) decompresses and converts to ULF format
3. This tool automates EPAT's GUI and grabs the generated ULF from `Bin/uni_data/`
4. The **ULF decoder** parses the binary format and matches records against **comdb.txt**
5. Output is a standard CSV with columns: Index, Debug Level, Hex, Message, ModuleName, etc.

## Requirements

- Python ≥ 3.10
- For `convert`: Windows + EPAT installation + pywin32 + pyautogui
- For `decode`: Any OS, no external dependencies
