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