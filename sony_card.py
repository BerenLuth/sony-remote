#!/usr/bin/env python3
"""Browse a Sony camera's card over USB (Mass Storage) and copy chosen photos and videos to the PC.

On the camera set USB Connection > Mass Storage and plug it in, then run
    python3 sony_card.py
and open http://localhost:8003 (it opens automatically).

The camera is found by its USB ID and its card is mounted read-only through udisks
(no root needed). Any card folder works too: python3 sony_card.py --path /run/media/me/disk
Shows JPEG and RAW (.ARW) photos and XAVC S / MP4 / AVCHD videos.
Only the Python standard library is used (plus udisksctl for mounting).
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SONY_VENDOR = "054c"
DEFAULT_OUT = Path.home() / "Pictures" / "Sony"
PAGE = Path(__file__).with_name("card.html")
PHOTO_EXT = {".JPG": "JPG", ".JPEG": "JPG", ".ARW": "RAW"}
VIDEO_TYPES = {".MP4": "video/mp4", ".MTS": "video/mp2t"}


# ---------------------------------------------------------------- finding the card

def mounts():
    """Mounted block devices: {device: mountpoint}."""
    out = {}
    for line in Path("/proc/mounts").read_text().splitlines():
        dev, mnt = line.split()[:2]
        out[dev] = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1), 8)), mnt)
    return out


def sony_partitions():
    """Partitions of USB disks made by Sony: [(device, product name)]."""
    found = []
    for blk in sorted(Path("/sys/block").glob("sd*")):
        dev = (blk / "device").resolve()
        usb = next((p for p in [dev, *dev.parents] if (p / "idVendor").exists()), None)
        if not usb or (usb / "idVendor").read_text().strip() != SONY_VENDOR:
            continue
        product = (usb / "product").read_text().strip() if (usb / "product").exists() else "Sony"
        parts = sorted(blk.glob(blk.name + "[0-9]*")) or [blk]
        found += [(f"/dev/{p.name}", product) for p in parts]
    return found


def find_card():
    """Mount (read-only) the Sony camera's card if needed and return (root, device, product)."""
    partitions = sony_partitions()
    if not partitions:
        raise RuntimeError("no Sony camera found: is it plugged in with USB Connection set to Mass Storage?")
    mounted = mounts()
    for dev, product in partitions:
        mnt = mounted.get(dev)
        if not mnt:
            r = subprocess.run(["udisksctl", "mount", "-b", dev, "-o", "ro"], capture_output=True, text=True)
            m = re.search(r" at (.+?)\.?$", r.stdout.strip())
            if r.returncode != 0 or not m:
                continue
            mnt = m.group(1)
        root = Path(mnt)
        if (root / "DCIM").is_dir() or (root / "PRIVATE").is_dir():
            return root, dev, product
    raise RuntimeError("found the camera but no card with photos on it")


# ---------------------------------------------------------------- reading the card

def camera_time(path):
    """The camera stores its local clock; Linux shows it as if it were UTC."""
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(tzinfo=None)


def embedded_jpegs(path, tiff_offset=None):
    """JPEGs referenced from the TIFF IFD chain (Exif thumbnail, ARW previews) and the photo's
    orientation: ([(offset, length)], orientation)."""
    with open(path, "rb") as f:
        head = f.read(256 * 1024)
    if tiff_offset is None:                      # JPEG: TIFF block inside the Exif APP1 segment
        i = head.find(b"Exif\x00\x00")
        if i < 0:
            return [], 1
        tiff_offset = i + 6
    base = tiff_offset
    end = "<" if head[base:base + 2] == b"II" else ">"
    found, ifd, seen, orientation = [], struct.unpack_from(end + "I", head, base + 4)[0], set(), None
    while ifd and ifd not in seen and base + ifd + 2 <= len(head):
        seen.add(ifd)
        n = struct.unpack_from(end + "H", head, base + ifd)[0]
        if base + ifd + 2 + 12 * n + 4 > len(head):
            break
        tags = {}
        for k in range(n):
            tag, typ, _, val = struct.unpack_from(end + "HHII", head, base + ifd + 2 + 12 * k)
            if tag == 0x112 and orientation is None:                 # SHORT stored in the value field
                orientation = struct.unpack_from(end + "H", head, base + ifd + 2 + 12 * k + 8)[0]
            tags[tag] = val
        if 0x201 in tags and 0x202 in tags:
            found.append((base + tags[0x201], tags[0x202]))
        ifd = struct.unpack_from(end + "I", head, base + ifd + 2 + 12 * n)[0]
    return found, orientation or 1


