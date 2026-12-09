#!/usr/bin/env python3
"""USB tethering for a Sony a6000: shoot from the browser, RAW and JPEG go straight to disk.

On the camera set USB Connection > PC Remote and plug it in, then run
    python3 sony_usb.py
and open http://localhost:8002 (it opens automatically).

Only the Python standard library and the system libusb (libusb-1.0) are needed.
Live view is not available over USB on this camera.
"""
import argparse
import ctypes as C
import json
import queue
import struct
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VID, PID = 0x054C, 0x094E          # Sony ILCE-6000
IFACE, EP_OUT, EP_IN = 0, 0x02, 0x81
DEFAULT_OUT = Path.home() / "Pictures" / "Sony" / "usb"
PAGE = Path(__file__).with_name("usb.html")

OK, SESSION_ALREADY_OPEN = 0x2001, 0x201E
CAPTURED = 0xFFFFC001                # object handle of a freshly captured file
HALF_PRESS, FULL_PRESS = 0xD2C1, 0xD2C2
PICTURES_READY = 0xD215

# ---------------------------------------------------------------- libusb / PTP

_lib = C.CDLL("libusb-1.0.so.0")
_lib.libusb_init.argtypes = [C.POINTER(C.c_void_p)]
_lib.libusb_open_device_with_vid_pid.restype = C.c_void_p
_lib.libusb_open_device_with_vid_pid.argtypes = [C.c_void_p, C.c_uint16, C.c_uint16]
for _name in ("libusb_close", "libusb_reset_device"):
    getattr(_lib, _name).argtypes = [C.c_void_p]
_lib.libusb_claim_interface.argtypes = [C.c_void_p, C.c_int]
_lib.libusb_release_interface.argtypes = [C.c_void_p, C.c_int]
_lib.libusb_bulk_transfer.argtypes = [C.c_void_p, C.c_ubyte, C.POINTER(C.c_ubyte), C.c_int,
                                      C.POINTER(C.c_int), C.c_uint]
_ctx = C.c_void_p()
_lib.libusb_init(C.byref(_ctx))

TYPES = {1: "b", 2: "B", 3: "h", 4: "H", 5: "i", 6: "I", 7: "q", 8: "Q"}


class PTPError(IOError):
    pass


class PTP:
    """Just enough PTP over USB bulk transfers for the Sony PC Remote protocol."""

    def __init__(self):
        self.h = _lib.libusb_open_device_with_vid_pid(_ctx, VID, PID)
        if not self.h:
            raise PTPError("camera not found: is it plugged in, with USB Connection set to PC Remote?")
        if _lib.libusb_claim_interface(self.h, IFACE) != 0:
            _lib.libusb_close(self.h)
            raise PTPError("cannot claim the camera (is another program such as gphoto2 using it?)")
        self.tid = 0
        self.buf = (C.c_ubyte * (1 << 20))()

    def close(self):
        _lib.libusb_release_interface(self.h, IFACE)
        _lib.libusb_close(self.h)

    def reset(self):
        _lib.libusb_reset_device(self.h)

    def _write(self, data):
        buf = (C.c_ubyte * len(data)).from_buffer_copy(data)
        n = C.c_int()
        rc = _lib.libusb_bulk_transfer(self.h, EP_OUT, buf, len(data), C.byref(n), 5000)
        if rc != 0:
            raise PTPError(f"USB write failed ({rc})")

    def _read_chunk(self, timeout):
        n = C.c_int()
        rc = _lib.libusb_bulk_transfer(self.h, EP_IN, self.buf, len(self.buf), C.byref(n), timeout)
        if rc != 0:
            raise PTPError(f"USB read failed ({rc})")
        return bytes(self.buf[:n.value])

    def _read_container(self, timeout):
        data = self._read_chunk(timeout)
        length = struct.unpack_from("<I", data)[0]
        parts, got = [data], len(data)
        while got < length:
            chunk = self._read_chunk(timeout)
            parts.append(chunk)
            got += len(chunk)
        data = b"".join(parts)
        ctype, code = struct.unpack_from("<HH", data, 4)
        return ctype, code, data[12:length]

    def transaction(self, op, params=(), data_out=None, timeout=10000):
        self.tid += 1
        self._write(struct.pack("<IHHI", 12 + 4 * len(params), 1, op, self.tid)
                    + b"".join(struct.pack("<I", p) for p in params))
        if data_out is not None:
            self._write(struct.pack("<IHHI", 12 + len(data_out), 2, op, self.tid) + data_out)
        payload = b""
        while True:
            ctype, code, body = self._read_container(timeout)
            if ctype == 2:
                payload = body
            elif ctype == 3:
                return code, payload


