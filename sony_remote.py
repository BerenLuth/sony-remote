#!/usr/bin/env python3
"""Sony a6000 Wi-Fi remote: live view, shutter, zoom and self-timer in a browser.

Connect this PC to the camera's Wi-Fi (camera running Smart Remote), then run
    python3 sony_remote.py
and open http://localhost:8000 (it opens automatically).

Only the Python standard library is used.
"""
import argparse
import json
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_ENDPOINT = "http://192.168.122.1:8080/sony/camera"
INDEX_HTML = Path(__file__).with_name("index.html")
LONG_SHOOTING = 40403  # camera still busy: poll awaitTakePicture


class CameraError(Exception):
    def __init__(self, code, message):
        super().__init__(f"camera error {code}: {message}")
        self.code = code


class Camera:
    """Thin JSON-RPC client for the Sony Camera Remote API."""

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self._next_id = 0
        self._id_lock = threading.Lock()

    def call(self, method, params=None, timeout=10):
        with self._id_lock:
            self._next_id += 1
            req_id = self._next_id
        body = json.dumps({"method": method, "params": params or [],
                           "id": req_id, "version": "1.0"}).encode()
        req = urllib.request.Request(self.endpoint, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
        if "error" in data:
            raise CameraError(*data["error"][:2])
        return data.get("result", [])


def read_exact(stream, n):
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            raise EOFError("live view stream closed")
        buf += chunk
    return buf


class Remote:
    """Keeps camera state and the latest live view frame up to date."""

    def __init__(self, cam):
        self.cam = cam
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.shoot_lock = threading.Lock()
        self.state = {
            "connected": False, "error": None, "apis": [], "cameraStatus": None,
            "selfTimer": None, "selfTimerCandidates": [], "exposure": None,
            "zoom": None, "lastShot": None, "info": {},
        }
        self.postview_url = None
        self.frame = None
        self.frame_seq = 0
        self.frame_cond = threading.Condition()

    # lifecycle

    def start(self):
        try:
            self.cam.call("startRecMode")
        except CameraError:
            pass  # already in remote shooting mode
        # The full API list appears a few seconds after startRecMode.
        deadline = time.time() + 15
        while time.time() < deadline:
            apis = self.cam.call("getAvailableApiList")[0]
            if "startLiveview" in apis and "actTakePicture" in apis:
                break
            time.sleep(0.5)
        threading.Thread(target=self._event_loop, daemon=True).start()
        threading.Thread(target=self._liveview_loop, daemon=True).start()

    def close(self):
        self.stop.set()
        try:
            self.cam.call("stopLiveview", timeout=3)
        except Exception:
            pass

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    # background loops

    def _event_loop(self):
        while not self.stop.is_set():
            try:
                self._apply_events(self.cam.call("getEvent", [False]))
                self._fill_missing()
                with self.lock:
                    self.state.update(connected=True, error=None)
            except Exception as e:
                with self.lock:
                    self.state.update(connected=False, error=str(e))
            self.stop.wait(1)

    def _apply_events(self, items):
        events = {}
        for item in items:
            for d in item if isinstance(item, list) else [item]:
                if isinstance(d, dict) and "type" in d:
                    events[d["type"]] = d
        with self.lock:
            s = self.state
            if "availableApiList" in events:
                s["apis"] = events["availableApiList"]["names"]
            if "cameraStatus" in events:
                s["cameraStatus"] = events["cameraStatus"]["cameraStatus"]
            if "selfTimer" in events:
                e = events["selfTimer"]
                s["selfTimer"] = e.get("currentSelfTimer")
                s["selfTimerCandidates"] = e.get("selfTimerCandidates", [])
            if "exposureCompensation" in events:
                e = events["exposureCompensation"]
                s["exposure"] = exposure_info(
                    e["currentExposureCompensation"], e["maxExposureCompensation"],
                    e["minExposureCompensation"], e["stepIndexOfExposureCompensation"])
            if "zoomInformation" in events:
                pos = events["zoomInformation"].get("zoomPosition", -1)
                s["zoom"] = pos if pos >= 0 else None
            # read-only shooting info shown under the live view
            info_fields = {"exposureMode": "currentExposureMode", "fNumber": "currentFNumber",
                           "shutterSpeed": "currentShutterSpeed", "isoSpeedRate": "currentIsoSpeedRate",
                           "whiteBalance": "currentWhiteBalanceMode"}
            for etype, field in info_fields.items():
                if etype in events:
                    s["info"] = {**s["info"], etype: events[etype].get(field)}

    def _fill_missing(self):
        """Ask directly for values the event feed did not include."""
        with self.lock:
            apis = self.state["apis"]
            need_timer = self.state["selfTimer"] is None and "getAvailableSelfTimer" in apis
            need_ev = self.state["exposure"] is None and "getAvailableExposureCompensation" in apis
        if need_timer:
            current, candidates = self.cam.call("getAvailableSelfTimer")[:2]
            with self.lock:
                self.state.update(selfTimer=current, selfTimerCandidates=candidates)
        if need_ev:
            current, max_, min_, step = self.cam.call("getAvailableExposureCompensation")[:4]
            with self.lock:
                self.state["exposure"] = exposure_info(current, max_, min_, step)

    def _liveview_loop(self):
        while not self.stop.is_set():
            try:
                url = self.cam.call("startLiveview")[0]
                with urllib.request.urlopen(url, timeout=10) as stream:
                    while not self.stop.is_set():
                        common = read_exact(stream, 8)      # 0xFF, type, seq, timestamp
                        if common[0] != 0xFF:
                            raise IOError("unexpected live view header")
                        payload = read_exact(stream, 128)   # start code, size, padding
                        size = int.from_bytes(payload[4:7], "big")
                        data = read_exact(stream, size)
                        read_exact(stream, payload[7])
                        if common[1] == 0x01:               # JPEG frame
                            with self.frame_cond:
                                self.frame = data
                                self.frame_seq += 1
                                self.frame_cond.notify_all()
            except Exception as e:
                if not self.stop.is_set():
                    print(f"live view interrupted ({e}), retrying", file=sys.stderr)
                    self.stop.wait(2)

    # actions

    def shoot(self):
        if not self.shoot_lock.acquire(blocking=False):
            raise RuntimeError("already shooting")
        try:
            method = "actTakePicture"
            while True:
                try:
                    result = self.cam.call(method, timeout=40)  # self-timer blocks the call
                    break
                except CameraError as e:
                    if e.code != LONG_SHOOTING:
                        raise
                    method = "awaitTakePicture"
            self.postview_url = result[0][0] if result and result[0] else None
            with self.lock:
                self.state["lastShot"] = time.time()
            return self.postview_url
        finally:
            self.shoot_lock.release()

    def zoom(self, direction, movement):
        if direction not in ("in", "out") or movement not in ("start", "stop", "1shot"):
            raise ValueError("bad zoom request")
        self.cam.call("actZoom", [direction, movement])

    def set_self_timer(self, seconds):
        seconds = int(seconds)
        self.cam.call("setSelfTimer", [seconds])
        with self.lock:
            self.state["selfTimer"] = seconds


def exposure_info(index, max_index, min_index, step_index):
    step = {1: 1 / 3, 2: 1 / 2}.get(step_index, 1 / 3)
    return {"ev": round(index * step, 2), "min": round(min_index * step, 2),
            "max": round(max_index * step, 2)}


def make_handler(remote):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def send_bytes(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self.send_bytes(INDEX_HTML.read_bytes(), "text/html; charset=utf-8")
            elif path == "/state":
                self.send_json(remote.snapshot())
            elif path == "/stream":
                self.stream()
            elif path == "/postview" and remote.postview_url:
                with urllib.request.urlopen(remote.postview_url, timeout=10) as r:
                    self.send_bytes(r.read(), "image/jpeg")
            else:
                self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            try:
                if self.path == "/api/shoot":
                    self.send_json({"ok": True, "postview": bool(remote.shoot())})
                elif self.path == "/api/zoom":
                    remote.zoom(body.get("direction"), body.get("movement"))
                    self.send_json({"ok": True})
                elif self.path == "/api/selftimer":
                    remote.set_self_timer(body.get("seconds", 0))
                    self.send_json({"ok": True})
                else:
                    self.send_error(404)
            except Exception as e:
                self.send_json({"error": str(e)}, 502 if isinstance(e, CameraError) else 400)

        def stream(self):
            """Multipart MJPEG: works in an <img>, in OBS and in ffplay/mpv."""
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            last = -1
            try:
                while not remote.stop.is_set():
                    with remote.frame_cond:
                        if not remote.frame_cond.wait_for(lambda: remote.frame_seq != last, timeout=5):
                            continue
                        frame, last = remote.frame, remote.frame_seq
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
                                     % len(frame) + frame + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Browser remote for Sony cameras over Wi-Fi")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="camera API URL")
    parser.add_argument("--port", type=int, default=8000, help="local web port")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    cam = Camera(args.endpoint)
    try:
        cam.call("getVersions", timeout=5)
    except Exception as e:
        sys.exit(f"Cannot reach the camera at {args.endpoint}: {e}\n"
                 "Is this PC on the camera's Wi-Fi, with Smart Remote running on the camera?")

    remote = Remote(cam)
    print("Camera found, starting remote mode...")
    remote.start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(remote))
    server.daemon_threads = True
    url = f"http://localhost:{args.port}"
    print(f"Ready: {url}   (stream only: {url}/stream)   Ctrl+C to quit")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        remote.close()


if __name__ == "__main__":
    main()