def with_orientation(jpeg, orientation):
    """Add a tiny Exif block with the orientation so browsers show portrait shots upright."""
    if orientation in (None, 1) or jpeg[:2] != b"\xff\xd8":
        return jpeg
    tiff = b"MM\x00\x2a" + struct.pack(">IH", 8, 1) + struct.pack(">HHIHH", 0x112, 3, 1, orientation, 0) + b"\0" * 4
    app1 = b"Exif\x00\x00" + tiff
    return jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + jpeg[2:]


def read_slice(path, offset, length):
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(length)


def video_duration(xml_path):
    """Seconds, from the XAVC S sidecar (<Duration> frames, <LtcChangeTable> frame rate)."""
    try:
        root = ET.parse(xml_path).getroot()
        ns = {"m": root.tag.split("}")[0].strip("{")}
        frames = int(root.find("m:Duration", ns).get("value"))
        ltc = root.find("m:LtcChangeTable", ns)
        fps = int(ltc.get("tcFps")) * (2 if ltc.get("halfStep") == "true" else 1)
        return round(frames / fps, 2)
    except Exception:
        return None


class Card:
    def __init__(self, root, out_dir):
        self.root = Path(root)
        self.out_dir = Path(out_dir)
        self.items = {}
        self.lock = threading.Lock()
        self.job = {"running": False, "queue": [], "done": 0, "failed": 0, "total": 0, "current": None,
                    "bytes_done": 0, "bytes_total": 0, "errors": [], "skipped": 0}
        self.job_cond = threading.Condition()
        threading.Thread(target=self._copy_worker, daemon=True).start()

    # scanning

    def scan(self):
        items = {}
        for folder in sorted((self.root / "DCIM").glob("*")) if (self.root / "DCIM").is_dir() else []:
            if not folder.is_dir():
                continue
            for f in sorted(folder.iterdir()):
                kind = PHOTO_EXT.get(f.suffix.upper())
                if not kind or not f.is_file():
                    continue
                key = f"photo:{folder.name}/{f.stem}"
                it = items.setdefault(key, {"id": key, "kind": "photo", "name": f.stem, "files": {}})
                it["files"][kind] = f
        clip = self.root / "PRIVATE" / "M4ROOT" / "CLIP"          # XAVC S
        for f in sorted(clip.glob("*.MP4")) if clip.is_dir() else []:
            thumb = self.root / "PRIVATE" / "M4ROOT" / "THMBNL" / f"{f.stem}T01.JPG"
            items[f"video:{f.stem}"] = {"id": f"video:{f.stem}", "kind": "video", "name": f.stem,
                                        "files": {"VIDEO": f}, "thumb": thumb if thumb.exists() else None,
                                        "duration": video_duration(clip / f"{f.stem}M01.XML")}
        others = list((self.root / "MP_ROOT").glob("*/*.MP4")) + \
            list((self.root / "PRIVATE" / "AVCHD" / "BDMV" / "STREAM").glob("*.MTS"))
        for f in sorted(others):                                  # MP4 and AVCHD recordings
            thm = f.with_suffix(".THM")
            items[f"video:{f.parent.name}/{f.stem}"] = {
                "id": f"video:{f.parent.name}/{f.stem}", "kind": "video", "name": f.stem,
                "files": {"VIDEO": f}, "thumb": thm if thm.exists() else None, "duration": None}
        for it in items.values():
            first = next(iter(it["files"].values()))
            it["time"] = camera_time(first)
            it["sizes"] = {k: f.stat().st_size for k, f in it["files"].items()}
        with self.lock:
            self.items = items
        return len(items)

    def days(self):
        days = {}
        for it in self.items.values():
            d = days.setdefault(it["time"].strftime("%Y-%m-%d"), {"photos": 0, "videos": 0})
            d["photos" if it["kind"] == "photo" else "videos"] += 1
        return [{"day": k, **v} for k, v in sorted(days.items(), reverse=True)]

    def day_items(self, day):
        its = sorted((it for it in self.items.values() if it["time"].strftime("%Y-%m-%d") == day),
                     key=lambda it: (it["time"], it["name"]))
        return [self.public(it) for it in its]

    def public(self, it):
        return {"id": it["id"], "kind": it["kind"], "name": it["name"],
                "time": it["time"].strftime("%Y-%m-%d %H:%M:%S"), "duration": it.get("duration"),
                "files": {k: {"size": it["sizes"][k], "file": f.name, "saved": self.is_saved(it, k)}
                          for k, f in it["files"].items()}}

    # images

    def thumbnail(self, item_id):
        it = self.items[item_id]
        if it["kind"] == "video":
            return it["thumb"].read_bytes() if it.get("thumb") else None
        for kind, tiff in (("JPG", None), ("RAW", 0)):
            if kind in it["files"]:
                jpegs, orientation = embedded_jpegs(it["files"][kind], tiff)
                if jpegs:
                    off, ln = min(jpegs, key=lambda j: j[1])
                    return with_orientation(read_slice(it["files"][kind], off, ln), orientation)
        return None

    def preview(self, item_id):
        it = self.items[item_id]
        if it["kind"] == "video":
            return it["thumb"].read_bytes() if it.get("thumb") else None
        if "RAW" in it["files"]:                                  # 1616x1080 preview inside the ARW: fast
            jpegs, orientation = embedded_jpegs(it["files"]["RAW"], 0)
            if jpegs:
                off, ln = max(jpegs, key=lambda j: j[1])
                return with_orientation(read_slice(it["files"]["RAW"], off, ln), orientation)
        return it["files"]["JPG"].read_bytes() if "JPG" in it["files"] else None

    # copying

    def dest(self, it, kind):
        return self.out_dir / it["time"].strftime("%Y-%m-%d") / it["files"][kind].name

    def is_saved(self, it, kind):
        d = self.dest(it, kind)
        return d.exists() and d.stat().st_size == it["sizes"][kind]

    def enqueue(self, ids, photo_files):
        wanted = {"jpg": ["JPG"], "raw": ["RAW"], "both": ["RAW", "JPG"]}.get(photo_files)
        if not wanted:
            raise ValueError("photo_files must be jpg, raw or both")
        added = 0
        with self.job_cond:
            if not self.job["running"] and not self.job["queue"]:
                self.job.update(done=0, failed=0, total=0, bytes_done=0, bytes_total=0, errors=[], skipped=0)
            queued = set(self.job["queue"])
            for item_id in ids:
                it = self.items.get(item_id)
                if not it:
                    continue
                if it["kind"] == "video":
                    kinds = ["VIDEO"]
                else:   # take what was asked for; fall back to whatever the shot has
                    kinds = [k for k in wanted if k in it["files"]] or list(it["files"])
                for kind in kinds:
                    if (item_id, kind) in queued:
                        continue
                    if self.is_saved(it, kind):
                        self.job["skipped"] += 1
                        continue
                    self.job["queue"].append((item_id, kind))
                    self.job["total"] += 1
                    self.job["bytes_total"] += it["sizes"][kind]
                    added += 1
            self.job_cond.notify()
        return added

    def cancel(self):
        with self.job_cond:
            for item_id, kind in self.job["queue"]:
                self.job["bytes_total"] -= self.items[item_id]["sizes"][kind]
            self.job["total"] -= len(self.job["queue"])
            self.job["queue"].clear()

    def status(self):
        with self.job_cond:
            j = dict(self.job)
            j["queued"] = len(j.pop("queue"))
            return j

    def _copy_worker(self):
        while True:
            with self.job_cond:
                while not self.job["queue"]:
                    self.job.update(running=False, current=None)
                    self.job_cond.wait()
                item_id, kind = self.job["queue"].pop(0)
                it = self.items[item_id]
                self.job.update(running=True, current=it["files"][kind].name)
            try:
                self._copy(it, kind)
                with self.job_cond:
                    self.job["done"] += 1
            except Exception as e:
                with self.job_cond:
                    self.job["failed"] += 1
                    self.job["errors"] = (self.job["errors"] + [f"{it['files'][kind].name}: {e}"])[-5:]

    def _copy(self, it, kind):
        src, dst = it["files"][kind], self.dest(it, kind)
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name(dst.name + ".part")
        with open(src, "rb") as fi, open(part, "wb") as fo:
            while chunk := fi.read(1 << 20):
                fo.write(chunk)
                with self.job_cond:
                    self.job["bytes_done"] += len(chunk)
        st = src.stat()
        os.utime(part, (st.st_atime, st.st_mtime))                # keep the card's file times (not exFAT's x bits)
        os.replace(part, dst)


