# EPAT Log Decoder — Design Specification

## Problem Statement

EigenComm/移芯 EPAT is a closed-source GUI diagnostic tool that decodes proprietary log formats (rawlog.bin) using a text database (comdb.txt). The raw log data can be captured via serial port tools, but cannot be decoded without EPAT. The goal is to build a CLI tool that automates the full pipeline: rawlog.bin → decoded CSV, without manual GUI interaction.

## Key Discoveries (from prior research)

1. **ULF format fully reversed**: 12-byte header, records with 16B PC-time + 4B length + payload + 28B tail + 1B separator. Payload header encodes ownerId, moduleId, subId, payloadLen.
2. **comdb.txt parsing works**: 6375 log definitions matched by base ID (header with low 11 bits masked). 99.8% match rate with EPAT output.
3. **rawlog.bin compression is opaque**: Uses yrcompress (LZO1X variant) with no available source code for decompression. The .a library is ARM-only.
4. **EPAT auto-generates ULF**: During import, EPAT writes `.ulf`, `.lif`, `.tdf` files to `Bin\uni_data\` — no need to use Save menu.
5. **GUI automation is feasible**: Win32 API + pyautogui can handle the EPAT dialog sequence (Data Source → Import → wait for ULF).

## Architecture: Unified CLI with Subcommands

### Subcommands

| Command | Description | Requires EPAT |
|---------|-------------|---------------|
| `convert` | rawlog.bin → EPAT → ULF → CSV (full pipeline) | Yes (Windows) |
| `decode` | ULF → CSV (direct decode) | No (cross-platform) |

### Usage Examples

```bash
# Full pipeline: rawlog.bin → CSV
epat-decode convert rawlog.bin -c comdb.txt -o output.csv

# Decode existing ULF
epat-decode decode input.ulf -c comdb.txt -o output.csv

# Custom EPAT path
epat-decode convert rawlog.bin -c comdb.txt --epat-dir D:\tools\EPAT_V1.3.291.627

# Reuse already-running EPAT instance
epat-decode convert rawlog.bin -c comdb.txt --reuse-epat

# Verbose output for debugging
epat-decode convert rawlog.bin -c comdb.txt -o output.csv -v
```

## Project Structure

```
epat-log-decoder/
├── epat_decoder/
│   ├── __init__.py           # Package version
│   ├── cli.py                # argparse entry point + subcommand routing
│   ├── epat_automation.py    # EPAT GUI automation (Windows-only)
│   ├── ulf_decoder.py        # ULF binary → record list
│   └── comdb_parser.py       # comdb.txt → lookup dict
├── tests/
│   ├── test_ulf_decoder.py
│   ├── test_comdb_parser.py
│   └── test_data/            # Small ULF + comdb fixtures
├── pyproject.toml            # Build config, console_scripts entry
├── README.md
└── LICENSE
```

## Module Design

### cli.py — Entry Point

- Uses `argparse` with subparsers for `convert` and `decode`
- Common arguments: `-c/--comdb` (required), `-o/--output` (required), `-v/--verbose`
- `convert`-specific: `--epat-dir` (path to EPAT installation), `--reuse-epat` (flag)
- EPAT path resolution order:
  1. `--epat-dir` command-line argument
  2. Auto-detect: scan common paths (`D:\tools\EPAT_*`, `C:\Program Files\EPAT*`, current directory)
  3. Error with clear message if not found
- Exit codes: 0 success, 1 input error, 2 EPAT error, 3 decode error

### epat_automation.py — EPAT GUI Automation

Handles the Windows-specific EPAT GUI interaction. All Win32 API calls go through pywin32.

**Class: `EpatController`**

```python
class EpatController:
    def __init__(self, epat_dir: str, reuse: bool = False):
        """Initialize with EPAT installation directory."""

    def start_or_attach(self) -> None:
        """Start EPAT.exe -B or attach to existing instance."""

    def import_file(self, bin_path: str) -> str:
        """Import rawlog.bin, return path to generated ULF."""

    def close(self) -> None:
        """Close EPAT process (if we started it)."""
