# EPAT Log Decoder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a CLI tool (`epat-decode`) that converts rawlog.bin → CSV via EPAT GUI automation + ULF decoding, or directly decodes ULF files.

**Architecture:** Unified CLI with two subcommands (`convert` and `decode`). The `convert` path automates EPAT's GUI to import rawlog.bin and grab the auto-generated ULF from `Bin\uni_data\`. The `decode` path parses ULF binary format and matches records against comdb.txt. Both produce CSV output.

**Tech Stack:** Python 3.10+, argparse, pywin32, pyautogui, struct, csv. No frameworks.

---

### Task 1: Project Scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `epat_decoder/__init__.py`
- Create: `tests/__init__.py`
- Create: `tests/test_data/.gitkeep`

- [ ] **Step 1: Create pyproject.toml**

```toml
[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.backends._legacy:_Backend"

[project]
name = "epat-log-decoder"
version = "0.1.0"
description = "CLI tool to decode EigenComm EPAT diagnostic logs"
requires-python = ">=3.10"
dependencies = []

[project.optional-dependencies]
automation = ["pywin32>=306", "pyautogui>=0.9"]
dev = ["pytest>=7.0"]

[project.scripts]
epat-decode = "epat_decoder.cli:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
```

- [ ] **Step 2: Create epat_decoder/__init__.py**

```python
"""EPAT Log Decoder — CLI tool for EigenComm diagnostic logs."""

__version__ = "0.1.0"
```

- [ ] **Step 3: Create tests/__init__.py and test_data directory**

```python
# tests/__init__.py — empty
```

Create empty `tests/test_data/.gitkeep`.

- [ ] **Step 4: Install package in dev mode**

Run: `pip install -e ".[dev]" 2>&1 | tail -3`
Expected: Successfully installed epat-log-decoder-0.1.0

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "chore: project scaffolding with pyproject.toml"
```

---

### Task 2: comdb_parser Module + Tests

**Files:**
- Create: `epat_decoder/comdb_parser.py`
- Create: `tests/test_comdb_parser.py`
- Create: `tests/test_data/mini_comdb.txt`

- [ ] **Step 1: Create test fixture tests/test_data/mini_comdb.txt**

```
DbVersion
545200910,100
<end>
BuildInfo
Test comdb for unit tests
<end>
EnumVals
0,0,0,0,PHY_ONLINE,PHY_ICS_MODULE,PhyIcsMeasMainEntrance_0,P_INFO,swLogPrintf("ICS MEAS of euArfcn %d will be started ");
0,2048,0,0,PHY_ONLINE,PHY_ICS_MODULE,PhyIcsMeasMainEntrance_1,P_ERROR,swLogPrintf("Incorrect ICS stage ( %d ) for new euArfcn arranged for ICS MEAS ");
0,25088,0,0,PHY_ONLINE,PHY_ICS_MODULE,PhyCellDetectedStore_0,P_INFO,swLogPrintf("New Cell ( %d , %d ) detected! cellNum = %d ");
268435456,268435456,0,0,PS,ERRC,errcTestLog_0,P_INFO,swLogPrintf("ERRC test value = %d ");
536870912,536870912,0,0,PS,ESM,esmTestLog_0,P_WARNING,swLogPrintf("ESM warning %d ");
<end>
```

This fixture has 5 entries covering:
- base_id=0 (ownerId=0, moduleId=0, subId=0, payloadLen=0)
- base_id=0 with payloadLen=2048 (same base as first, different full_id)
- base_id=24576 (subId=12)
- base_id=268435456 (ownerId=1)
- base_id=536870912 (ownerId=2)

- [ ] **Step 2: Write failing tests for comdb_parser**

Create `tests/test_comdb_parser.py`:

```python
"""Tests for comdb_parser module."""

import pytest
from pathlib import Path

from epat_decoder.comdb_parser import LogDef, parse_comdb

FIXTURE = Path(__file__).parent / "test_data" / "mini_comdb.txt"


def test_parse_comdb_returns_two_dicts():
    exact, base = parse_comdb(FIXTURE)
    assert isinstance(exact, dict)
    assert isinstance(base, dict)


def test_parse_comdb_exact_count():
    exact, _ = parse_comdb(FIXTURE)
    assert len(exact) == 5


def test_parse_comdb_base_dedup():
    """Base dict deduplicates entries with same base_id."""
    _, base = parse_comdb(FIXTURE)
    # IDs 0 and 2048 share base_id=0, so base should have 4 entries
    assert len(base) == 4


def test_logdef_fields():
    exact, _ = parse_comdb(FIXTURE)
    d = exact[0]
    assert isinstance(d, LogDef)
    assert d.owner == "PHY_ONLINE"
    assert d.module == "PHY_ICS_MODULE"
    assert d.sub == "PhyIcsMeasMainEntrance_0"
    assert d.level == "P_INFO"
    assert "euArfcn %d" in d.format_str


def test_exact_lookup_by_full_id():
    exact, _ = parse_comdb(FIXTURE)
    assert 2048 in exact
    assert exact[2048].sub == "PhyIcsMeasMainEntrance_1"


def test_base_lookup_masks_low_11_bits():
    _, base = parse_comdb(FIXTURE)
    # 25088 = 24576 (base) + 512 (low bits)? No — 25088 & ~0x7FF = 24576
    assert 24576 in base
    assert base[24576].sub == "PhyCellDetectedStore_0"


def test_different_owner_ids():
    exact, _ = parse_comdb(FIXTURE)
    assert exact[268435456].owner == "PS"
    assert exact[268435456].module == "ERRC"
    assert exact[536870912].module == "ESM"


def test_parse_comdb_nonexistent_file():
    with pytest.raises(FileNotFoundError):
        parse_comdb(Path("/nonexistent/comdb.txt"))