def eject():
    """Unmount every mounted partition of the camera's disks."""
    msgs = []
    for dev, _ in sony_partitions():
        if dev in mounts():
            r = subprocess.run(["udisksctl", "unmount", "-b", dev], capture_output=True, text=True)
            msgs.append((r.stdout or r.stderr).strip())
    return msgs


# ---------------------------------------------------------------- web server

def make_handler(card, info):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, content_type, code=200, cache=False, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send(json.dumps(obj).encode(), "application/json", code)

        def send_media(self, path):
            """Stream a video with HTTP range support so the browser can seek."""
            size = path.stat().st_size
            start, end = 0, size - 1
            m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else end
                else:
                    start = size - int(m.group(2))
            end = min(end, size - 1)
            self.send_response(206 if m else 200)
            self.send_header("Content-Type", VIDEO_TYPES.get(path.suffix.upper(), "application/octet-stream"))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if m:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/":
                    self.send(PAGE.read_bytes(), "text/html; charset=utf-8")
                elif url.path == "/api/days":
                    self.send_json({"days": card.days(), "info": info, "out": str(card.out_dir),
                                    "total": len(card.items)})
                elif url.path == "/api/day":
                    self.send_json({"items": card.day_items(q["day"])})
                elif url.path == "/api/status":
                    self.send_json(card.status())
                elif url.path in ("/thumb", "/preview"):
                    data = (card.thumbnail if url.path == "/thumb" else card.preview)(q["id"])
                    if data is None:
                        self.send_error(404)
                    else:
                        self.send(data, "image/jpeg", cache=True)
                elif url.path == "/media":
                    self.send_media(card.items[q["id"]]["files"]["VIDEO"])
                else:
                    self.send_error(404)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except KeyError:
                self.send_json({"error": "unknown item"}, 404)
            except Exception as e:
                self.send_json({"error": str(e)}, 500)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            try:
                if self.path == "/api/download":
                    self.send_json({"added": card.enqueue(body.get("ids", []), body.get("photo_files", "both")),
                                    "skipped": card.status()["skipped"]})
                elif self.path == "/api/cancel":
                    card.cancel()
                    self.send_json({"ok": True})
                elif self.path == "/api/rescan":
                    self.send_json({"items": card.scan()})
                elif self.path == "/api/eject":
                    st = card.status()
                    if st["running"] or st["queued"]:
                        raise RuntimeError("wait for the copy to finish first")
                    if not info.get("device"):
                        raise RuntimeError("this card was opened with --path: unmount it yourself")
                    self.send_json({"messages": eject()})
                else:
                    self.send_error(404)
            except Exception as e:
                self.send_json({"error": str(e)}, 400)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Copy photos and videos from a Sony camera's card")
    parser.add_argument("--path", help="use this card folder instead of finding the camera")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help=f"copy destination (default {DEFAULT_OUT})")
    parser.add_argument("--port", type=int, default=8003, help="local web port")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    if args.path:
        root, info = Path(args.path), {"source": args.path, "device": None, "product": "card folder"}
    else:
        try:
            root, dev, product = find_card()
        except RuntimeError as e:
            sys.exit(str(e))
        info = {"source": str(root), "device": dev, "product": product}
    card = Card(root, args.out)
    t = time.time()
    n = card.scan()
    print(f"{info['product']} card at {root}: {n} items found in {time.time() - t:.1f}s")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(card, info))
    server.daemon_threads = True
    url = f"http://localhost:{args.port}"
    print(f"Ready: {url}   copying to {args.out}   Ctrl+C to quit")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
