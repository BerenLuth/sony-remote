"""Gallery sources: the Shots on the Memory card, read over USB (Mass Storage) or Wi-Fi (Send to Smartphone).

A Shot is a dict: {"id", "kind": "photo"|"video", "name", "time": datetime (camera clock),
"files": {"JPG"|"RAW"|"VIDEO": CamFile}} where a CamFile is {"name", "size", "time", "ref"}.
"""
import json
import os
import re
import struct
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from xml.sax.saxutils import escape

from . import detect
from .config import CACHE_DIR, log
from .importlog import file_key

PHOTO_EXT = {".JPG": "JPG", ".JPEG": "JPG", ".ARW": "RAW"}


def day_of(shot):
    return shot["time"].strftime("%Y-%m-%d")


def count_days(shots):
    days = {}
    for s in shots:
        d = days.setdefault(day_of(s), {"day": day_of(s), "photos": 0, "videos": 0})
        d["photos" if s["kind"] == "photo" else "videos"] += 1
    return sorted(days.values(), key=lambda d: d["day"], reverse=True)


# ---------------------------------------------------------------- embedded JPEGs

def embedded_jpegs(path, tiff_offset=None):
    """JPEGs referenced from a TIFF IFD chain (Exif thumbnail, ARW previews) and the orientation."""
    with open(path, "rb") as f:
        head = f.read(256 * 1024)
    if tiff_offset is None:
        i = head.find(b"Exif\x00\x00")
        if i < 0:
            return [], 1
        tiff_offset = i + 6
    base = tiff_offset
    end = "<" if head[base:base + 2] == b"II" else ">"
    found, orientation, seen = [], None, set()
    ifd = struct.unpack_from(end + "I", head, base + 4)[0]
    while ifd and ifd not in seen and base + ifd + 2 <= len(head):
        seen.add(ifd)
        n = struct.unpack_from(end + "H", head, base + ifd)[0]
        if base + ifd + 2 + 12 * n + 4 > len(head):
            break
        tags = {}
        for k in range(n):
            pos = base + ifd + 2 + 12 * k
            tag, _, _, val = struct.unpack_from(end + "HHII", head, pos)
            if tag == 0x112 and orientation is None:
                orientation = struct.unpack_from(end + "H", head, pos + 8)[0]
            tags[tag] = val
        if 0x201 in tags and 0x202 in tags:
            found.append((base + tags[0x201], tags[0x202]))
        ifd = struct.unpack_from(end + "I", head, base + ifd + 2 + 12 * n)[0]
    return found, orientation or 1


def with_orientation(jpeg, orientation):
    """Add a tiny Exif block with the orientation so browsers show portrait Shots upright."""
    if orientation in (None, 1) or jpeg[:2] != b"\xff\xd8":
        return jpeg
    tiff = b"MM\x00\x2a" + struct.pack(">IH", 8, 1) + struct.pack(">HHIHH", 0x112, 3, 1, orientation, 0) + b"\0" * 4
    app1 = b"Exif\x00\x00" + tiff
    return jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + jpeg[2:]


def jpeg_size(data):
    """(width, height) from a JPEG's frame header."""
    i = 2
    while i + 9 < len(data) and data[i] == 0xFF:
        marker, length = data[i + 1], struct.unpack_from(">H", data, i + 2)[0]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack_from(">HH", data, i + 5)
            return w, h
        i += 2 + length
    return None


