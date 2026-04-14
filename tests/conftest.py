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