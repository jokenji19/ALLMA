"""Command-line entry point for the laboratory rule experiments."""

from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from allma_model.experience_lab.rules import main, propose, verify


if __name__ == "__main__":
    raise SystemExit(main())
