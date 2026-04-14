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