class Reader:
    def __init__(self, data):
        self.d, self.i = data, 0

    def take(self, fmt):
        v = struct.unpack_from("<" + fmt, self.d, self.i)
        self.i += struct.calcsize("<" + fmt)
        return v[0] if len(v) == 1 else v

    def string(self):
        n = self.take("B")
        s = self.d[self.i:self.i + 2 * n].decode("utf-16-le").rstrip("\x00")
        self.i += 2 * n
        return s

    def value(self, dtype):
        if dtype == 0xFFFF:
            return self.string()
        if dtype & 0x4000:
            return [self.take(TYPES[dtype & 0xFF]) for _ in range(self.take("I"))]
        return self.take(TYPES[dtype])


def parse_props(data):
    """Sony SDIO_GetAllExtDevicePropInfo: every setting with its value and choices."""
    r = Reader(data)
    count = r.take("I")
    r.take("I")
    props = {}
    for _ in range(count):
        code, dtype, writable, enabled = r.take("HHBB")
        r.value(dtype)                                  # factory default
        p = {"type": dtype, "writable": bool(writable), "enabled": enabled, "current": r.value(dtype)}
        form = r.take("B")
        if form == 1:
            p["range"] = [r.value(dtype) for _ in range(3)]
        elif form == 2:
            p["choices"] = [r.value(dtype) for _ in range(r.take("H"))]
        props[code] = p
    return props


# ---------------------------------------------------------------- labels

QUALITY = {2: "Standard", 3: "Fine", 16: "RAW", 19: "RAW + JPEG"}
IMAGE_SIZE = {1: "L", 2: "M", 3: "S"}
ASPECT = {1: "3:2", 2: "16:9"}
DRIVE = {1: "Single shot", 2: "Continuous Hi", 0x8012: "Continuous Lo", 0x8005: "Self‑timer 2 s",
         0x8004: "Self‑timer 10 s", 0x8008: "Self‑timer 10 s × 3", 0x8009: "Self‑timer 10 s × 5"}
EXPOSURE_MODE = {1: "Manual", 2: "Program", 3: "Aperture priority", 4: "Shutter priority",
                 0x8000: "Intelligent Auto", 0x8001: "Superior Auto"}
SELF_TIMER_SECONDS = {0x8005: 2, 0x8004: 10, 0x8008: 12, 0x8009: 14}

# settings shown as drop-downs: code -> (name, labels)
SETTINGS = {0x5004: ("Quality", QUALITY), 0x5013: ("Drive", DRIVE),
            0xD203: ("Image size", IMAGE_SIZE), 0xD211: ("Aspect ratio", ASPECT)}


def fmt_aperture(v):
    return f"f/{v / 100:g}" if v else None


def fmt_shutter(v):
    num, den = v >> 16, v & 0xFFFF
    if not v:
        return None
    if den == 1:
        return f'{num}"'
    return f"{num}/{den}" if num == 1 else f'{num / den:g}"'


def fmt_iso(v):
    return "AUTO" if v & 0xFFFFFF == 0xFFFFFF else (str(v & 0xFFFFFF) if v else None)


def fmt_ev(v):
    return f"{v / 1000:+.1f} EV".replace("+0.0", "±0.0")


# ---------------------------------------------------------------- camera worker