def test_parse_comdb_empty_file(tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    exact, base = parse_comdb(empty)
    assert len(exact) == 0
    assert len(base) == 0
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_comdb_parser.py -v`
Expected: ERRORS — `ModuleNotFoundError: No module named 'epat_decoder.comdb_parser'`

- [ ] **Step 4: Implement comdb_parser.py**

Create `epat_decoder/comdb_parser.py`:

```python
"""Parse comdb.txt log database into lookup dictionaries."""

from dataclasses import dataclass
from pathlib import Path


@dataclass
class LogDef:
    """A single log definition from comdb.txt."""
    owner: str
    module: str
    sub: str
    level: str
    format_str: str


def parse_comdb(comdb_path: Path | str) -> tuple[dict[int, LogDef], dict[int, LogDef]]:
    """Parse comdb.txt to extract log definitions.

    Args:
        comdb_path: Path to comdb.txt file.

    Returns:
        Tuple of (exact_defs, base_defs):
        - exact_defs: keyed by full ID (including low 11 bits)
        - base_defs: keyed by base ID (low 11 bits masked out).
          First entry wins for duplicate base IDs.
    """
    path = Path(comdb_path)
    content = path.read_text(encoding="utf-8", errors="replace")
    lines = content.split("\n")

    in_enum = False
    exact_defs: dict[int, LogDef] = {}
    base_defs: dict[int, LogDef] = {}

    for line in lines:
        stripped = line.strip()
        if stripped == "EnumVals":
            in_enum = True
            continue
        if stripped == "<end>" and in_enum:
            break
        if not in_enum or not stripped:
            continue

        parts = line.split(",")
        if len(parts) < 8:
            continue

        try:
            full_id = int(parts[1])
        except ValueError:
            continue

        owner = parts[4].strip()
        module = parts[5].strip()
        sub_name = parts[6].strip()
        level = parts[7].strip()
        format_str = ",".join(parts[8:]) if len(parts) > 8 else ""

        log_def = LogDef(
            owner=owner,
            module=module,
            sub=sub_name,
            level=level,
            format_str=format_str,
        )

        exact_defs[full_id] = log_def

        base_id = full_id & ~0x7FF
        if base_id not in base_defs:
            base_defs[base_id] = log_def

    return exact_defs, base_defs
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_comdb_parser.py -v`
Expected: All 9 tests PASS

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "feat: add comdb_parser module with tests"
```

---

### Task 3: ulf_decoder Module + Tests

**Files:**
- Create: `epat_decoder/ulf_decoder.py`
- Create: `tests/test_ulf_decoder.py`
- Create: `tests/conftest.py`

- [ ] **Step 1: Create shared test fixtures in conftest.py**

Create `tests/conftest.py`:

```python
"""Shared test fixtures for epat_decoder tests."""

import struct
import pytest
from pathlib import Path

from epat_decoder.comdb_parser import parse_comdb

MINI_COMDB = Path(__file__).parent / "test_data" / "mini_comdb.txt"


def make_ulf_record(
    year=2026, month=4, day=14, hour=19, minute=37, second=36, ms=172,
    payload_header=0x00000008, args=None, index=1, sfn=100, subframe=5
) -> bytes:
    """Build a single ULF record from components.

    Args:
        payload_header: 4-byte header encoding ownerId/moduleId/subId/payloadLen.
        args: list of uint32 values to include as payload arguments.
    """
    if args is None:
        args = []

    # PC timestamp: 8 x uint16
    time_bytes = struct.pack("<8H", year, month, 1, day, hour, minute, second, ms)

    # Payload: 4-byte header + 4 bytes per arg
    payload = struct.pack("<I", payload_header)
    for arg in args:
        payload += struct.pack("<I", arg)

    # Length field
    length = len(payload)
    length_bytes = struct.pack("<I", length)

    # Trailer: 28 bytes
    #   bytes 0-3: padding (0)
    #   bytes 4-7: index
    #   bytes 8-15: padding (0)
    #   bytes 16-19: ue_time = (sfn << 4) | subframe
    #   bytes 20-27: padding (0)
    ue_time_val = (sfn << 4) | subframe
    trailer = (
        struct.pack("<I", 0)
        + struct.pack("<I", index)
        + b"\x00" * 8
        + struct.pack("<I", ue_time_val)
        + b"\x00" * 8
    )

    separator = b"\x00"

    return time_bytes + length_bytes + payload + trailer + separator


def make_ulf_file(*records) -> bytes:
    """Build a complete ULF file from records.

    Returns bytes with the 12-byte ULF header followed by all records.
    """
    header = b"\x7B\x5A\x02\x00\x01\x00\x00\x00\x00\x00\x00\x00"
    return header + b"".join(records)


@pytest.fixture
def mini_comdb():
    """Return parsed (exact_defs, base_defs) from mini_comdb.txt."""
    return parse_comdb(MINI_COMDB)


@pytest.fixture
def single_record_ulf(tmp_path) -> Path:
    """Create a minimal ULF file with one record that matches comdb id=0."""
    # payload_header: ownerId=0, moduleId=0, subId=0, payloadLen=8
    record = make_ulf_record(
        payload_header=0x00000008,
        args=[42],  # euArfcn = 42
        index=1,
    )
    ulf_path = tmp_path / "single.ulf"
    ulf_path.write_bytes(make_ulf_file(record))
    return ulf_path


@pytest.fixture
def multi_record_ulf(tmp_path) -> Path:
    """Create a ULF file with 3 records, 2 matching comdb, 1 unmatched."""
    # Record 1: matches base_id=0 (PHY_ONLINE/PHY_ICS_MODULE)
    r1 = make_ulf_record(
        payload_header=0x00000008, args=[100], index=1, sfn=50, subframe=3
    )
    # Record 2: matches id=268435456 (PS/ERRC)
    # ownerId=1 → 1<<28 = 0x10000000, moduleId=0, subId=0, payloadLen=8
    r2 = make_ulf_record(
        payload_header=0x10000008, args=[999], index=2, sfn=51, subframe=4
    )
    # Record 3: no match (ownerId=15, moduleId=127, subId=1023, payloadLen=4)
    # header = (15<<28)|(127<<21)|(1023<<11)|4 = 0xFFFFF804
    r3 = make_ulf_record(
        payload_header=0xFFFFF804, args=[], index=3, sfn=52, subframe=5
    )
    ulf_path = tmp_path / "multi.ulf"
    ulf_path.write_bytes(make_ulf_file(r1, r2, r3))
    return ulf_path
```

- [ ] **Step 2: Write failing tests for ulf_decoder**

Create `tests/test_ulf_decoder.py`:

```python
"""Tests for ulf_decoder module."""

import csv
from pathlib import Path

import pytest

from epat_decoder.ulf_decoder import (
    parse_unilog_header,
    format_message,
    parse_ulf_records,
    UlfDecoder,
)


class TestParseUnilogHeader:
    def test_zero_header(self):
        own, mod, sub, plen = parse_unilog_header(0)
        assert (own, mod, sub, plen) == (0, 0, 0, 0)

    def test_known_header(self):
        # ownerId=1, moduleId=0, subId=0, payloadLen=8
        header = (1 << 28) | 8
        own, mod, sub, plen = parse_unilog_header(header)
        assert own == 1
        assert mod == 0
        assert sub == 0
        assert plen == 8

    def test_all_fields(self):
        # ownerId=15, moduleId=127, subId=1023, payloadLen=2047
        header = (15 << 28) | (127 << 21) | (1023 << 11) | 2047
        own, mod, sub, plen = parse_unilog_header(header)
        assert (own, mod, sub, plen) == (15, 127, 1023, 2047)


class TestFormatMessage:
    def test_simple_int_format(self):
        import struct
        # format: "euArfcn %d", payload with header + arg 42
        payload = struct.pack("<II", 0, 42)
        fmt = 'swLogPrintf("ICS MEAS of euArfcn %d will be started ");'
        result = format_message(fmt, payload)
        assert "42" in result

    def test_multiple_args(self):
        import struct
        payload = struct.pack("<IIII", 0, 10, 20, 30)
        fmt = 'swLogPrintf("New Cell ( %d , %d ) detected! cellNum = %d ");'
        result = format_message(fmt, payload)
        assert "10" in result
        assert "20" in result
        assert "30" in result

    def test_hex_format(self):
        import struct
        payload = struct.pack("<II", 0, 0xFF)
        fmt = 'swLogPrintf("value = 0x%x ");'
        result = format_message(fmt, payload)
        assert "ff" in result

    def test_empty_format(self):
        result = format_message("", b"\x00\x00\x00\x00")
        assert result == ""

    def test_short_payload(self):
        result = format_message('swLogPrintf("test %d");', b"\x00\x00")
        assert result == ""


class TestParseUlfRecords:
    def test_single_record(self, single_record_ulf):
        data = single_record_ulf.read_bytes()
        records = parse_ulf_records(data)
        assert len(records) == 1

    def test_record_fields(self, single_record_ulf):
        data = single_record_ulf.read_bytes()
        rec = parse_ulf_records(data)[0]
        assert rec["index"] == 1
        assert "2026" in rec["pc_time"]
        assert rec["sfn"] == 100
        assert rec["ue_time"] == "100.5"
        assert rec["length"] == 8

    def test_multi_records(self, multi_record_ulf):
        data = multi_record_ulf.read_bytes()
        records = parse_ulf_records(data)
        assert len(records) == 3
        assert records[0]["index"] == 1
        assert records[1]["index"] == 2
        assert records[2]["index"] == 3

    def test_empty_ulf(self, tmp_path):
        """ULF with only header and no records."""
        ulf = tmp_path / "empty.ulf"
        ulf.write_bytes(b"\x7B\x5A\x02\x00\x01\x00\x00\x00\x00\x00\x00\x00")
        records = parse_ulf_records(ulf.read_bytes())
        assert len(records) == 0


class TestUlfDecoder:
    def test_decode_file_returns_records(self, mini_comdb, single_record_ulf):
        exact, base = mini_comdb
        decoder = UlfDecoder(exact, base)
        records = decoder.decode_file(single_record_ulf)
        assert len(records) == 1

    def test_matched_record_has_module(self, mini_comdb, single_record_ulf):
        exact, base = mini_comdb
        decoder = UlfDecoder(exact, base)
        rec = decoder.decode_file(single_record_ulf)[0]
        assert rec["ModuleName"] == "PHY_ICS_MODULE"
        assert rec["OwnerName"] == "PHY_ONLINE"
        assert rec["matched"] is True

    def test_unmatched_record(self, mini_comdb, multi_record_ulf):
        exact, base = mini_comdb
        decoder = UlfDecoder(exact, base)
        records = decoder.decode_file(multi_record_ulf)
        # Third record has no comdb match
        assert records[2]["matched"] is False
        assert records[2]["Debug Level"] == "VALUE"

    def test_match_stats(self, mini_comdb, multi_record_ulf):
        exact, base = mini_comdb
        decoder = UlfDecoder(exact, base)
        records = decoder.decode_file(multi_record_ulf)
        matched = sum(1 for r in records if r["matched"])
        assert matched == 2

    def test_to_csv(self, mini_comdb, single_record_ulf, tmp_path):
        exact, base = mini_comdb
        decoder = UlfDecoder(exact, base)
        records = decoder.decode_file(single_record_ulf)
        out = tmp_path / "out.csv"
        decoder.to_csv(records, out)
        assert out.exists()
        with open(out, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        assert len(rows) == 1
        assert rows[0]["ModuleName"] == "PHY_ICS_MODULE"

    def test_csv_columns(self, mini_comdb, single_record_ulf, tmp_path):
        exact, base = mini_comdb
        decoder = UlfDecoder(exact, base)
        records = decoder.decode_file(single_record_ulf)
        out = tmp_path / "out.csv"
        decoder.to_csv(records, out)
        with open(out, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames
        expected = [
            "Index", "Debug Level", "Device", "Hex", "Length",
            "Message", "ModuleName", "OwnerName", "PC Time",
            "SFN", "SubName", "UE Time",
        ]
        assert headers == expected
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_ulf_decoder.py -v`
Expected: ERRORS — `ModuleNotFoundError: No module named 'epat_decoder.ulf_decoder'`

- [ ] **Step 4: Implement ulf_decoder.py**

Create `epat_decoder/ulf_decoder.py`:

```python
"""Decode ULF binary files into structured log records."""

import csv
import re
import struct
from pathlib import Path

from .comdb_parser import LogDef


def parse_unilog_header(val: int) -> tuple[int, int, int, int]:
    """Parse a unilog payload header into component fields.

    Returns:
        (ownerId, moduleId, subId, payloadLen)
    """
    own_id = (val >> 28) & 0xF
    mod_id = (val >> 21) & 0x7F
    sub_id = (val >> 11) & 0x3FF
    payload_len = val & 0x7FF
    return own_id, mod_id, sub_id, payload_len


def format_message(format_str: str, payload: bytes) -> str:
    """Format a log message using the comdb format string and payload args.

    Args are 4-byte little-endian values starting at payload[4:] (after header).
    Returns empty string if format is empty or payload too short.
    """
    if not format_str or len(payload) < 8:
        return ""

    # Strip PLAT_AP/ prefix
    if format_str.startswith("PLAT_AP/"):
        format_str = format_str[8:]

    # Extract template from swLogPrintf wrapper
    match = re.search(r'swLogPrintf\("([^"]+)"', format_str)
    fmt_template = match.group(1) if match else format_str.strip()

    # Extract 4-byte args from payload (skip 4-byte header)
    args_data = payload[4:]
    args = []
    for i in range(0, len(args_data) - 3, 4):
        args.append(struct.unpack("<I", args_data[i : i + 4])[0])

    try:
        result = fmt_template
        arg_idx = 0
        specs = list(re.finditer(r"%([0-9]*)(l{0,2})([duxXscp])", fmt_template))

        for spec_match in specs:
            if arg_idx >= len(args):
                break
            full_spec = spec_match.group(0)
            spec_type = spec_match.group(3)
            arg_val = args[arg_idx]

            if spec_type in "dD":
                if arg_val > 0x7FFFFFFF:
                    arg_val = arg_val - 0x100000000
                replacement = str(arg_val)
            elif spec_type in "uU":
                replacement = str(arg_val)
            elif spec_type == "x":
                replacement = f"{arg_val:x}"
            elif spec_type == "X":
                replacement = f"{arg_val:X}"
            elif spec_type == "p":
                replacement = f"0x{arg_val:08x}"
            elif spec_type == "s":
                replacement = f"<str@{arg_val:x}>"
            elif spec_type == "c":
                replacement = (
                    chr(arg_val & 0xFF) if 32 <= (arg_val & 0xFF) < 127 else "?"
                )
            else:
                replacement = str(arg_val)

            result = result.replace(full_spec, replacement, 1)
            arg_idx += 1

        result = re.sub(r"%e<\w+>", "[struct]", result)
        result = result.replace("\\n", " ").replace("\\r", "").replace("\\t", " ")
        return result.strip()
    except Exception:
        return fmt_template


def parse_ulf_records(ulf_data: bytes) -> list[dict]:
    """Parse all records from raw ULF bytes.

    Returns list of dicts with keys: index, pc_time, ue_time, sfn,
    length, hex, header, payload.
    """
    records = []
    offset = 12  # Skip 12-byte file header

    while offset + 20 < len(ulf_data):
        if ulf_data[offset : offset + 6] == b"Header":
            break

        # PC timestamp: 8 x uint16
        if offset + 16 > len(ulf_data):
            break
        time_data = ulf_data[offset : offset + 16]
        vals = struct.unpack("<8H", time_data)
        year, month, _, day, hour, minute, second, ms = vals
        pc_time = (
            f"{year}/{month:02d}/{day:02d} "
            f"{hour:02d}:{minute:02d}:{second:02d}.{ms:03d}"
        )
        offset += 16

        # Payload length
        if offset + 4 > len(ulf_data):
            break
        length = struct.unpack("<I", ulf_data[offset : offset + 4])[0]
        if length > 100000:
            break
        offset += 4

        # Payload bytes
        if offset + length > len(ulf_data):
            break
        payload = ulf_data[offset : offset + length]
        offset += length

        # Trailer: 28 bytes
        if offset + 28 > len(ulf_data):
            break
        trailer = ulf_data[offset : offset + 28]
        index = struct.unpack("<I", trailer[4:8])[0]
        ue_time_val = struct.unpack("<I", trailer[16:20])[0]
        sfn = (ue_time_val >> 4) & 0x3FF
        subframe = ue_time_val & 0xF
        offset += 28

        # 1-byte separator
        offset += 1

        # Decode payload header
        header = struct.unpack("<I", payload[:4])[0] if len(payload) >= 4 else 0

        # Build hex string (4-byte groups, byte-swapped)
        hex_parts = []
        for i in range(0, len(payload), 4):
            chunk = payload[i : i + 4]
            if len(chunk) == 4:
                hex_parts.append(chunk[::-1].hex().upper())
            else:
                hex_parts.append(chunk.hex().upper())
        hex_str = " ".join(hex_parts)

        records.append(
            {
                "index": index,
                "pc_time": pc_time,
                "ue_time": f"{sfn}.{subframe}",
                "sfn": sfn,
                "length": length,
                "hex": hex_str,
                "header": header,
                "payload": payload,
            }
        )

    return records


CSV_COLUMNS = [
    "Index",
    "Debug Level",
    "Device",
    "Hex",
    "Length",
    "Message",
    "ModuleName",
    "OwnerName",
    "PC Time",
    "SFN",
    "SubName",
    "UE Time",
]


def _lookup(
    exact_defs: dict[int, LogDef],
    base_defs: dict[int, LogDef],
    header: int,
) -> LogDef | None:
    """Look up a log definition by exact ID, then by base ID."""
    if header in exact_defs:
        return exact_defs[header]
    base_id = header & ~0x7FF
    return base_defs.get(base_id)


class UlfDecoder:
    """Decode ULF files using a comdb lookup."""

    def __init__(
        self,
        exact_defs: dict[int, LogDef],
        base_defs: dict[int, LogDef],
    ):
        self._exact = exact_defs
        self._base = base_defs

    def decode_file(self, ulf_path: Path | str) -> list[dict]:
        """Parse and decode a ULF file into a list of record dicts.

        Each dict contains CSV_COLUMNS keys plus a 'matched' bool.
        """
        data = Path(ulf_path).read_bytes()
        raw_records = parse_ulf_records(data)
        results = []

        for rec in raw_records:
            log_def = _lookup(self._exact, self._base, rec["header"])

            if log_def:
                level = log_def.level
                owner = log_def.owner
                module = log_def.module
                sub = log_def.sub
                msg = format_message(log_def.format_str, rec["payload"])
                matched = True
            else:
                level = "VALUE"
                owner = ""
                module = ""
                sub = ""
                msg = ""
                matched = False

            results.append(
                {
                    "Index": rec["index"],
                    "Debug Level": level,
                    "Device": "",
                    "Hex": rec["hex"],
                    "Length": rec["length"],
                    "Message": msg,
                    "ModuleName": module,
                    "OwnerName": owner,
                    "PC Time": rec["pc_time"],
                    "SFN": rec["sfn"],
                    "SubName": sub,
                    "UE Time": rec["ue_time"],
                    "matched": matched,
                }
            )

        return results

    @staticmethod
    def to_csv(records: list[dict], output_path: Path | str) -> None:
        """Write decoded records to a CSV file."""
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_ulf_decoder.py -v`
Expected: All 16 tests PASS

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "feat: add ulf_decoder module with tests"
```

---

### Task 4: CLI Entry Point (decode subcommand)

**Files:**
- Create: `epat_decoder/cli.py`
- Create: `tests/test_cli.py`

- [ ] **Step 1: Write failing tests for CLI**

Create `tests/test_cli.py`:

```python
"""Tests for CLI entry point."""

import csv
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import make_ulf_record, make_ulf_file

MINI_COMDB = Path(__file__).parent / "test_data" / "mini_comdb.txt"


@pytest.fixture
def ulf_file(tmp_path) -> Path:
    """Create a ULF file for CLI testing."""
    r1 = make_ulf_record(payload_header=0x00000008, args=[42], index=1)
    r2 = make_ulf_record(payload_header=0x10000008, args=[99], index=2)
    path = tmp_path / "test.ulf"
    path.write_bytes(make_ulf_file(r1, r2))
    return path


def run_cli(*args: str) -> subprocess.CompletedProcess:
    """Run epat-decode CLI as subprocess."""
    return subprocess.run(
        [sys.executable, "-m", "epat_decoder.cli", *args],
        capture_output=True,
        text=True,
    )


class TestDecodeSubcommand:
    def test_decode_produces_csv(self, ulf_file, tmp_path):
        out = tmp_path / "output.csv"
        result = run_cli("decode", str(ulf_file), "-c", str(MINI_COMDB), "-o", str(out))
        assert result.returncode == 0
        assert out.exists()
        with open(out, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 2

    def test_decode_missing_input(self, tmp_path):
        out = tmp_path / "output.csv"
        result = run_cli("decode", "nonexistent.ulf", "-c", str(MINI_COMDB), "-o", str(out))
        assert result.returncode == 1

    def test_decode_missing_comdb(self, ulf_file, tmp_path):
        out = tmp_path / "output.csv"
        result = run_cli("decode", str(ulf_file), "-c", "nonexistent.txt", "-o", str(out))
        assert result.returncode == 1

    def test_decode_verbose(self, ulf_file, tmp_path):
        out = tmp_path / "output.csv"
        result = run_cli(
            "decode", str(ulf_file), "-c", str(MINI_COMDB), "-o", str(out), "-v"
        )
        assert result.returncode == 0
        assert "records" in result.stderr.lower() or "matched" in result.stderr.lower()

    def test_no_subcommand_shows_help(self):
        result = run_cli()
        assert result.returncode != 0


class TestDecodeSubcommandStdout:
    def test_decode_to_stdout(self, ulf_file):
        """When -o is omitted, output goes to stdout."""
        result = run_cli("decode", str(ulf_file), "-c", str(MINI_COMDB))
        assert result.returncode == 0
        lines = result.stdout.strip().split("\n")
        assert len(lines) == 3  # header + 2 records
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_cli.py -v`
Expected: ERRORS — module not found or argument parse errors

- [ ] **Step 3: Implement cli.py**

Create `epat_decoder/cli.py`:

```python
"""CLI entry point for epat-decode tool."""

import argparse
import sys
from pathlib import Path

from . import __version__
from .comdb_parser import parse_comdb
from .ulf_decoder import UlfDecoder


def _log(msg: str, verbose: bool) -> None:
    """Print to stderr when verbose is enabled."""
    if verbose:
        print(msg, file=sys.stderr)


def cmd_decode(args: argparse.Namespace) -> int:
    """Execute the 'decode' subcommand: ULF → CSV."""
    ulf_path = Path(args.input)
    comdb_path = Path(args.comdb)

    if not ulf_path.exists():
        print(f"Error: ULF file not found: {ulf_path}", file=sys.stderr)
        return 1
    if not comdb_path.exists():
        print(f"Error: comdb file not found: {comdb_path}", file=sys.stderr)
        return 1

    _log(f"Loading comdb: {comdb_path}", args.verbose)
    exact_defs, base_defs = parse_comdb(comdb_path)
    _log(f"Loaded {len(exact_defs)} log definitions", args.verbose)

    decoder = UlfDecoder(exact_defs, base_defs)
    records = decoder.decode_file(ulf_path)
    matched = sum(1 for r in records if r.get("matched"))
    total = len(records)
    _log(f"Decoded {total} records, matched {matched}/{total}", args.verbose)

    if args.output:
        decoder.to_csv(records, args.output)
        _log(f"Wrote {total} records to {args.output}", args.verbose)
    else:
        # Write to stdout
        import csv
        import io

        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=UlfDecoder.to_csv.__func__.__code__.co_varnames
            if False
            else [
                "Index", "Debug Level", "Device", "Hex", "Length",
                "Message", "ModuleName", "OwnerName", "PC Time",
                "SFN", "SubName", "UE Time",
            ],
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(records)
        sys.stdout.write(buf.getvalue())

    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    """Execute the 'convert' subcommand: rawlog.bin → EPAT → ULF → CSV."""
    bin_path = Path(args.input)
    comdb_path = Path(args.comdb)

    if not bin_path.exists():
        print(f"Error: input file not found: {bin_path}", file=sys.stderr)
        return 1
    if not comdb_path.exists():
        print(f"Error: comdb file not found: {comdb_path}", file=sys.stderr)
        return 1

    try:
        from .epat_automation import EpatController
    except ImportError as e:
        print(
            f"Error: convert requires pywin32 and pyautogui. "
            f"Install with: pip install epat-log-decoder[automation]\n{e}",
            file=sys.stderr,
        )
        return 2

    # Resolve EPAT directory
    epat_dir = _find_epat_dir(args.epat_dir)
    if not epat_dir:
        print(
            "Error: EPAT installation not found. "
            "Use --epat-dir to specify the path.",
            file=sys.stderr,
        )
        return 2

    _log(f"Using EPAT at: {epat_dir}", args.verbose)

    controller = EpatController(str(epat_dir), reuse=args.reuse_epat)
    try:
        _log("Starting/attaching to EPAT...", args.verbose)
        controller.start_or_attach()

        _log(f"Importing {bin_path}...", args.verbose)
        ulf_path = controller.import_file(str(bin_path.resolve()))
        _log(f"ULF generated: {ulf_path}", args.verbose)
    except Exception as e:
        print(f"Error: EPAT automation failed: {e}", file=sys.stderr)
        return 2
    finally:
        if not args.reuse_epat:
            controller.close()

    # Decode the generated ULF
    _log(f"Loading comdb: {comdb_path}", args.verbose)
    exact_defs, base_defs = parse_comdb(comdb_path)
    decoder = UlfDecoder(exact_defs, base_defs)
    records = decoder.decode_file(ulf_path)
    matched = sum(1 for r in records if r.get("matched"))
    _log(f"Decoded {len(records)} records, matched {matched}/{len(records)}", args.verbose)

    if args.output:
        decoder.to_csv(records, args.output)
        _log(f"Wrote {len(records)} records to {args.output}", args.verbose)
    else:
        import csv
        import io

        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "Index", "Debug Level", "Device", "Hex", "Length",
                "Message", "ModuleName", "OwnerName", "PC Time",
                "SFN", "SubName", "UE Time",
            ],
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(records)
        sys.stdout.write(buf.getvalue())

    return 0


def _find_epat_dir(explicit: str | None) -> Path | None:
    """Resolve EPAT installation directory.

    Priority: explicit path > auto-detect in common locations.
    """
    if explicit:
        p = Path(explicit)
        if (p / "EPAT.exe").exists():
            return p
        return None

    # Auto-detect common locations
    import glob

    candidates = [
        *glob.glob(r"D:\tools\EPAT_*"),
        *glob.glob(r"C:\Program Files\EPAT*"),
        *glob.glob(r"C:\Program Files (x86)\EPAT*"),
    ]
    for c in candidates:
        p = Path(c)
        if (p / "EPAT.exe").exists():
            return p

    # Check current directory
    if Path("EPAT.exe").exists():
        return Path(".")

    return None


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser with all subcommands."""
    parser = argparse.ArgumentParser(
        prog="epat-decode",
        description="Decode EigenComm EPAT diagnostic logs",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- decode subcommand ---
    p_decode = subparsers.add_parser(
        "decode", help="Decode a ULF file to CSV"
    )
    p_decode.add_argument("input", help="Path to ULF file")
    p_decode.add_argument("-c", "--comdb", required=True, help="Path to comdb.txt")
    p_decode.add_argument("-o", "--output", help="Output CSV path (default: stdout)")
    p_decode.add_argument("-v", "--verbose", action="store_true", help="Verbose output")

    # --- convert subcommand ---
    p_convert = subparsers.add_parser(
        "convert", help="Convert rawlog.bin to CSV via EPAT"
    )
    p_convert.add_argument("input", help="Path to rawlog.bin")
    p_convert.add_argument("-c", "--comdb", required=True, help="Path to comdb.txt")
    p_convert.add_argument("-o", "--output", help="Output CSV path (default: stdout)")
    p_convert.add_argument("-v", "--verbose", action="store_true", help="Verbose output")
    p_convert.add_argument(
        "--epat-dir", help="Path to EPAT installation directory"
    )
    p_convert.add_argument(
        "--reuse-epat",
        action="store_true",
        help="Reuse already-running EPAT instance instead of starting a new one",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """Main entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "decode":
        return cmd_decode(args)
    elif args.command == "convert":
        return cmd_convert(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_cli.py -v`
Expected: All 6 tests PASS

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "feat: add CLI with decode subcommand"
```

---

### Task 5: EPAT GUI Automation Module

**Files:**
- Create: `epat_decoder/epat_automation.py`

This module is Windows-only and requires EPAT to be installed. It cannot be unit-tested in isolation — it will be verified via an integration test in Task 6.

- [ ] **Step 1: Implement epat_automation.py**

Create `epat_decoder/epat_automation.py`:

```python
"""EPAT GUI automation for converting rawlog.bin to ULF.

Windows-only. Requires pywin32 and pyautogui.
"""

import logging
import os
import subprocess
import time
from pathlib import Path

import ctypes
import ctypes.wintypes
import win32con
import win32gui
import win32process

import pyautogui

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.1

logger = logging.getLogger(__name__)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


class EpatError(Exception):
    """Raised when EPAT automation fails."""


class EpatController:
    """Automate EPAT GUI to import rawlog.bin and produce ULF files."""

    STARTUP_TIMEOUT = 30
    DIALOG_TIMEOUT = 15
    IMPORT_TIMEOUT = 60

    def __init__(self, epat_dir: str, reuse: bool = False):
        self._epat_dir = Path(epat_dir)
        self._exe = self._epat_dir / "EPAT.exe"
        self._uni_data = self._epat_dir / "Bin" / "uni_data"
        self._reuse = reuse
        self._process: subprocess.Popen | None = None
        self._hwnd: int = 0

        if not self._exe.exists():
            raise EpatError(f"EPAT.exe not found at {self._exe}")

    def start_or_attach(self) -> None:
        """Start a new EPAT process or attach to an existing one."""
        if self._reuse:
            self._hwnd = self._find_epat_window()
            if self._hwnd:
                logger.info("Attached to existing EPAT (hwnd=0x%X)", self._hwnd)
                return
            logger.warning("No running EPAT found, starting new instance")

        self._start_epat()

    def import_file(self, bin_path: str) -> str:
        """Import a rawlog.bin file and return the path to the generated ULF.

        Args:
            bin_path: Absolute path to the rawlog.bin file.

        Returns:
            Absolute path to the generated .ulf file.

        Raises:
            EpatError: If import fails or times out.
        """
        bin_path = str(Path(bin_path).resolve())

        # Snapshot existing ULF files before import
        pre_files = self._snapshot_uni_data()

        # Handle Data Source dialog if present
        self._handle_data_source_dialog()

        # Handle Import file dialog
        self._handle_import_dialog(bin_path)

        # Wait for new ULF file to appear
        ulf_path = self._wait_for_ulf(pre_files)
        return ulf_path

    def close(self) -> None:
        """Close EPAT process if we started it."""
        if self._process and self._process.poll() is None:
            logger.info("Closing EPAT process (pid=%d)", self._process.pid)
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None

    # --- Private methods ---

    def _start_epat(self) -> None:
        """Launch EPAT.exe -B and wait for the main window."""
        logger.info("Starting EPAT: %s -B", self._exe)
        self._process = subprocess.Popen(
            [str(self._exe), "-B"],
            cwd=str(self._epat_dir),
        )

        deadline = time.time() + self.STARTUP_TIMEOUT
        while time.time() < deadline:
            self._hwnd = self._find_epat_window()
            if self._hwnd:
                logger.info("EPAT window found (hwnd=0x%X)", self._hwnd)
                time.sleep(2)  # Let UI settle
                return
            if self._process.poll() is not None:
                raise EpatError(
                    f"EPAT exited immediately with code {self._process.returncode}"
                )
            time.sleep(0.5)

        raise EpatError(f"EPAT window not found after {self.STARTUP_TIMEOUT}s")

    @staticmethod
    def _find_epat_window() -> int:
        """Find the EPAT main window handle."""
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                cls = win32gui.GetClassName(hwnd)
                if "EPAT" in title and "Afx" in cls:
                    result = hwnd
                    return False  # Stop enumeration
            return True

        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            pass
        return result

    def _force_foreground(self, hwnd: int) -> None:
        """Bring a window to the foreground reliably."""
        # Alt key trick to allow SetForegroundWindow from background
        user32.keybd_event(0x12, 0, 0, 0)  # Alt press
        user32.keybd_event(0x12, 0, 2, 0)  # Alt release
        time.sleep(0.1)

        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)

    def _find_dialog(self, title_part: str = None) -> int:
        """Find a visible dialog window (#32770), optionally matching title."""
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if not win32gui.IsWindowVisible(hwnd):
                return True
            if win32gui.GetClassName(hwnd) != "#32770":
                return True
            if title_part and title_part not in win32gui.GetWindowText(hwnd):
                return True
            # Verify it belongs to EPAT process
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if self._process and pid != self._process.pid:
                # When reusing, accept any EPAT dialog
                if not self._reuse:
                    return True
            result = hwnd
            return False

        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            pass
        return result

    def _get_child_by_id(self, parent: int, ctrl_id: int) -> int:
        """Find a child control by its dialog control ID."""
        result = 0

        def callback(hwnd, _):
            nonlocal result
            if user32.GetDlgCtrlID(hwnd) == ctrl_id:
                result = hwnd
                return False
            return True

        try:
            win32gui.EnumChildWindows(parent, callback, None)
        except Exception:
            pass
        return result

    def _click_control(self, hwnd: int) -> None:
        """Click the center of a control."""
        rect = win32gui.GetWindowRect(hwnd)
        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2
        pyautogui.click(cx, cy)

    def _handle_data_source_dialog(self) -> None:
        """Handle the 'Select Data Source' dialog if present.

        Selects 'Select From Local Files' radio and clicks OK.
        """
        deadline = time.time() + self.DIALOG_TIMEOUT
        while time.time() < deadline:
            dlg = self._find_dialog("Select Data Source")
            if dlg:
                logger.info("Data Source dialog found (0x%X)", dlg)
                self._force_foreground(dlg)
                time.sleep(0.3)

                # Click "Select From Local Files" radio (id=1000)
                radio = self._get_child_by_id(dlg, 1000)
                if radio:
                    self._click_control(radio)
                    time.sleep(0.2)

                # Click OK (id=1)
                ok_btn = self._get_child_by_id(dlg, 1)
                if ok_btn:
                    self._click_control(ok_btn)
                    time.sleep(1)

                logger.info("Data Source dialog dismissed")
                return
            time.sleep(0.5)

        # No dialog found — might already be dismissed (reuse mode)
        logger.info("No Data Source dialog found, continuing")

    def _handle_import_dialog(self, file_path: str) -> None:
        """Handle the Import file dialog — paste path and press Enter."""
        deadline = time.time() + self.DIALOG_TIMEOUT
        import_dlg = 0

        while time.time() < deadline:
            import_dlg = self._find_dialog("Import")
            if not import_dlg:
                import_dlg = self._find_dialog("导入")
            if import_dlg:
                break
            time.sleep(0.5)

        if not import_dlg:
            # Try Ctrl+O to trigger Import dialog
            logger.info("No Import dialog, trying Ctrl+O")
            self._force_foreground(self._hwnd)
            time.sleep(0.3)
            pyautogui.hotkey("ctrl", "o")
            time.sleep(2)

            import_dlg = self._find_dialog("Import")
            if not import_dlg:
                import_dlg = self._find_dialog("导入")

        if not import_dlg:
            raise EpatError("Import dialog not found")

        logger.info("Import dialog found (0x%X)", import_dlg)
        self._force_foreground(import_dlg)
        time.sleep(0.5)

        # Find filename edit control (id=1148 is standard file dialog edit)
        edit = self._get_child_by_id(import_dlg, 1148)
        if not edit:
            # Fallback: find any visible Edit control
            edits = []

            def find_edits(hwnd, _):
                if (
                    win32gui.GetClassName(hwnd) == "Edit"
                    and win32gui.IsWindowVisible(hwnd)
                ):
                    edits.append(hwnd)
                return True

            win32gui.EnumChildWindows(import_dlg, find_edits, None)
            if edits:
                edit = edits[0]

        if edit:
            self._click_control(edit)
            time.sleep(0.2)

        # Select all, paste path via clipboard
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.1)
        subprocess.run(
            ["clip"],
            input=file_path.encode(),
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)

        # Press Enter to confirm
        pyautogui.press("enter")
        logger.info("Import path submitted: %s", file_path)
        time.sleep(3)  # Let EPAT process the import

    def _snapshot_uni_data(self) -> dict[str, float]:
        """Return {filename: mtime} for all .ulf files in uni_data."""
        self._uni_data.mkdir(parents=True, exist_ok=True)
        return {
            f.name: f.stat().st_mtime
            for f in self._uni_data.glob("*.ulf")
        }

    def _wait_for_ulf(self, pre_snapshot: dict[str, float]) -> str:
        """Wait for a new .ulf file to appear in uni_data.

        Returns the absolute path to the new file.
        Raises EpatError if no new file appears within timeout.
        """
        deadline = time.time() + self.IMPORT_TIMEOUT

        while time.time() < deadline:
            # Check if EPAT process died
            if self._process and self._process.poll() is not None:
                raise EpatError(
                    f"EPAT process exited with code {self._process.returncode}"
                )

            current = {
                f.name: f.stat().st_mtime
                for f in self._uni_data.glob("*.ulf")
            }

            # Find new or updated files
            new_files = []
            for name, mtime in current.items():
                if name not in pre_snapshot or mtime > pre_snapshot[name]:
                    new_files.append((name, mtime))

            if new_files:
                # Wait a moment to ensure file is fully written
                time.sleep(2)
                # Verify size is stable
                candidate = max(new_files, key=lambda x: x[1])[0]
                path = self._uni_data / candidate
                size1 = path.stat().st_size
                time.sleep(1)
                size2 = path.stat().st_size
                if size1 == size2 and size1 > 0:
                    logger.info("New ULF file: %s (%d bytes)", path, size2)
                    return str(path)

            time.sleep(1)

        raise EpatError(
            f"No new ULF file appeared in {self._uni_data} "
            f"after {self.IMPORT_TIMEOUT}s"
        )
```

- [ ] **Step 2: Verify module imports correctly**

Run: `python -c "from epat_decoder.epat_automation import EpatController; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add -A
git commit -m "feat: add EPAT GUI automation module"
```

---

### Task 6: Integration Test (end-to-end)

**Files:**
- Create: `tests/test_integration.py`

This test requires EPAT to be installed. It is marked with `@pytest.mark.integration` so it can be skipped in CI environments.

- [ ] **Step 1: Create integration test**

Create `tests/test_integration.py`:

```python
"""Integration tests — require EPAT installation and rawlog.bin.

Run with: pytest tests/test_integration.py -v -m integration
Skip with: pytest -m "not integration"
"""

import csv
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

EPAT_DIR = Path(os.environ.get("EPAT_DIR", r"D:\tools\EPAT_V1.3.291.627"))
RAWLOG = Path(os.environ.get("RAWLOG", r"D:\tools\EPAT_V1.3.291.627\refs\rawlog.bin"))
COMDB = Path(os.environ.get(
    "COMDB",
    r"D:\tools\EPAT_V1.3.291.627\refs\LuatOS-SoC_V2033_Air8000_11\comdb.txt",
))

skip_no_epat = pytest.mark.skipif(
    not EPAT_DIR.exists() or not (EPAT_DIR / "EPAT.exe").exists(),
    reason="EPAT not installed",
)
skip_no_rawlog = pytest.mark.skipif(
    not RAWLOG.exists(), reason="rawlog.bin not available"
)


@skip_no_epat
@skip_no_rawlog
def test_full_convert_pipeline(tmp_path):
    """Full rawlog.bin → EPAT → ULF → CSV pipeline."""
    from epat_decoder.epat_automation import EpatController
    from epat_decoder.comdb_parser import parse_comdb
    from epat_decoder.ulf_decoder import UlfDecoder

    controller = EpatController(str(EPAT_DIR))
    try:
        controller.start_or_attach()
        ulf_path = controller.import_file(str(RAWLOG))
        assert Path(ulf_path).exists()
        assert Path(ulf_path).stat().st_size > 0
    finally:
        controller.close()

    exact, base = parse_comdb(COMDB)
    decoder = UlfDecoder(exact, base)
    records = decoder.decode_file(ulf_path)
    assert len(records) > 100  # rawlog.bin should produce many records

    out = tmp_path / "integration_output.csv"
    decoder.to_csv(records, out)
    assert out.exists()

    with open(out, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 100


@skip_no_epat
@skip_no_rawlog
def test_convert_via_cli(tmp_path):
    """Test the convert subcommand end-to-end."""
    import subprocess
    import sys

    out = tmp_path / "cli_output.csv"
    result = subprocess.run(
        [
            sys.executable, "-m", "epat_decoder.cli",
            "convert", str(RAWLOG),
            "-c", str(COMDB),
            "-o", str(out),
            "--epat-dir", str(EPAT_DIR),
            "-v",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert out.exists()

    with open(out, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 100


@skip_no_epat
def test_decode_existing_ulf(tmp_path):
    """Decode an existing ULF file (does not need rawlog.bin or EPAT startup)."""
    from epat_decoder.comdb_parser import parse_comdb
    from epat_decoder.ulf_decoder import UlfDecoder

    # Use any existing ULF in uni_data
    uni_data = EPAT_DIR / "Bin" / "uni_data"
    ulfs = list(uni_data.glob("*.ulf"))
    if not ulfs:
        pytest.skip("No ULF files in uni_data")

    ulf = ulfs[0]
    exact, base = parse_comdb(COMDB)
    decoder = UlfDecoder(exact, base)
    records = decoder.decode_file(ulf)
    assert len(records) > 0

    out = tmp_path / "decode_output.csv"
    decoder.to_csv(records, out)
    assert out.exists()
```

- [ ] **Step 2: Configure pytest markers**

Add to `pyproject.toml` under `[tool.pytest.ini_options]`:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
markers = [
    "integration: end-to-end tests requiring EPAT installation",
]
```

- [ ] **Step 3: Run unit tests (skip integration)**

Run: `pytest tests/ -v -m "not integration"`
Expected: All unit tests pass, integration tests skipped

- [ ] **Step 4: Run integration test (if EPAT available)**

Run: `pytest tests/test_integration.py::test_decode_existing_ulf -v`
Expected: PASS (uses existing ULF, no EPAT startup needed)

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "test: add integration tests for full pipeline"
```

---

### Task 7: README

**Files:**
- Create: `README.md`

- [ ] **Step 1: Write README.md**

```markdown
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
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: add README with usage instructions"
```

---

### Task 8: Final Verification

- [ ] **Step 1: Run full unit test suite**

Run: `pytest tests/ -v -m "not integration"`
Expected: All tests pass

- [ ] **Step 2: Test CLI entry point**

Run: `epat-decode --version`
Expected: `epat-decode 0.1.0`

Run: `epat-decode decode --help`
Expected: Help text with all options

- [ ] **Step 3: Test decode with real data**

Run:
```bash
epat-decode decode "D:\tools\EPAT_V1.3.291.627\Bin\uni_data\20260414_220222.ulf" -c "D:\tools\EPAT_V1.3.291.627\refs\LuatOS-SoC_V2033_Air8000_11\comdb.txt" -o "D:\github\epat-log-decoder\test_output.csv" -v
```
Expected: CSV file with 2000+ records, match rate output on stderr

- [ ] **Step 4: Clean up test output**

```bash
del test_output.csv
```

- [ ] **Step 5: Final commit**

```bash
git add -A
git commit -m "chore: final verification complete"
```
