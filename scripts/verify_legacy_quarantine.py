"""Fail CI if a quarantined dependency is installed or a legacy path can execute."""
from importlib.metadata import PackageNotFoundError, distribution
import pathlib
import subprocess
import sys

FORBIDDEN = ("lightgbm", "Pillow", "matplotlib", "streamlit", "bleach")
LEGACY = ("src.cli.nba_cli", "src.sports.nba.scanner", "src.sports.nba.train",
          "src.sports.nba.tune_train", "src.core.visualizer")
ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    present = []
    for name in FORBIDDEN:
        try:
            distribution(name)
        except PackageNotFoundError:
            continue
        present.append(name)
    if present:
        raise SystemExit("Quarantined package is installed: " + ", ".join(present))
    for name in LEGACY:
        code = (
            "import importlib,sys; from src.legacy_runtime_policy import LegacyRuntimeUnavailable\n"
            "try:\n importlib.import_module(sys.argv[1])\n"
            "except LegacyRuntimeUnavailable:\n"
            " assert not {'lightgbm','PIL','matplotlib','streamlit'} & set(sys.modules)\n"
            "else:\n raise RuntimeError('Legacy module unexpectedly enabled: '+sys.argv[1])\n"
        )
        subprocess.run([sys.executable, "-c", code, name], cwd=ROOT, check=True)
    print("Legacy research tools quarantined; affected packages absent from this environment.")


if __name__ == "__main__":
    main()
