"""Remote sessions: Wi-Fi (Smart Remote, Camera Remote API) and USB (PC Remote, PTP), behind one interface.

Both offer snapshot() in the same shape, so the page shows one layout with every control and disables
what the current Transport cannot do, with the reason.
"""
import json
import queue
import struct
import threading
import time
import urllib.request
from pathlib import Path

from . import detect, ptp
from .config import log

# ---------------------------------------------------------------- shared

def stamp_path(folder, name, when=None):
    when = when or time.localtime()
    target = Path(folder) / time.strftime("%Y", when) / time.strftime("%m", when)
    target.mkdir(parents=True, exist_ok=True)
    path, n = target / f"{time.strftime('%Y%m%d-%H%M%S', when)}_{name}", 2
    while path.exists():
        path, n = target / f"{time.strftime('%Y%m%d-%H%M%S', when)}_{n}_{name}", n + 1
    return path


def control(key, name, value=None, choices=None, editable=False, reason=None):
    return {"key": key, "name": name, "value": value, "choices": choices or [], "editable": editable,
            "reason": None if editable else reason}


class Session:
    transport = None

    def __init__(self, remote_folder):
        self.remote_folder = Path(remote_folder)
        self.lock = threading.Lock()
        self.shots = []                    # files saved during this session
        self.last_image = None             # path of the latest viewable image
        self.busy = False

    def target(self, name, when=None, preview=False):
        """Where a file from the camera is saved. The Stop motion Workspace replaces this."""
        return stamp_path(self.remote_folder / "previews" if preview else self.remote_folder, name, when)

    def _record(self, path, kind):
        shot = {"name": path.name, "path": str(path), "size": path.stat().st_size, "kind": kind, "time": time.time()}
        with self.lock:
            self.shots.append(shot)
            if kind in ("JPEG", "Preview"):
                self.last_image = str(path)
        log.info("remote: saved %s", path)
        return shot

    def shoot(self):
        with self.lock:
            if self.busy:
                raise RuntimeError("already shooting")
            self.busy = True
        try:
            return self._shoot()
        finally:
            with self.lock:
                self.busy = False


# ---------------------------------------------------------------- Wi-Fi: Smart Remote

