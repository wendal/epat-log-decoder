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