class UsbCamera:
    """Owns the USB connection in one thread; everything else submits jobs to it."""

    def __init__(self, out_dir):
        self.out_dir = Path(out_dir)
        self.jobs = queue.Queue()
        self.lock = threading.Lock()
        self.ptp = None
        self.props = {}
        self.state = {"connected": False, "error": None, "busy": False, "shots": [], "preview": None}
        threading.Thread(target=self._run, daemon=True).start()

    # public API (any thread)

    def submit(self, fn, timeout=90):
        done, box = threading.Event(), {}
        self.jobs.put((fn, box, done))
        if not done.wait(timeout):
            raise TimeoutError("camera did not answer")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def snapshot(self):
        with self.lock:
            s = dict(self.state)
            props = self.props
        s["shots"] = s["shots"][-30:]
        s["settings"] = []
        for code, (name, labels) in SETTINGS.items():
            p = props.get(code)
            if not p:
                continue
            s["settings"].append({
                "code": code, "name": name, "current": p["current"],
                "editable": p["writable"] and p["enabled"] == 1,
                "choices": [{"value": c, "label": labels.get(c, f"mode {c:#x}")} for c in p.get("choices", [])]})
        get = lambda code: props.get(code, {}).get("current")
        s["info"] = {
            "mode": EXPOSURE_MODE.get(get(0x500E), f"{get(0x500E):#x}" if get(0x500E) else None),
            "aperture": fmt_aperture(get(0x5007) or 0),
            "shutter": fmt_shutter(get(0xD20D) or 0),
            "iso": fmt_iso(get(0xD21E) or 0),
            "ev": fmt_ev(get(0x5010)) if get(0x5010) is not None else None,
            "battery": get(0xD218),
        }
        return s

    def shoot(self):
        with self.lock:
            if self.state["busy"]:
                raise RuntimeError("already shooting")
            self.state["busy"] = True
        try:
            return self.submit(self._capture, timeout=120)
        finally:
            with self.lock:
                self.state["busy"] = False

    def close(self):
        """End the camera session cleanly (on quit)."""
        if self.ptp:
            try:
                self.submit(lambda: self.ptp.transaction(0x1003), timeout=3)   # CloseSession
            except Exception:
                pass

    def set_setting(self, code, value):
        if code not in SETTINGS:
            raise ValueError("unknown setting")
        return self.submit(lambda: self._set(code, value))

    # worker thread

    def _run(self):
        while True:
            try:
                self._connect()
                while True:
                    try:
                        fn, box, done = self.jobs.get(timeout=1.0)
                    except queue.Empty:
                        self._refresh()
                        continue
                    try:
                        box["result"] = fn()
                    except PTPError as e:
                        box["error"] = e
                        raise
                    except Exception as e:
                        box["error"] = e
                    finally:
                        done.set()
            except Exception as e:
                with self.lock:
                    self.state.update(connected=False, error=str(e))
                self._disconnect(reset=isinstance(e, PTPError) and self.ptp is not None)
                time.sleep(2)

    def _connect(self):
        self.ptp = PTP()
        rc, _ = self.ptp.transaction(0x1002, [1])                # OpenSession
        if rc not in (OK, SESSION_ALREADY_OPEN):
            raise PTPError(f"OpenSession failed ({rc:#x})")
        for phase in (1, 2):
            self.ptp.transaction(0x9201, [phase, 0, 0])           # Sony SDIO_Connect
        self.ptp.transaction(0x9202, [0xC8])                      # SDIO_GetExtDeviceInfo
        self.ptp.transaction(0x9201, [3, 0, 0])
        time.sleep(1)                                             # values fill in after connecting
        self._refresh()
        with self.lock:
            self.state.update(connected=True, error=None)
        print("camera connected")

    def _disconnect(self, reset):
        if self.ptp:
            try:
                if reset:            # a stalled camera only recovers after a USB reset
                    self.ptp.reset()
                self.ptp.close()
            except Exception:
                pass
        self.ptp = None

    def _refresh(self):
        rc, data = self.ptp.transaction(0x9209)                  # SDIO_GetAllExtDevicePropInfo
        if rc != OK:
            raise PTPError(f"reading settings failed ({rc:#x})")
        props = parse_props(data)
        with self.lock:
            self.props = props
        return props

    def _control(self, code, value):                             # SDIO_ControlDevice (buttons)
        rc, _ = self.ptp.transaction(0x9207, [code], struct.pack("<H", value))
        if rc != OK:
            raise RuntimeError(f"camera refused control {code:#x} ({rc:#x})")

    def _set(self, code, value):                                 # SDIO_SetExtDevicePropValue
        p = self.props[code]
        if not (p["writable"] and p["enabled"] == 1):
            raise RuntimeError("this setting cannot be changed in the current camera mode")
        if "choices" in p and value not in p["choices"]:
            raise ValueError("value not offered by the camera")
        rc, _ = self.ptp.transaction(0x9205, [code], struct.pack("<" + TYPES[p["type"]], value))
        if rc != OK:
            raise RuntimeError(f"camera refused the setting ({rc:#x})")
        deadline = time.time() + 3                               # the camera takes a moment to apply it
        while time.time() < deadline:
            time.sleep(0.25)
            current = self._refresh()[code]["current"]
            if current == value:
                break
        return current

    def _capture(self):
        timer = SELF_TIMER_SECONDS.get(self.props.get(0x5013, {}).get("current"), 0)
        self._control(HALF_PRESS, 2)
        time.sleep(0.5)
        try:
            self._control(FULL_PRESS, 2)
            time.sleep(0.2)
        finally:
            self._control(FULL_PRESS, 1)
            self._control(HALF_PRESS, 1)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        files, last = [], time.time()
        deadline = time.time() + 20 + timer
        while time.time() < deadline:
            if self._refresh()[PICTURES_READY]["current"] & 0x8000:
                files.append(self._download(stamp))
                last = time.time()
            elif files and time.time() - last > 1.5:            # RAW+JPEG pairs arrive back to back
                break
            else:
                time.sleep(0.25)
        if not files:
            raise RuntimeError("the camera did not deliver a picture (focus failed?)")
        return files

    def _download(self, stamp):
        rc, info = self.ptp.transaction(0x1008, [CAPTURED])      # GetObjectInfo
        if rc != OK:
            raise PTPError(f"GetObjectInfo failed ({rc:#x})")
        name = Reader(info[52:]).string() or "capture"
        rc, data = self.ptp.transaction(0x1009, [CAPTURED], timeout=30000)   # GetObject
        if rc != OK:
            raise PTPError(f"download failed ({rc:#x})")
        folder = self.out_dir / time.strftime("%Y-%m-%d")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{stamp}_{name}"                        # camera numbering restarts each session
        n = 1
        while path.exists():
            path = folder / f"{stamp}_{n}_{name}"
            n += 1
        path.write_bytes(data)
        shot = {"name": path.name, "path": str(path.relative_to(self.out_dir)), "size": len(data),
                "kind": "RAW" if name.upper().endswith(".ARW") else "JPEG", "time": time.time()}
        with self.lock:
            self.state["shots"].append(shot)
            if shot["kind"] == "JPEG":
                self.state["preview"] = shot["path"]
        print(f"saved {path} ({len(data) / 1e6:.1f} MB)")
        return shot