class WifiRemote(Session):
    transport = "wifi"

    def __init__(self, remote_folder, endpoint=detect.REMOTE_API):
        super().__init__(remote_folder)
        self.endpoint = endpoint
        self.stop = threading.Event()
        self.state = {"connected": False, "error": None, "apis": [], "events": {}}
        self.frame, self.frame_seq, self.frame_time = None, 0, 0.0
        self.opened = time.time()
        self.frame_cond = threading.Condition()
        try:
            self.call("startRecMode")
        except RuntimeError:
            pass
        deadline = time.time() + 15                        # the method list grows for a few seconds
        while time.time() < deadline and "actTakePicture" not in self.call("getAvailableApiList")[0]:
            time.sleep(0.5)
        threading.Thread(target=self._events, daemon=True).start()
        threading.Thread(target=self._liveview, daemon=True).start()

    def call(self, method, params=None, timeout=10):
        body = json.dumps({"method": method, "params": params or [], "id": 1, "version": "1.0"}).encode()
        req = urllib.request.Request(self.endpoint, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
        if "error" in data:
            raise RuntimeError(f"camera error {data['error'][0]}: {data['error'][1]}")
        return data.get("result", [])

    def _events(self):
        while not self.stop.is_set():
            try:
                events = {}
                for item in self.call("getEvent", [False]):
                    for d in item if isinstance(item, list) else [item]:
                        if isinstance(d, dict) and "type" in d:
                            events[d["type"]] = d
                with self.lock:
                    self.state["events"].update(events)
                    if "availableApiList" in events:
                        self.state["apis"] = events["availableApiList"]["names"]
                    self.state.update(connected=True, error=None)
            except Exception as e:
                with self.lock:
                    self.state.update(connected=False, error=str(e))
            self.stop.wait(1)

    def _liveview(self):
        def read(s, n):
            buf = b""
            while len(buf) < n:
                chunk = s.read(n - len(buf))
                if not chunk:
                    raise EOFError("live view closed")
                buf += chunk
            return buf
        while not self.stop.is_set():
            try:
                with urllib.request.urlopen(self.call("startLiveview")[0], timeout=10) as s:
                    while not self.stop.is_set():
                        common, payload = read(s, 8), read(s, 128)
                        data = read(s, int.from_bytes(payload[4:7], "big"))
                        read(s, payload[7])
                        if common[1] == 0x01:
                            with self.frame_cond:
                                self.frame, self.frame_seq, self.frame_time = data, self.frame_seq + 1, time.time()
                                self.frame_cond.notify_all()
            except Exception as e:
                if not self.stop.is_set():
                    log.warning("live view interrupted: %s", e)
                    self.stop.wait(2)

    def snapshot(self):
        with self.lock:
            ev, apis = dict(self.state["events"]), list(self.state["apis"])
            st = {"connected": self.state["connected"], "error": self.state["error"]}
        get = lambda t, f: ev.get(t, {}).get(f)
        exp = ev.get("exposureCompensation") or {}
        step = {1: 1 / 3, 2: 1 / 2}.get(exp.get("stepIndexOfExposureCompensation"), 1 / 3)
        ev_value = f"{exp['currentExposureCompensation'] * step:+.1f} EV" if exp else None
        locked = "Locked by the camera over Wi‑Fi"
        timer = ev.get("selfTimer") or {}
        controls = [
            control("self_timer", "Self‑timer", timer.get("currentSelfTimer"),
                    [{"value": v, "label": f"{v} s" if v else "Off"} for v in timer.get("selfTimerCandidates", [])],
                    "setSelfTimer" in apis, "Not offered by the camera right now"),
            control("quality", "Quality", None, editable=False, reason="Not available over Wi‑Fi (USB only)"),
            control("drive", "Drive", None, editable=False, reason="Not available over Wi‑Fi (USB only)"),
            control("image_size", "Image size", None, editable=False, reason="Not available over Wi‑Fi (USB only)"),
            control("aspect", "Aspect ratio", None, editable=False, reason="Not available over Wi‑Fi (USB only)"),
            control("exposure_mode", "Mode", get("exposureMode", "currentExposureMode"), reason="Set on the camera's mode dial"),
            control("aperture", "Aperture", (f"f/{get('fNumber', 'currentFNumber')}" if get("fNumber", "currentFNumber") else None), reason=locked),
            control("shutter", "Shutter speed", get("shutterSpeed", "currentShutterSpeed"), reason=locked),
            control("iso", "ISO", get("isoSpeedRate", "currentIsoSpeedRate"), reason=locked),
            control("ev", "Exposure comp.", ev_value, reason=locked),
            control("white_balance", "White balance", get("whiteBalance", "currentWhiteBalanceMode"), reason=locked),
        ]
        return {**st, "transport": "wifi", "busy": self.busy,
                "liveview": {"available": True,                 # stalled: no picture for a few seconds
                             "stalled": time.time() - (self.frame_time or self.opened) > 5},
                "shutter": {"available": "actTakePicture" in apis},
                "zoom": {"available": "actZoom" in apis, "note": "Moves only power‑zoom lenses"},
                "controls": controls, "battery": None, "shots": self.shots[-30:], "last_image": self.last_image}

    def set(self, key, value):
        if key != "self_timer":
            raise RuntimeError("this setting cannot be changed over Wi‑Fi")
        self.call("setSelfTimer", [int(value)])

    def zoom(self, direction, movement):
        if direction not in ("in", "out") or movement not in ("start", "stop", "1shot"):
            raise ValueError("bad zoom request")
        self.call("actZoom", [direction, movement])

    def _shoot(self):
        method = "actTakePicture"
        while True:
            try:
                result = self.call(method, timeout=40)
                break
            except RuntimeError as e:
                if "40403" not in str(e):
                    raise
                method = "awaitTakePicture"
        url = result[0][0] if result and result[0] else None
        if not url:
            return []
        with urllib.request.urlopen(url, timeout=20) as r:
            data = r.read()
        name = url.split("?")[0].rsplit("/", 1)[-1] or "preview.jpg"
        path = self.target(name, preview=True)                    # the original stays on the Memory card
        path.write_bytes(data)
        return [self._record(path, "Preview")]

    def close(self):
        self.stop.set()
        try:
            self.call("stopLiveview", timeout=3)
        except Exception:
            pass


# ---------------------------------------------------------------- USB: PC Remote

QUALITY = {2: "Standard", 3: "Fine", 16: "RAW", 19: "RAW + JPEG"}
DRIVE = {1: "Single shot", 2: "Continuous Hi", 0x8012: "Continuous Lo", 0x8005: "Self‑timer 2 s",
         0x8004: "Self‑timer 10 s", 0x8008: "Self‑timer 10 s × 3", 0x8009: "Self‑timer 10 s × 5"}
EXPOSURE_MODE = {1: "Manual", 2: "Program", 3: "Aperture priority", 4: "Shutter priority",
                 0x8000: "Intelligent Auto", 0x8001: "Superior Auto"}
TIMER_SECONDS = {0x8005: 2, 0x8004: 10, 0x8008: 12, 0x8009: 14}
USB_SETTINGS = {"quality": (0x5004, "Quality", QUALITY), "drive": (0x5013, "Drive", DRIVE),
                "image_size": (0xD203, "Image size", {1: "L", 2: "M", 3: "S"}),
                "aspect": (0xD211, "Aspect ratio", {1: "3:2", 2: "16:9"})}


def _shutter(v):
    num, den = v >> 16, v & 0xFFFF
    return None if not v else (f'{num}"' if den == 1 else (f"1/{den}" if num == 1 else f'{num / den:g}"'))


class UsbRemote(Session):
    transport = "usb"

    def __init__(self, remote_folder):
        super().__init__(remote_folder)
        self.jobs = queue.Queue()
        self.props = {}
        self.state = {"connected": False, "error": None}
        self.dev = None
        self.ready = threading.Event()
        self.stopping = False
        threading.Thread(target=self._run, daemon=True).start()
        self.ready.wait(8)

    def submit(self, fn, timeout=120):
        done, box = threading.Event(), {}
        self.jobs.put((fn, box, done))
        if not done.wait(timeout):
            raise TimeoutError("camera did not answer")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def _run(self):
        while not self.stopping:
            try:
                self._connect()
                while not self.stopping:
                    try:
                        fn, box, done = self.jobs.get(timeout=1.0)
                    except queue.Empty:
                        self._refresh()
                        continue
                    try:
                        box["result"] = fn()
                    except ptp.PTPError as e:
                        box["error"] = e
                        raise
                    except Exception as e:
                        box["error"] = e
                    finally:
                        done.set()
            except Exception as e:
                with self.lock:
                    self.state.update(connected=False, error=str(e))
                if self.dev:
                    try:
                        if isinstance(e, ptp.PTPError):
                            self.dev.reset()          # a stalled camera only recovers after a USB reset
                        self.dev.close()
                    except Exception:
                        pass
                    self.dev = None
                self.ready.set()
                time.sleep(2)

    def _connect(self):
        self.dev = ptp.PTP()
        rc, _ = self.dev.transaction(0x1002, [1])
        if rc not in (ptp.OK, ptp.SESSION_ALREADY_OPEN):
            raise ptp.PTPError(f"OpenSession failed ({rc:#x})")
        for phase in (1, 2):
            self.dev.transaction(0x9201, [phase, 0, 0])
        self.dev.transaction(0x9202, [0xC8])
        self.dev.transaction(0x9201, [3, 0, 0])
        time.sleep(1)                                   # values fill in after connecting
        self._refresh()
        with self.lock:
            self.state.update(connected=True, error=None)
        self.ready.set()
        log.info("USB remote connected")

    def _refresh(self):
        rc, data = self.dev.transaction(0x9209)
        if rc != ptp.OK:
            raise ptp.PTPError(f"reading settings failed ({rc:#x})")
        props = ptp.parse_props(data)
        with self.lock:
            self.props = props
        return props

    def snapshot(self):
        with self.lock:
            props, st = self.props, dict(self.state)
        cur = lambda code: props.get(code, {}).get("current")
        controls = []
        for key, (code, name, labels) in USB_SETTINGS.items():
            p = props.get(code, {})
            controls.append(control(key, name, cur(code),
                                    [{"value": c, "label": labels.get(c, f"mode {c:#x}")} for c in p.get("choices", [])],
                                    bool(p) and p["writable"] and p["enabled"] == 1, "Locked by the camera in this mode"))
        controls.insert(0, control("self_timer", "Self‑timer", None, reason="Over USB use Drive › Self‑timer"))
        on_camera = "Change it on the camera (locked in this mode)"
        iso = cur(0xD21E)
        ev = cur(0x5010)
        controls += [
            control("exposure_mode", "Mode", EXPOSURE_MODE.get(cur(0x500E), f"{cur(0x500E):#x}" if cur(0x500E) else None),
                    reason="Set on the camera's mode dial"),
            control("aperture", "Aperture", f"f/{cur(0x5007) / 100:g}" if cur(0x5007) else None, reason=on_camera),
            control("shutter", "Shutter speed", _shutter(cur(0xD20D) or 0), reason=on_camera),
            control("iso", "ISO", ("AUTO" if iso and iso & 0xFFFFFF == 0xFFFFFF else (str(iso & 0xFFFFFF) if iso else None)),
                    reason=on_camera),
            control("ev", "Exposure comp.", f"{ev / 1000:+.1f} EV" if ev is not None else None, reason=on_camera),
            control("white_balance", "White balance", None, reason=on_camera),
        ]
        return {**st, "transport": "usb", "busy": self.busy,
                "liveview": {"available": False, "reason": "No live view over USB on this camera"},
                "shutter": {"available": st["connected"]},
                "zoom": {"available": False, "reason": "Not available over USB"},
                "controls": controls, "battery": cur(0xD218), "shots": self.shots[-30:], "last_image": self.last_image}

    def set(self, key, value):
        if key not in USB_SETTINGS:
            raise RuntimeError("this setting cannot be changed over USB")
        code = USB_SETTINGS[key][0]

        def apply():
            p = self.props[code]
            if not (p["writable"] and p["enabled"] == 1):
                raise RuntimeError("locked by the camera in this mode")
            if "choices" in p and value not in p["choices"]:
                raise ValueError("value not offered by the camera")
            rc, _ = self.dev.transaction(0x9205, [code], struct.pack("<" + ptp.TYPES[p["type"]], value))
            if rc != ptp.OK:
                raise RuntimeError(f"camera refused the setting ({rc:#x})")
            deadline = time.time() + 3                     # the camera takes a moment to apply it
            while time.time() < deadline:
                time.sleep(0.25)
                if self._refresh()[code]["current"] == value:
                    break
        self.submit(apply)

    def zoom(self, direction, movement):
        raise RuntimeError("zoom is not available over USB")

    def _press(self, code, value):
        rc, _ = self.dev.transaction(0x9207, [code], struct.pack("<H", value))
        if rc != ptp.OK:
            raise RuntimeError(f"camera refused control {code:#x} ({rc:#x})")

    def _shoot(self):
        def capture():
            timer = TIMER_SECONDS.get(self.props.get(0x5013, {}).get("current"), 0)
            self._press(0xD2C1, 2)
            time.sleep(0.5)
            try:
                self._press(0xD2C2, 2)
                time.sleep(0.2)
            finally:
                self._press(0xD2C2, 1)
                self._press(0xD2C1, 1)
            when, files, last = time.localtime(), [], time.time()
            deadline = time.time() + 20 + timer
            while time.time() < deadline:
                if self._refresh()[0xD215]["current"] & 0x8000:
                    files.append(self._download(when))
                    last = time.time()
                elif files and time.time() - last > 1.5:       # RAW + JPEG arrive back to back
                    break
                else:
                    time.sleep(0.25)
            if not files:
                raise RuntimeError("the camera did not deliver a picture (focus failed?)")
            return files
        return self.submit(capture)

    def _download(self, when):
        rc, info = self.dev.transaction(0x1008, [0xFFFFC001])
        if rc != ptp.OK:
            raise ptp.PTPError(f"GetObjectInfo failed ({rc:#x})")
        name = ptp.Reader(info[52:]).string() or "capture"
        rc, data = self.dev.transaction(0x1009, [0xFFFFC001], timeout=30000)
        if rc != ptp.OK:
            raise ptp.PTPError(f"download failed ({rc:#x})")
        path = self.target(name, when)
        path.write_bytes(data)
        return self._record(path, "RAW" if name.upper().endswith(".ARW") else "JPEG")

    def close(self):
        if self.dev:
            try:
                self.submit(lambda: self.dev.transaction(0x1003), timeout=3)
            except Exception:
                pass
        self.stopping = True
