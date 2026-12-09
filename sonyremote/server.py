"""The local web server: one page (web/) and a JSON API over the Workspaces, Settings and jobs."""
import calendar
import json
import mimetypes
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import apps, detect
from .config import log
from .gallery import UsbSource, WifiSource, day_of, primary_file as shot_files_primary
from .jobs import Jobs, notify, shot_state
from .remote import UsbRemote, WifiRemote
from .stopmotion import StopMotion

WEB = Path(__file__).with_name("web")
# The page is read once, with the code: after an update, the window and the server change together at the next
# start, instead of a reloaded window calling a server that does not know its requests yet.
PAGE = {f.name: f.read_bytes() for f in WEB.iterdir() if f.suffix in (".html", ".js", ".css", ".svg")}
IDLE_QUIT_SECONDS = 300


def add_months(day, months):
    y, m = divmod(day.month - 1 + months, 12)
    y, m = day.year + y, m + 1
    return day.replace(year=y, month=m, day=min(day.day, calendar.monthrange(y, m)[1]))


class App:
    def __init__(self, settings, ilog, card_path=None):
        self.card_path = card_path          # use a folder as the Memory card instead of the camera
        self.settings = settings
        self.ilog = ilog
        self.jobs = Jobs(settings, ilog)
        self.lock = threading.Lock()
        self.gallery = None                 # UsbSource | WifiSource while the Gallery is open
        self.remote = None                  # UsbRemote | WifiRemote while the Remote or Stop motion is open
        self.remote_workspace = None        # "remote" | "stopmotion": which Workspace uses the session
        self.stopmotion = None              # StopMotion while the Stop motion Workspace is open
        self.previous_wifi = None           # network to restore after the app joined the Camera Wi-Fi
        self.last_seen = time.time()
        self.found = {"usb": None, "wifi": None}
        threading.Thread(target=self._watch_camera, daemon=True).start()

    def _watch_camera(self):
        while True:
            try:
                self.found = detect.detect()
            except Exception as e:
                log.warning("detection failed: %s", e)
            time.sleep(2)

    # ---- status

    def status(self):
        import_root = Path(self.settings.get("import_folder"))
        return {"camera": {t: (dict(mode=m, **detect.MODES[m]) if m else None) for t, m in self.found.items()},
                "gallery": self.gallery.transport if self.gallery else None,
                "remote": self.remote.transport if self.remote and self.remote_workspace == "remote" else None,
                "stopmotion": self.remote.transport if self.remote and self.remote_workspace == "stopmotion" else None,
                "job": self.jobs.status(),
                "import_folder_available": import_root.is_dir() or (not import_root.exists() and import_root.parent.is_dir()),
                "wifi_switched": self.previous_wifi, "home": str(Path.home())}

    # ---- Wi-Fi

    def wifi_info(self):
        return {"saved": detect.saved_wifi(), "active": detect.active_wifi(), "camera_wifi": self.settings.get("camera_wifi"),
                "other_internet": detect.has_other_internet()}

    def wifi_connect(self):
        name = self.settings.get("camera_wifi")
        if not name:
            raise RuntimeError("choose the Camera Wi‑Fi in Settings first")
        if name not in detect.saved_wifi():
            raise RuntimeError(f"{name} is not saved on this PC: connect to it once through the system, then press Refresh")
        active = detect.active_wifi()
        if active != name:
            detect.connect_wifi(name)
            self.previous_wifi = active
            log.info("joined Camera Wi‑Fi %s (was %s)", name, active)
        return {"ok": True}

    def wifi_restore(self):
        prev, self.previous_wifi = self.previous_wifi, None
        if prev and prev != detect.active_wifi():
            detect.connect_wifi(prev)
            log.info("restored Wi‑Fi %s", prev)
        return {"restored": prev}

    # ---- Gallery

    def gallery_open(self):
        with self.lock:
            if self.gallery:
                return self._gallery_info()
            if self.remote:
                self._remote_close()
            if self.card_path:
                choice = {"ok": True, "transport": "usb"}
            else:
                choice = detect.for_workspace("gallery", detect.detect())
            if not choice["ok"]:
                return choice
            self.gallery = UsbSource(self.card_path) if choice["transport"] == "usb" else WifiSource()
            log.info("Gallery opened over %s", choice["transport"])
            return self._gallery_info()

    def _gallery_info(self):
        g = self.gallery
        return {"ok": True, "transport": g.transport, "caps": g.caps, "label": detect.MODES[
            "mass_storage" if g.transport == "usb" else "send_to_smartphone"]["label"],
            "import_raw": self.settings.get("import_raw")}

    def gallery_close(self, force=False):
        with self.lock:
            if not self.gallery:
                return {"ok": True}
            if self.jobs.busy() and self.jobs.status()["transport"] == self.gallery.transport:
                if not force:
                    raise RuntimeError("an Import or Cleanup is still running")
                self.jobs.cancel()
            self.gallery.close()
            self.gallery = None
            log.info("Gallery closed")
            return {"ok": True}

    def gallery_eject(self, force=False):
        """Close the Gallery and unmount the Memory card, also when the system mounted it."""
        self.gallery_close(force)
        if self.card_path:
            return {"ok": True}
        current = detect.mounts()
        for dev in detect.sony_partitions():
            if dev in current:
                detect.udisks("unmount", dev)
        log.info("Memory card ejected")
        return {"ok": True}

    def _need_gallery(self):
        if not self.gallery:
            raise RuntimeError("the Gallery is not open")
        return self.gallery

    def shot_json(self, shot):
        root = self.settings.get("import_folder")
        files = {k: {"name": cf["name"], "size": cf["size"]} for k, cf in shot["files"].items()}
        cf = shot_files_primary(shot)
        return {"id": shot["id"], "kind": shot["kind"], "name": shot["name"], "day": day_of(shot),
                "ratio": self.gallery.shape(shot), "v": f"{cf['size']}-{cf['time']:%Y%m%d%H%M%S}",
                "original": bool(self.gallery.original(shot)) if shot["kind"] == "photo" else False,
                "time": shot["time"].strftime("%Y-%m-%d %H:%M:%S"), "duration": shot.get("duration"),
                "files": files, "raw_only": shot["kind"] == "photo" and "JPG" not in shot["files"],
                **shot_state(shot, self.ilog, root)}

    def gallery_states(self, ids):
        """Import state of Shots already shown, so the page can update badges while an Import runs."""
        g, root = self._need_gallery(), self.settings.get("import_folder")
        out = {}
        for i in ids:
            try:
                out[i] = shot_state(g.get(i), self.ilog, root)
            except KeyError:
                pass
        return out

    def open_import_folder(self):
        folder = Path(self.settings.get("import_folder"))
        if not folder.is_dir():
            raise RuntimeError(f"the Import folder {folder} does not exist yet (it is created by the first Import)")
        apps.open_folder(folder, self.settings.get("folder_app"))
        return {"ok": True}

    def gallery_day(self, day):
        return [self.shot_json(s) for s in self._need_gallery().shots_of(day)]

    def gallery_import(self, ids, include_raw, again=False):
        g = self._need_gallery()
        if include_raw != self.settings.get("import_raw") and g.caps["raw"]:
            self.settings.update({"import_raw": bool(include_raw)})
        root = Path(self.settings.get("import_folder"))
        if root.exists() and not root.is_dir():
            raise RuntimeError("the Import folder is not a folder")
        if not root.exists() and not root.parent.exists():
            raise RuntimeError("Import folder not available")
        return self.jobs.start_import(g, [g.get(i) for i in ids], bool(include_raw), again)

    def cleanup_window(self, months):
        g = self._need_gallery()
        if not g.caps["delete"]:
            raise RuntimeError("Cleanup is only possible over USB (Mass Storage)")
        shots = g.all_shots()
        if not shots:
            return {"start": None, "end": None, "shots": []}
        start = min(s["time"] for s in shots)
        end = add_months(start, months)
        inside = sorted((s for s in shots if s["time"] < end), key=lambda s: s["time"])
        out = [self._with_backup(self.shot_json(s)) for s in inside]
        return {"start": start.strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d"), "months": months, "shots": out,
                "total_on_card": len(shots)}

    @staticmethod
    def _with_backup(j):
        """Add to a Shot's JSON whether it is Backed up and, if not, why."""
        j["backed_up"] = j["state"] == "imported" and j["copy"] == "ok"
        j["why"] = None if j["backed_up"] else (
            "Not imported" if j["state"] == "not" else
            "RAW not imported" if j["state"] == "partly" else
            "Import folder not available" if j["copy"] == "unavailable" else
            "PC copy missing" if j["copy"] == "missing" else "PC copy changed")
        return j

    def gallery_cleanup(self, ids):
        g = self._need_gallery()
        self.jobs.start_cleanup(g, [g.get(i) for i in ids])
        return {"ok": True}

    def gallery_delete_check(self, ids):
        """What deleting these Shots would remove, and which of them are not Backed up."""
        g = self._need_gallery()
        if not g.caps["delete"]:
            raise RuntimeError("Deleting needs the camera over USB (Mass Storage)")
        shots = [self._with_backup(self.shot_json(g.get(i))) for i in ids]
        shots.sort(key=lambda j: j["time"])
        return {"shots": [{k: j[k] for k in ("id", "name", "day", "kind", "backed_up", "why")}
                          | {"files": len(j["files"]), "size": sum(f["size"] for f in j["files"].values())}
                          for j in shots]}

    def gallery_delete(self, ids, not_backed_up=()):
        """Delete Shots chosen in the Gallery. Shots not Backed up are deleted only when listed in
        not_backed_up, which the user confirmed after the warning."""
        g = self._need_gallery()
        self.jobs.start_cleanup(g, [g.get(i) for i in ids], unprotected=set(not_backed_up), origin="gallery")
        return {"ok": True}

    def open_video(self, shot_id):
        path = self._need_gallery().local_path(self._need_gallery().get(shot_id))
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True}

    # ---- Remote

    def remote_open(self, workspace="remote"):
        """Open the camera session for the Remote or Stop motion Workspace. Moving between the two
        keeps the session, so the camera does not reconnect."""
        with self.lock:
            if not self.remote:
                choice = self._remote_connect(workspace)
                if not choice["ok"]:
                    return choice
            if workspace == "stopmotion" and not self.stopmotion:
                self.stopmotion = StopMotion(self.remote, self.settings.get("stopmotion_folder"), notify=self._notify_folder)
            elif workspace != "stopmotion" and self.stopmotion:
                self.stopmotion.detach()
                self.stopmotion = None
            self.remote_workspace = workspace
            return {"ok": True, "transport": self.remote.transport}

    def _remote_connect(self, workspace):
        if self.gallery:
            if self.jobs.busy():
                raise RuntimeError("an Import or Cleanup is still running in the Gallery")
            self.gallery.close()
            self.gallery = None
        choice = detect.for_workspace(workspace, detect.detect())
        if not choice["ok"]:
            return choice
        folder = self.settings.get("remote_folder")
        self.remote = UsbRemote(folder) if choice["transport"] == "usb" else WifiRemote(folder)
        log.info("camera session opened over %s for %s", choice["transport"], workspace)
        return choice

    def _remote_close(self):
        self.stopmotion = None
        self.remote_workspace = None
        if self.remote:
            self.remote.close()
            self.remote = None
            log.info("camera session closed")

    def remote_close(self):
        with self.lock:
            self._remote_close()
        return {"ok": True}

    def _notify_folder(self, title, body, folder):
        notify(title, body, urgent=folder is None, open_folder=folder, folder_app=self.settings.get("folder_app"))

    def _need_stopmotion(self):
        if not self.stopmotion:
            raise RuntimeError("the Stop motion Workspace is not open")
        return self.stopmotion

    def open_stopmotion_folder(self):
        sm = self._need_stopmotion()
        folder = sm.folder if sm.folder and sm.folder.is_dir() else sm.root
        folder.mkdir(parents=True, exist_ok=True)
        apps.open_folder(folder, self.settings.get("folder_app"))
        return {"ok": True}

    def _need_remote(self):
        if not self.remote:
            raise RuntimeError("the Remote is not open")
        return self.remote

    def shutdown(self):
        try:
            self.gallery_close(force=True)
        except Exception:
            pass
        self._remote_close()
        if self.previous_wifi:
            try:
                self.wifi_restore()
            except Exception as e:
                log.warning("could not restore Wi‑Fi: %s", e)


