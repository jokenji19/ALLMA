"""Command-line entry point for the standalone experience archive."""

from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from allma_model.experience_lab.archive import DATABASE, ExperienceStore, main


if __name__ == "__main__":
    raise SystemExit(main())
