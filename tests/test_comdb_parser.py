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
    assert len(exact) == 6


def test_parse_comdb_base_dedup():
    """Base dict deduplicates entries with same base_id (low 11 bits masked)."""
    _, base = parse_comdb(FIXTURE)
    # IDs 0 and 3 share base_id=0 (both & ~0x7FF == 0), so base has 5 entries
    assert len(base) == 5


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
    # 25088 & ~0x7FF = 24576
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