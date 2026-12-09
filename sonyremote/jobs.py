"""Background work: Import and Cleanup. One job at a time; Imports can be added to a running Import."""
import hashlib
import os
import subprocess
import threading
import time
from datetime import timezone
from pathlib import Path

from . import apps
from .config import log
from .importlog import file_key, sha256_of


def notify(title, body, urgent=False, open_folder=None, folder_app=None):
    """Desktop notification. With open_folder it offers an "Open Import folder" action, which runs
    xdg-open when chosen (notify-send waits for the answer in a background thread)."""
    cmd = ["notify-send", "-a", "Sony Remote", "-i", "sony-remote", "-u", "critical" if urgent else "normal", title, body]
    if open_folder:
        cmd[1:1] = ["--action=open=Open Import folder"]

    def run():
        try:
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            return
        if open_folder and r.stdout.strip() == "open":
            apps.open_folder(open_folder, folder_app)
    threading.Thread(target=run, daemon=True).start()


def files_to_import(shot, include_raw, caps):
    if shot["kind"] == "video":
        return ["VIDEO"] if caps["video"] else []
    kinds = ["JPG"] if "JPG" in shot["files"] else []
    if "RAW" in shot["files"] and caps["raw"] and (include_raw or not kinds):
        kinds.append("RAW")                          # RAW-only Shots always bring their RAW
    return kinds


def shot_state(shot, ilog, import_root):
    """Import state of a Shot for the Gallery: not / partly / imported, plus the state of its PC copies."""
    entries = [ilog.get(file_key(cf["name"], cf["time"], cf["size"])) for cf in shot["files"].values()]
    logged = [e for e in entries if e]
    state = "imported" if len(logged) == len(entries) else ("partly" if logged else "not")
    copies = {ilog.copy_state(e, import_root) for e in logged}
    copy = ("unavailable" if "unavailable" in copies else "missing" if "missing" in copies
            else "changed" if "changed" in copies else "ok" if logged else None)
    return {"state": state, "copy": copy,
            "imported_files": {k: bool(e) for k, e in zip(shot["files"], entries)}}