# ---------------------------------------------------------------- web server

def make_handler(cam):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, content_type, code=200):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send(json.dumps(obj).encode(), "application/json", code)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/":
                self.send(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/api/state":
                self.send_json(cam.snapshot())
            elif url.path == "/file":
                rel = parse_qs(url.query).get("path", [""])[0]
                path = (cam.out_dir / rel).resolve()
                if not path.is_relative_to(cam.out_dir.resolve()) or not path.is_file():
                    return self.send_error(404)
                kind = "image/jpeg" if path.suffix.upper() in (".JPG", ".JPEG") else "application/octet-stream"
                self.send(path.read_bytes(), kind)
            else:
                self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            try:
                if self.path == "/api/shoot":
                    self.send_json({"files": cam.shoot()})
                elif self.path == "/api/set":
                    self.send_json({"current": cam.set_setting(int(body["code"]), int(body["value"]))})
                else:
                    self.send_error(404)
            except Exception as e:
                self.send_json({"error": str(e)}, 400)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="USB tethering for Sony cameras in PC Remote mode")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help=f"download folder (default {DEFAULT_OUT})")
    parser.add_argument("--port", type=int, default=8002, help="local web port")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    cam = UsbCamera(args.out)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(cam))
    server.daemon_threads = True
    url = f"http://localhost:{args.port}"
    print(f"Ready: {url}   saving to {args.out}   Ctrl+C to quit")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        cam.close()


if __name__ == "__main__":
    main()
