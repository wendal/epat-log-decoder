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
        - base_defs: keyed by base ID (low 12 bits masked out).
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

        base_id = full_id & ~0xFFF
        if base_id not in base_defs:
            base_defs[base_id] = log_def

    return exact_defs, base_defs