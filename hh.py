#!/usr/bin/env python3
"""The agent's fast path to `hermes house-help` commands (no Hermes start-up per call).

Get the exact command for an agent with `hermes house-help env`, then:
    $HH status | $HH slots | $HH phone dump | $HH claim 20 | ...
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from house_help.cli import direct_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(direct_main(sys.argv[1:]))
