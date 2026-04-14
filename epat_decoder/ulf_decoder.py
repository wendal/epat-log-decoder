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