def pick_folder(start):
    r = subprocess.run(["yad", "--file", "--directory", "--title=Choose a folder", f"--filename={start}/",
                        "--width=800", "--height=600"], capture_output=True, text=True)
    return r.stdout.strip().rstrip("|") or None


def make_handler(app, server_ref):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, ctype, code=200, cache=False):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send(json.dumps(obj).encode(), "application/json", code)

        def image(self, data, versioned=False):
            if data is None:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            # URLs carry the file identity (?v=size-time), so the browser may keep them for good
            self.send_header("Cache-Control", "max-age=2592000, immutable" if versioned else "max-age=3600")
            self.end_headers()
            self.wfile.write(data)

        def send_file(self, path):
            size = path.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "max-age=2592000, immutable")
            self.end_headers()
            with open(path, "rb") as f:
                while chunk := f.read(1 << 20):
                    self.wfile.write(chunk)

        def stream(self):
            r = app._need_remote()
            if not isinstance(r, WifiRemote):
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            last = 0                                  # wait for the camera's first picture
            while app.remote is r and not r.stop.is_set():
                with r.frame_cond:
                    if not r.frame_cond.wait_for(lambda: r.frame is not None and r.frame_seq != last, timeout=5):
                        continue
                    frame, last = r.frame, r.frame_seq
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(frame)
                                 + frame + b"\r\n")

        def do_GET(self):
            app.last_seen = time.time()
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            p = url.path
            try:
                if p == "/":
                    self.send(PAGE["app.html"], "text/html; charset=utf-8")
                elif re.fullmatch(r"/[a-z]+\.(js|css|svg)", p) and p[1:] in PAGE:
                    self.send(PAGE[p[1:]], mimetypes.guess_type(p)[0] or "text/plain")
                elif p == "/api/ping":
                    self.send_json({"app": "sony-remote"})
                elif p == "/api/status":
                    self.send_json(app.status())
                elif p == "/api/settings":
                    self.send_json(app.settings.all())
                elif p == "/api/apps":
                    self.send_json(apps.list_apps())
                elif p == "/api/wifi":
                    self.send_json(app.wifi_info())
                elif p == "/api/gallery/days":
                    self.send_json({"days": app._need_gallery().days()})
                elif p == "/api/gallery/day":
                    self.send_json({"shots": app.gallery_day(q["day"])})
                elif p == "/api/gallery/thumb":
                    g = app._need_gallery()
                    self.image(g.thumbnail(g.get(q["id"])), "v" in q)
                elif p == "/api/gallery/preview":
                    g = app._need_gallery()
                    self.image(g.preview(g.get(q["id"])), "v" in q)
                elif p == "/api/gallery/original":
                    g = app._need_gallery()
                    path = g.original(g.get(q["id"]))
                    if not path:
                        return self.send_error(404)
                    self.send_file(Path(path))
                elif p == "/api/gallery/cleanup":
                    self.send_json(app.cleanup_window(int(q.get("months") or app.settings.get("cleanup_months"))))
                elif p == "/api/remote/state":
                    self.send_json(app._need_remote().snapshot())
                elif p == "/api/stopmotion/state":
                    self.send_json(app._need_stopmotion().snapshot())
                elif p == "/api/stopmotion/sessions":
                    self.send_json({"sessions": app._need_stopmotion().sessions(), "root": str(app._need_stopmotion().root)})
                elif p == "/api/stopmotion/session-thumb":
                    self.image(app._need_stopmotion().session_thumb(q["name"]))
                elif p == "/api/stopmotion/frame":
                    self.image(app._need_stopmotion().image(int(q["n"])), "v" in q)
                elif p == "/api/remote/stream":
                    self.stream()
                elif p == "/api/remote/image":
                    path = Path(q["path"]).resolve()
                    allowed = [Path(app.settings.get(k)).resolve() for k in ("remote_folder", "stopmotion_folder")]
                    if not any(path.is_relative_to(a) for a in allowed) or not path.is_file():
                        return self.send_error(404)
                    self.send(path.read_bytes(), "image/jpeg", cache=True)
                else:
                    self.send_error(404)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except KeyError as e:
                self.send_json({"error": f"unknown: {e}"}, 404)
            except Exception as e:
                log.warning("GET %s failed: %s", p, e)
                self.send_json({"error": str(e)}, 500)

        def do_POST(self):
            app.last_seen = time.time()
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            p = self.path
            routes = {
                "/api/settings": lambda: app.settings.update(body),
                "/api/pick-folder": lambda: {"path": pick_folder(app.settings.get(body["key"]))},
                "/api/wifi/connect": app.wifi_connect,
                "/api/wifi/restore": app.wifi_restore,
                "/api/gallery/open": app.gallery_open,
                "/api/gallery/close": lambda: app.gallery_close(bool(body.get("force"))),
                "/api/gallery/states": lambda: app.gallery_states(body.get("ids", [])),
                "/api/open-import-folder": app.open_import_folder,
                "/api/gallery/eject": lambda: app.gallery_eject(bool(body.get("force"))),
                "/api/gallery/rescan": lambda: (app._need_gallery().scan() if app.gallery.transport == "usb" else None) or {"ok": True},
                "/api/gallery/import": lambda: app.gallery_import(body.get("ids", []), body.get("include_raw", False),
                                                                  bool(body.get("again"))),
                "/api/gallery/cancel": lambda: app.jobs.cancel() or {"ok": True},
                "/api/gallery/cleanup": lambda: app.gallery_cleanup(body.get("ids", [])),
                "/api/gallery/delete-check": lambda: app.gallery_delete_check(body.get("ids", [])),
                "/api/gallery/delete": lambda: app.gallery_delete(body.get("ids", []), body.get("not_backed_up", [])),
                "/api/gallery/open-video": lambda: app.open_video(body["id"]),
                "/api/remote/open": app.remote_open,
                "/api/stopmotion/open": lambda: app.remote_open("stopmotion"),
                "/api/stopmotion/shoot": lambda: app._need_stopmotion().shoot(),
                "/api/stopmotion/remove": lambda: app._need_stopmotion().remove(int(body["n"])),
                "/api/stopmotion/new": lambda: app._need_stopmotion().new_session(body.get("name")),
                "/api/stopmotion/continue": lambda: app._need_stopmotion().continue_session(body["name"]),
                "/api/stopmotion/export": lambda: app._need_stopmotion().export(body["fps"], body["format"], body["height"]),
                "/api/stopmotion/open-folder": app.open_stopmotion_folder,
                "/api/remote/close": app.remote_close,
                "/api/remote/shoot": lambda: {"files": app._need_remote().shoot()},
                "/api/remote/set": lambda: app._need_remote().set(body["key"], int(body["value"])) or {"ok": True},
                "/api/remote/zoom": lambda: app._need_remote().zoom(body.get("direction"), body.get("movement")) or {"ok": True},
                "/api/quit": lambda: self.quit(bool(body.get("force"))),
            }
            if p not in routes:
                return self.send_error(404)
            try:
                self.send_json(routes[p]())
            except Exception as e:
                log.warning("POST %s failed: %s", p, e)
                self.send_json({"error": str(e)}, 400)

        def quit(self, force):
            if app.jobs.busy() and not force:
                raise RuntimeError("an Import or Cleanup is still running")
            threading.Thread(target=lambda: (time.sleep(0.3), server_ref[0].shutdown()), daemon=True).start()
            return {"ok": True}

    return Handler


def serve(app, port):
    server_ref = []
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, server_ref))
    server.daemon_threads = True
    server_ref.append(server)

    def idle_watch():
        while True:
            time.sleep(15)
            if time.time() - app.last_seen > IDLE_QUIT_SECONDS and not app.jobs.busy():
                log.info("window closed for %d s and nothing running: quitting", IDLE_QUIT_SECONDS)
                server.shutdown()
                return
    threading.Thread(target=idle_watch, daemon=True).start()
    return server