```

**Import workflow (import_file method):**

1. Record existing files in `Bin\uni_data\` (set of filenames + timestamps)
2. Handle "Select Data Source" dialog:
   - Find dialog by class `#32770`
   - Click "Select From Local Files" radio (control id 1000)
   - Click OK (control id 1)
3. Handle "Import" file dialog:
   - Find dialog by title containing "Import"
   - Set filename via clipboard paste (subprocess `clip` + Ctrl+V)
   - Press Enter
4. Wait for new `.ulf` file in `uni_data\`:
   - Poll every 1 second, timeout after 60 seconds
   - Compare against pre-import file list
   - Verify file size is stable (not still being written)
5. Return path to new ULF file

**Window management:**
- Focus: `keybd_event(VK_MENU)` press/release + `SetForegroundWindow()`
- Dialog detection: `win32gui.FindWindow('#32770', None)` + child enumeration
- Path input: `subprocess.run('clip', input=path)` + `pyautogui.hotkey('ctrl', 'v')`

**Edge cases:**
- EPAT already has a file loaded → close and reopen, or handle additional dialogs
- No "Data Source" dialog on attach (already dismissed) → skip to import
- Multiple ULF files generated → pick the one matching the import timestamp pattern
- EPAT process crashes → detect via process handle, report error

### ulf_decoder.py — ULF Decoder

Refactored from existing `refs/log_decoder.py` with clean API.

```python
class UlfDecoder:
    def __init__(self, comdb: dict):
        """Initialize with parsed comdb lookup dict."""

    def decode_file(self, ulf_path: str) -> list[dict]:
        """Parse ULF file and return list of decoded records."""

    def to_csv(self, records: list[dict], output_path: str) -> None:
        """Write decoded records to CSV."""
```

**Record structure (per ULF record):**
- `timestamp`: PC timestamp from 16-byte header
- `owner_id`, `module_id`, `sub_id`: From payload header
- `name`: Matched log name from comdb
- `message`: Formatted message with parameters
- `raw_payload`: Hex dump (for unmatched records)
- `matched`: Boolean indicating comdb match

**ULF binary format:**
- File header: 12 bytes
- Each record: `[16B pc_time][4B length][payload][28B tail][1B separator]`
- Payload header (first 4 bytes): `(ownerId<<28) | (moduleId<<21) | (subId<<11) | payloadLen`
- Parameters: 4-byte little-endian values at `payload[4:]`

### comdb_parser.py — ComDB Parser

```python
def parse_comdb(path: str) -> dict:
    """Parse comdb.txt and return {base_id: LogDefinition} lookup dict."""
```

- Parses `[EnumVals]` section of comdb.txt
- Each entry maps a hex ID → log name + format string
- Base ID = `id & 0xFFFFF800` (mask off low 11 bits = payloadLen)
- Returns dict keyed by base_id for O(1) lookup

## Error Handling

| Scenario | Behavior |
|----------|----------|
| Input file not found | Exit 1, clear message |
| comdb.txt parse failure | Exit 1, report problematic line |
| EPAT not installed / not found | Exit 2, suggest `--epat-dir` |
| EPAT dialog timeout (60s) | Exit 2, report which dialog step failed |
| EPAT process crash | Exit 2, report crash |
| ULF decode failure | Exit 3, report record offset |
| Partial comdb match | Warning only, decode continues with available matches |

## Dependencies

**Required (all subcommands):**
- Python ≥ 3.10 (for match/case, type hints)

**Windows-only (convert subcommand):**
- pywin32 — Win32 API access
- pyautogui — keyboard/mouse automation
- Pillow — screenshot support (pyautogui dependency)

**No external dependencies for decode subcommand** — pure Python stdlib.

## Testing Strategy

- **Unit tests**: comdb_parser, ulf_decoder with small fixture files
- **Integration test**: Full convert pipeline (requires EPAT, marked as skip-on-CI)
- **Test data**: Extract minimal ULF (few records) and comdb subset from refs/

## Future Extensions (not in v1)

- `epat-decode pcap` — Siglog view → pcap export
- `epat-decode ramdump` — Ram dump analysis with axf/elf files
- `epat-decode live` — Real-time COM port decoding
- `epat-decode batch` — Process multiple bin files
