"""The Import log: a lasting record of every file the app has Imported (see docs/adr/0001 and 0002)."""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from .config import IMPORT_LOG_FILE, log


def file_key(name, captured, size):
    """Identity of a camera file: name, capture time (camera clock, to the second) and size."""
    return f"{name}|{captured.strftime('%Y-%m-%dT%H:%M:%S')}|{size}"


def sha256_of(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


class ImportLog:
    def __init__(self, path=IMPORT_LOG_FILE):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.entries = {}                  # key -> latest entry
        self.not_found = {}                # key -> time of the last failed search for a moved copy
        if self.path.exists():
            for n, line in enumerate(self.path.read_text().splitlines(), 1):
                try:
                    e = json.loads(line)
                    self.entries[e["key"]] = e
                except (ValueError, KeyError):
                    log.warning("import log line %d unreadable, skipped", n)

    def get(self, key):
        with self.lock:
            return self.entries.get(key)

    def add(self, entry):
        entry = {**entry, "logged_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a") as f:
                f.write(json.dumps(entry) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self.entries[entry["key"]] = entry
        return entry

    def paths(self):
        with self.lock:
            return {e["path"] for e in self.entries.values()}

    # ---- states

    def copy_state(self, entry, import_root):
        """Cheap check for the Gallery: 'ok', 'missing' or 'changed' (size only), or 'unavailable'."""
        if not Path(import_root).is_dir():
            return "unavailable"
        p = Path(entry["path"])
        if not p.exists():
            return "ok" if self.relocate(entry, import_root) else "missing"
        return "ok" if p.stat().st_size == entry["size"] else "changed"

    def relocate(self, entry, import_root):
        """Find a copy moved inside the Import folder (same name stem, size and checksum) and log its new
        place. Failed searches are remembered for a minute so the Gallery stays fast."""
        if time.time() - self.not_found.get(entry["key"], 0) < 60:
            return None
        old = Path(entry["path"])
        for candidate in Path(import_root).rglob(entry["name"].rsplit(".", 1)[0] + "*"):
            if (candidate.is_file() and candidate != old and candidate.stat().st_size == entry["size"]
                    and sha256_of(candidate) == entry["sha256"]):
                log.info("found moved copy of %s at %s", entry["name"], candidate)
                self.not_found.pop(entry["key"], None)
                return self.add({**entry, "path": str(candidate)})
        self.not_found[entry["key"]] = time.time()
        return None

    def verify(self, entry, import_root):
        """Full check before Cleanup: the copy exists and its checksum is unchanged.
        A copy moved inside the Import folder is found again and the log updated."""
        root = Path(import_root)
        if not root.is_dir():
            return "unavailable", entry
        p = Path(entry["path"])
        if p.exists() and p.stat().st_size == entry["size"] and sha256_of(p) == entry["sha256"]:
            return "ok", entry
        self.not_found.pop(entry["key"], None)            # always search again before deleting
        moved = self.relocate(entry, root)
        if moved:
            return "ok", moved
        return ("missing" if not p.exists() else "changed"), entry
