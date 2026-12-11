"""Config loader and path constants for NMMS Autopilot."""

from pathlib import Path
import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PHOTOS_DIR = DATA_DIR / "photos"
SIGNATURES_DIR = DATA_DIR / "signatures"
PROCESSED_DIR = DATA_DIR / "processed"

DB_PATH = DATA_DIR / "autopilot.db"
PORTAL_DB_PATH = BASE_DIR / "portal" / "portal.db"

CLASS_LIST_CSV = DATA_DIR / "class_list.csv"
SATS_MASTER_CSV = DATA_DIR / "sats_master.csv"
SETTINGS_PATH = BASE_DIR / "settings.yaml"


def load_settings(settings_path: Path | None = None) -> dict:
    """Load rules, image limits, and portal settings from settings.yaml."""
    path = Path(settings_path) if settings_path else SETTINGS_PATH
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)