class Jobs:
    def __init__(self, settings, ilog):
        self.settings = settings
        self.ilog = ilog
        self.cond = threading.Condition()
        self.queue = []
        self.cancelled = False
        self.state = self._fresh("idle")
        threading.Thread(target=self._worker, daemon=True).start()

    @staticmethod
    def _fresh(kind):
        return {"kind": kind, "running": False, "transport": None, "phase": None, "current": None,
                "done": 0, "failed": 0, "total": 0, "bytes_done": 0, "bytes_total": 0, "skipped": 0,
                "errors": [], "stopped": None, "result": None, "finished_at": None}

    def status(self):
        with self.cond:
            return {**self.state, "queued": len(self.queue)}

    def busy(self):
        with self.cond:
            return self.state["running"] or bool(self.queue)

    # ---------------------------------------------------------------- Import

    def start_import(self, source, shots, include_raw, again=False):
        root = Path(self.settings.get("import_folder"))
        added = skipped = 0
        with self.cond:
            if self.state["running"] and self.state["kind"] != "import":
                raise RuntimeError("a Cleanup is running")
            if not self.state["running"] and not self.queue:
                self.state = self._fresh("import")
                self.cancelled = False
            self.state["transport"] = source.transport
            self.cancelled = False
            queued = {(id(s), k) for _, s, k in self.queue}
            for shot in shots:
                for kind in files_to_import(shot, include_raw, source.caps):
                    cf = shot["files"][kind]
                    entry = self.ilog.get(file_key(cf["name"], cf["time"], cf["size"]))
                    redo = again and entry and self.ilog.copy_state(entry, root) in ("missing", "changed")
                    if (id(shot), kind) in queued or (entry and not redo):
                        skipped += 1
                        continue
                    self.queue.append((source, shot, kind))
                    self.state["total"] += 1
                    self.state["bytes_total"] += cf["size"] or 0
                    added += 1
            self.state["skipped"] += skipped
            self.cond.notify()
        return {"added": added, "skipped": skipped}

    def cancel(self):
        with self.cond:
            self.cancelled = True
            for _, shot, kind in self.queue:
                self.state["bytes_total"] -= shot["files"][kind]["size"] or 0
            self.state["total"] -= len(self.queue)
            self.queue.clear()

    def _worker(self):
        while True:
            with self.cond:
                while not self.queue:
                    if self.state["running"]:
                        self._finish()
                    self.cond.wait()
                job = self.queue.pop(0)
                self.state["running"] = True
            if job[0] == "cleanup":
                self._run_cleanup(*job[1:])
                continue
            source, shot, kind = job
            cf = shot["files"][kind]
            with self.cond:
                self.state.update(current=cf["name"], phase="copying")
            try:
                self._import_file(source, cf)
                with self.cond:
                    self.state["done"] += 1
            except InterruptedError:
                pass
            except Exception as e:
                log.error("import of %s failed: %s", cf["name"], e)
                with self.cond:
                    self.state["failed"] += 1
                    self.state["errors"] = (self.state["errors"] + [f"{cf['name']}: {e}"])[-5:]
                    if isinstance(e, OSError) and not isinstance(e, FileExistsError):
                        # camera gone or disk problem: stop instead of failing every remaining file
                        self.state["stopped"] = str(e)
                        self.state["total"] -= len(self.queue)
                        self.queue.clear()

    def _finish(self):
        s = self.state
        s.update(running=False, current=None, phase=None, finished_at=time.time())
        if s["kind"] == "import":
            folder = self.settings.get("import_folder")
            msg = f"{s['done']} files imported" + (f", {s['failed']} failed" if s["failed"] else "")
            if s["stopped"]:
                notify("Import stopped", f"{msg}. {s['stopped']}", urgent=True, open_folder=folder if s["done"] else None,
                       folder_app=self.settings.get("folder_app"))
            elif s["total"]:
                notify("Import finished" if not s["failed"] else "Import finished with errors", msg, urgent=bool(s["failed"]),
                       open_folder=folder if s["done"] else None, folder_app=self.settings.get("folder_app"))
            log.info("import finished: %s", msg)

    def _import_file(self, source, cf):
        root = Path(self.settings.get("import_folder"))
        if not root.is_dir():
            root.mkdir(parents=True)
        folder = root / cf["time"].strftime("%Y") / cf["time"].strftime("%m")
        folder.mkdir(parents=True, exist_ok=True)
        part = folder / f".{cf['name']}.part"
        digest = hashlib.sha256()
        try:
            with source.open_file(cf) as src, open(part, "wb") as out:
                while chunk := src.read(1 << 20):
                    if self.cancelled:
                        raise InterruptedError
                    out.write(chunk)
                    digest.update(chunk)
                    with self.cond:
                        self.state["bytes_done"] += len(chunk)
            if cf["size"] is not None and part.stat().st_size != cf["size"]:
                raise IOError(f"incomplete copy ({part.stat().st_size} of {cf['size']} bytes)")
            sha = digest.hexdigest()
            ts = cf["time"].replace(tzinfo=timezone.utc).timestamp()      # camera clock, as the card stores it
            os.utime(part, (ts, ts))
            dest, n = folder / cf["name"], 2
            while dest.exists():
                if dest.stat().st_size == cf["size"] and sha256_of(dest) == sha:
                    part.unlink()                                          # identical copy already there
                    break
                stem, dot, ext = cf["name"].rpartition(".")
                dest, n = folder / f"{stem}_{n}{dot}{ext}", n + 1
            else:
                os.replace(part, dest)
        finally:
            if part.exists():
                part.unlink()
        self.ilog.add({"key": file_key(cf["name"], cf["time"], cf["size"]), "name": cf["name"],
                       "time": cf["time"].strftime("%Y-%m-%dT%H:%M:%S"), "size": cf["size"], "sha256": sha,
                       "path": str(dest), "transport": source.transport})

    # ---------------------------------------------------------------- Cleanup

    def start_cleanup(self, source, shots, unprotected=(), origin="cleanup"):
        """Delete Shots from the Memory card. Each one must be Backed up, checked again here, unless its id
        is in `unprotected` (the user confirmed deleting it anyway). origin: "cleanup" or "gallery"."""
        if not source.caps["delete"]:
            raise RuntimeError("Deleting is only possible over USB")
        with self.cond:
            if self.state["running"] or self.queue:
                raise RuntimeError("wait for the running job to finish")
            self.state = self._fresh("cleanup")
            self.state.update(transport=source.transport, total=len(shots), origin=origin,
                              bytes_total=sum(cf["size"] for s in shots for cf in s["files"].values()))
            self.cancelled = False
            self.queue.append(("cleanup", source, shots, set(unprotected)))
            self.cond.notify()

    def _run_cleanup(self, source, shots, unprotected=frozenset()):
        root = self.settings.get("import_folder")
        ok, skipped = [], []
        with self.cond:
            self.state["phase"] = "verifying"
        for shot in shots:                                # re-verify every PC copy before deleting
            with self.cond:
                self.state["current"] = shot["name"]
            problems = []
            for cf in shot["files"].values():
                entry = self.ilog.get(file_key(cf["name"], cf["time"], cf["size"]))
                status = self.ilog.verify(entry, root)[0] if entry else "not imported"
                if status != "ok":
                    problems.append(f"{cf['name']}: {status}")
            if problems and shot["id"] in unprotected:
                log.info("deleting %s although not Backed up (%s), as confirmed", shot["name"], "; ".join(problems))
                problems = []
            (skipped.append({"shot": shot["name"], "why": "; ".join(problems)}) if problems else ok.append(shot))
        deleted, freed = [], 0
        try:
            if ok and not self.cancelled:
                with self.cond:
                    self.state["phase"] = "deleting"
                names = {s["id"] for s in ok}
                source.writable(True)                     # read-write only for the deletion
                for shot_id in names:
                    shot = source.get(shot_id)
                    with self.cond:
                        self.state["current"] = shot["name"]
                    freed += sum(cf["size"] for cf in shot["files"].values())
                    deleted += source.delete(shot)
                    with self.cond:
                        self.state["done"] += 1
                        self.state["bytes_done"] = freed
        except Exception as e:
            log.error("cleanup failed: %s", e)
            with self.cond:
                self.state["errors"].append(str(e))
                self.state["stopped"] = str(e)
        finally:
            if ok:
                try:
                    source.writable(False)
                except Exception as e:
                    log.error("could not remount read-only: %s", e)
        result = {"deleted_files": len(deleted), "deleted_shots": self.state["done"], "freed": freed, "skipped": skipped}
        log.info("cleanup: deleted %d files (%d bytes), skipped %d Shots", len(deleted), freed, len(skipped))
        with self.cond:
            self.state.update(result=result, failed=len(skipped))
            self.state["running"] = False
            self.state["finished_at"] = time.time()
        what = "Cleanup" if self.state.get("origin") != "gallery" else "Deletion"
        notify(f"{what} finished" if not self.state["stopped"] else f"{what} stopped",
               f"{result['deleted_shots']} Shots deleted from the camera ({freed / 1e9:.2f} GB)"
               + (f", {len(skipped)} skipped" if skipped else ""), urgent=bool(self.state["stopped"]))
