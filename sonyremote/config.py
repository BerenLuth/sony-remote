"""Settings and the activity log, kept in ~/.config/sony-remote/."""
import json
import logging
import logging.handlers
import os
import threading
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "sony-remote"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "sony-remote"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
IMPORT_LOG_FILE = CONFIG_DIR / "import-log.jsonl"
APP_LOG_FILE = CONFIG_DIR / "app.log"

DEFAULTS = {
    "import_folder": str(Path.home() / "Pictures" / "Sony"),
    "remote_folder": str(Path.home() / "Pictures" / "Sony" / "Remote"),
    "stopmotion_folder": str(Path.home() / "Pictures" / "Sony" / "Stop motion"),
    "camera_wifi": None,            # NetworkManager connection name of the Camera Wi-Fi
    "cleanup_months": 3,
    "import_raw": False, "folder_app": None,            # "Also import RAW files", remembered
}

log = logging.getLogger("sony-remote")


def setup_logging():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(APP_LOG_FILE, maxBytes=1_000_000, backupCount=2)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.addHandler(logging.StreamHandler())
    log.setLevel(logging.INFO)


class Settings:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = dict(DEFAULTS)
        try:
            self.data.update(json.loads(SETTINGS_FILE.read_text()))
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as e:
            log.warning("settings unreadable, using defaults: %s", e)

    def get(self, key):
        with self.lock:
            return self.data[key]

    def all(self):
        with self.lock:
            return dict(self.data)

    def update(self, changes):
        unknown = set(changes) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"unknown settings: {', '.join(sorted(unknown))}")
        if "cleanup_months" in changes:
            changes["cleanup_months"] = max(1, int(changes["cleanup_months"]))
        for key in ("import_folder", "remote_folder", "stopmotion_folder"):
            if key in changes:
                if not str(changes[key] or "").strip():
                    raise ValueError(f"{key.replace('_', ' ')} cannot be empty")
                changes[key] = str(Path(changes[key].strip()).expanduser().absolute())
        with self.lock:
            self.data.update(changes)
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            tmp = SETTINGS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2))
            os.replace(tmp, SETTINGS_FILE)
        log.info("settings changed: %s", ", ".join(f"{k}={v}" for k, v in changes.items()))
        return self.all()