def mpf_preview(path):
    """(offset, size) of the 1616x1080 preview Sony stores after the main image (Multi-Picture Format),
    and the photo's orientation. Both come from the first 128 kB of the JPEG."""
    with open(path, "rb") as f:
        head = f.read(128 * 1024)
    orientation, found, i = 1, None, 2
    while i + 4 < len(head) and head[i] == 0xFF:
        marker, length = head[i + 1], struct.unpack_from(">H", head, i + 2)[0]
        if marker == 0xDA:
            break
        if marker == 0xE1 and head[i + 4:i + 10] == b"Exif\x00\x00":
            orientation = tiff_orientation(head, i + 10)
        if marker == 0xE2 and head[i + 4:i + 8] == b"MPF\x00":
            base = i + 8
            end = "<" if head[base:base + 2] == b"II" else ">"
            try:
                ifd = struct.unpack_from(end + "I", head, base + 4)[0]
                for k in range(struct.unpack_from(end + "H", head, base + ifd)[0]):
                    tag, _, count, value = struct.unpack_from(end + "HHII", head, base + ifd + 2 + 12 * k)
                    if tag == 0xB002:                               # MP entries, 16 bytes each
                        entries = [struct.unpack_from(end + "IIIHH", head, base + value + 16 * n) for n in range(count // 16)]
                        found = next(((base + off, size) for _, size, off, _, _ in entries[1:] if off), None)
            except struct.error:
                pass
        i += 2 + length
    return found, orientation


def tiff_orientation(head, base):
    """Orientation tag of IFD0 in a TIFF block already in memory (1 when absent)."""
    end = "<" if head[base:base + 2] == b"II" else ">"
    try:
        ifd = struct.unpack_from(end + "I", head, base + 4)[0]
        for k in range(struct.unpack_from(end + "H", head, base + ifd)[0]):
            tag, typ, _, _ = struct.unpack_from(end + "HHII", head, base + ifd + 2 + 12 * k)
            if tag == 0x112:
                return struct.unpack_from(end + "H", head, base + ifd + 2 + 12 * k + 8)[0]
    except struct.error:
        pass
    return 1


class ShapeCache:
    """Width/height ratio of each Shot as shown (after rotation), remembered between runs so the
    Gallery can lay out a day before its previews are read. Keyed by the file identity."""

    def __init__(self, path=CACHE_DIR / "shapes.json"):
        self.path = path
        self.lock = threading.Lock()
        self.dirty = False
        try:
            self.data = json.loads(path.read_text())
        except (OSError, ValueError):
            self.data = {}
        threading.Thread(target=self._saver, daemon=True).start()

    def get(self, key):
        return self.data.get(key)

    def put(self, key, ratio):
        with self.lock:
            if self.data.get(key) != ratio:
                self.data[key] = ratio
                self.dirty = True

    def _saver(self):
        while True:
            time.sleep(5)
            with self.lock:
                if not self.dirty:
                    continue
                snapshot, self.dirty = dict(self.data), False
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(snapshot))
                os.replace(tmp, self.path)
            except OSError as e:
                log.warning("could not save the shape cache: %s", e)


SHAPES = ShapeCache()


def primary_file(shot):
    return next(shot["files"][k] for k in ("JPG", "RAW", "VIDEO") if k in shot["files"])


def shot_key(shot):
    cf = primary_file(shot)
    return file_key(cf["name"], cf["time"], cf["size"])


def read_slice(path, offset, length):
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(length)


def video_duration(xml_path):
    try:
        root = ET.parse(xml_path).getroot()
        ns = {"m": root.tag.split("}")[0].strip("{")}
        frames = int(root.find("m:Duration", ns).get("value"))
        ltc = root.find("m:LtcChangeTable", ns)
        return round(frames / (int(ltc.get("tcFps")) * (2 if ltc.get("halfStep") == "true" else 1)), 2)
    except Exception:
        return None


# ---------------------------------------------------------------- USB: Mass Storage

class UsbSource:
    transport = "usb"
    caps = {"raw": True, "video": True, "delete": True, "original": True}

    def __init__(self, card_path=None):
        self.mounted_by_us = []
        self.card_path = Path(card_path) if card_path else None    # a card folder (card reader, tests)
        self.device = None
        self.root = self.card_path or self._mount("ro")
        self.lock = threading.Lock()
        self.shots = {}
        self.scan()

    def _mount(self, mode):
        root = None
        current = detect.mounts()
        for dev in detect.sony_partitions():
            mnt = current.get(dev, (None, []))[0]
            if not mnt:
                mnt = detect.udisks("mount", dev, mode)
                self.mounted_by_us.append(dev)
            if mnt and ((Path(mnt) / "DCIM").is_dir() or (Path(mnt) / "PRIVATE").is_dir()):
                root, self.device = Path(mnt), dev
        if not root:
            raise RuntimeError("the camera's Memory card could not be opened")
        return root

    @staticmethod
    def camera_time(path):
        """The camera writes its local clock without a time zone; Linux shows it as UTC."""
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(tzinfo=None)

    def _file(self, path):
        st = path.stat()
        return {"name": path.name, "size": st.st_size, "time": self.camera_time(path), "ref": path}

    def scan(self):
        shots = {}
        dcim = self.root / "DCIM"
        for folder in sorted(dcim.iterdir()) if dcim.is_dir() else []:
            if not folder.is_dir():
                continue
            for f in sorted(folder.iterdir()):
                kind = PHOTO_EXT.get(f.suffix.upper())
                if kind and f.is_file():
                    key = f"photo:{folder.name}/{f.stem}"
                    shot = shots.setdefault(key, {"id": key, "kind": "photo", "name": f.stem, "files": {}})
                    shot["files"][kind] = self._file(f)
        m4 = self.root / "PRIVATE" / "M4ROOT"
        for f in sorted((m4 / "CLIP").glob("*.MP4")) if (m4 / "CLIP").is_dir() else []:
            key = f"video:{f.stem}"
            shots[key] = {"id": key, "kind": "video", "name": f.stem, "files": {"VIDEO": self._file(f)},
                          "thumb": m4 / "THMBNL" / f"{f.stem}T01.JPG", "sidecars": [
                              m4 / "CLIP" / f"{f.stem}M01.XML", m4 / "THMBNL" / f"{f.stem}T01.JPG"],
                          "duration": video_duration(m4 / "CLIP" / f"{f.stem}M01.XML")}
        others = list((self.root / "MP_ROOT").glob("*/*.MP4")) + \
            list((self.root / "PRIVATE" / "AVCHD" / "BDMV" / "STREAM").glob("*.MTS"))
        for f in sorted(others):
            key = f"video:{f.parent.name}/{f.stem}"
            shots[key] = {"id": key, "kind": "video", "name": f.stem, "files": {"VIDEO": self._file(f)},
                          "thumb": f.with_suffix(".THM"), "sidecars": [f.with_suffix(".THM")], "duration": None}
        for s in shots.values():
            s["time"] = min(cf["time"] for cf in s["files"].values())
        with self.lock:
            self.shots = shots
        log.info("Memory card at %s: %d Shots", self.root, len(shots))

    def days(self):
        return count_days(self.shots.values())

    def shots_of(self, day):
        return sorted((s for s in self.shots.values() if day_of(s) == day), key=lambda s: (s["time"], s["name"]))

    def all_shots(self):
        return list(self.shots.values())

    def get(self, shot_id):
        return self.shots[shot_id]

    def thumbnail(self, shot):
        """The Shot as shown in the Gallery: the 1616x1080 preview in the JPEG (or the ARW), upright,
        or the 1280x720 video thumbnail. Its shape is remembered for the layout."""
        if shot["kind"] == "video":
            t = shot.get("thumb")
            data = t.read_bytes() if t and t.exists() else None
        elif "JPG" in shot["files"]:
            path = shot["files"]["JPG"]["ref"]
            (place, orientation) = mpf_preview(path)
            if place:
                data = read_slice(path, *place)
            else:                                                   # not a Sony JPEG: Exif thumbnail
                jpegs, orientation = embedded_jpegs(path)
                data = read_slice(path, *max(jpegs, key=lambda j: j[1])) if jpegs else None
            data = data and with_orientation(data, orientation)
        else:
            path = shot["files"]["RAW"]["ref"]
            jpegs, orientation = embedded_jpegs(path, 0)
            data = with_orientation(read_slice(path, *max(jpegs, key=lambda j: j[1])), orientation) if jpegs else None
        if data and shot["kind"] == "photo":
            size = jpeg_size(data)
            if size:
                w, h = size if orientation not in (5, 6, 7, 8) else size[::-1]
                SHAPES.put(shot_key(shot), round(w / h, 4))
        return data

    def preview(self, shot):
        return self.thumbnail(shot)

    def shape(self, shot):
        return 16 / 9 if shot["kind"] == "video" else SHAPES.get(shot_key(shot))

    def original(self, shot):
        """Path of the full-size JPEG, for the viewer."""
        return shot["files"]["JPG"]["ref"] if "JPG" in shot["files"] else None

    def open_file(self, camfile):
        return open(camfile["ref"], "rb")

    def local_path(self, shot):
        """Path on the mounted card, for opening a video in the system player."""
        return shot["files"]["VIDEO"]["ref"]

    # ---- Cleanup

    def writable(self, rw):
        """Remount the card read-write (rw=True) or read-only again."""
        if self.card_path:                   # a plain folder: nothing to remount
            self.scan()
            return
        for dev in [self.device]:
            if dev in detect.mounts():
                detect.udisks("unmount", dev)
            mnt = detect.udisks("mount", dev, "rw" if rw else "ro")
            if dev not in self.mounted_by_us:
                self.mounted_by_us.append(dev)
            self.root = Path(mnt)
        log.info("Memory card remounted %s at %s", "read-write" if rw else "read-only", self.root)
        self.scan()                          # paths may have changed with the new mount point

    def delete(self, shot):
        removed = []
        for cf in shot["files"].values():
            Path(cf["ref"]).unlink()
            removed.append(cf["name"])
        for extra in shot.get("sidecars", []):
            if extra.exists():
                extra.unlink()
        return removed

    def close(self):
        for dev in self.mounted_by_us:
            if dev in detect.mounts():
                try:
                    detect.udisks("unmount", dev)
                except RuntimeError as e:
                    log.warning("could not unmount %s: %s", dev, e)
        self.mounted_by_us = []


# ---------------------------------------------------------------- Wi-Fi: Send to Smartphone (DLNA)

CDS = "urn:schemas-upnp-org:service:ContentDirectory:1"
DEV = "{urn:schemas-upnp-org:device-1-0}"
DIDL = "{urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/}"
DC = "{http://purl.org/dc/elements/1.1/}"


class WifiSource:
    transport = "wifi"
    caps = {"raw": False, "video": False, "delete": False, "original": False}

    def __init__(self, desc_url=detect.DLNA_DESC):
        with urllib.request.urlopen(desc_url, timeout=5) as r:
            desc = ET.fromstring(r.read())
        self.control = next(urljoin(desc_url, s.findtext(DEV + "controlURL")) for s in desc.iter(DEV + "service")
                            if s.findtext(DEV + "serviceType") == CDS)
        self.slots = threading.BoundedSemaphore(3)       # the camera copes badly with many requests
        self.shots = {}
        self.day_ids = {}
        self.day_counts = None

    def _browse(self, object_id):
        children, start = [], 0
        while True:
            body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                    f'<u:Browse xmlns:u="{CDS}"><ObjectID>{escape(object_id)}</ObjectID>'
                    "<BrowseFlag>BrowseDirectChildren</BrowseFlag><Filter>*</Filter>"
                    f"<StartingIndex>{start}</StartingIndex><RequestedCount>50</RequestedCount>"
                    "<SortCriteria></SortCriteria></u:Browse></s:Body></s:Envelope>").encode()
            req = urllib.request.Request(self.control, body, {"Content-Type": 'text/xml; charset="utf-8"',
                                                              "SOAPACTION": f'"{CDS}#Browse"'})
            with self.slots, urllib.request.urlopen(req, timeout=30) as r:
                env = ET.fromstring(r.read())
            page = list(ET.fromstring(env.find(".//Result").text))
            children += page
            start += len(page)
            if not page or start >= int(env.find(".//TotalMatches").text):
                return children

    def days(self):
        if self.day_counts is None:
            containers = lambda oid: [c for c in self._browse(oid) if c.tag == DIDL + "container"]
            root = containers("0")[0]
            views = containers(root.get("id"))
            date_view = next((c for c in views if c.findtext(DC + "title") == "Date"), views[0])
            counts = []
            for c in containers(date_view.get("id")):
                day = datetime.strptime(c.findtext(DC + "title"), "%Y-%m-%d").strftime("%Y-%m-%d")
                self.day_ids[day] = c.get("id")
                counts.append({"day": day, "photos": int(c.get("childCount") or 0), "videos": 0})
            self.day_counts = sorted(counts, key=lambda d: d["day"], reverse=True)
        return self.day_counts

    def shots_of(self, day):
        if day not in self.day_ids:
            self.days()
        shots = []
        for el in self._browse(self.day_ids[day]):
            if el.tag != DIDL + "item":
                continue
            urls, size = {}, None
            ratio = None
            for res in el.findall(DIDL + "res"):
                pn = re.search(r"DLNA\.ORG_PN=JPEG_([A-Z]+)", res.get("protocolInfo", ""))
                wh = re.fullmatch(r"(\d+)x(\d+)", res.get("resolution") or "")
                if wh and int(wh.group(2)):
                    ratio = round(int(wh.group(1)) / int(wh.group(2)), 4)
                if res.get("size"):
                    urls["ORG"], size = res.text.strip(), int(res.get("size"))
                elif pn:
                    urls[pn.group(1)] = res.text.strip()
            title = el.findtext(DC + "title")
            taken = datetime.fromisoformat(el.findtext(DC + "date"))
            shot = {"id": el.get("id"), "kind": "photo", "name": title.rsplit(".", 1)[0], "time": taken, "urls": urls,
                    "ratio": ratio,
                    "files": {"JPG": {"name": title, "size": size, "time": taken, "ref": urls.get("ORG")}}}
            self.shots[shot["id"]] = shot
            shots.append(shot)
        return sorted(shots, key=lambda s: (s["time"], s["name"]))

    def all_shots(self):
        raise RuntimeError("Cleanup is only possible over USB")

    def get(self, shot_id):
        return self.shots[shot_id]

    def _fetch(self, url):
        with self.slots, urllib.request.urlopen(url, timeout=30) as r:
            return r.read()

    def thumbnail(self, shot):
        url = shot["urls"].get("SM") or shot["urls"].get("TN")
        return self._fetch(url) if url else None

    def preview(self, shot):
        url = shot["urls"].get("LRG") or shot["urls"].get("SM")
        return self._fetch(url) if url else None

    def shape(self, shot):
        return shot.get("ratio") or SHAPES.get(shot_key(shot))

    def original(self, shot):
        return None

    def open_file(self, camfile):
        self.slots.acquire()
        try:
            resp = urllib.request.urlopen(camfile["ref"], timeout=60)
        except Exception:
            self.slots.release()
            raise
        close = resp.close

        def release():
            close()
            self.slots.release()
        resp.close = release
        return resp

    def local_path(self, shot):
        raise RuntimeError("videos are only available over USB")

    def close(self):
        pass
