"""Shared test setup: a throwaway data folder and fixed settings. No phone, no Hermes needed."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from house_help import core  # noqa: E402
from house_help import settings as S  # noqa: E402


def fresh_data(**overrides) -> Path:
    """A new empty data folder with the default settings plus `overrides`, loaded into core."""
    d = Path(tempfile.mkdtemp(prefix="hh-test-"))
    values = S.defaults() | {"timezone": "Asia/Kolkata"} | overrides
    S.write_snapshot(d, values)
    core.init(d)
    return d


def write(d: Path, name: str, obj) -> None:
    (d / name).write_text(json.dumps(obj))
