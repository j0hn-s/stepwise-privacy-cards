"""The runner output contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class RunOutput:
    """What every `run_<sq>` returns.

    `record` is the in-memory copy of the audit-trailed result record written
    to `record_path` (via `audit.write_result_record`). `chain_blocks` are any
    hash-chain blocks committed during the run. `artefacts` carries SQ-specific
    extras the dashboard needs (per-round payloads, curves) that do not belong
    in the canonical record.
    """

    record_path: Path
    record: dict[str, Any]
    chain_blocks: list = field(default_factory=list)
    artefacts: dict[str, Any] = field(default_factory=dict)
