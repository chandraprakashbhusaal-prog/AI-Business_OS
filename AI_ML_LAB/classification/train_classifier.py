"""Command-line entry point for reproducible model training and evaluation."""
from __future__ import annotations

from pathlib import Path

from .ml_toolkit import main


if __name__ == "__main__":
    raise SystemExit(main())