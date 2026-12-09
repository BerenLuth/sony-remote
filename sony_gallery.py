#!/usr/bin/env python3
"""Browse and download photos from a Sony camera in "Send to Smartphone" mode.

On the camera choose Send to Smartphone > Select on Smartphone, connect this PC
to the camera's Wi-Fi, then run
    python3 sony_gallery.py
and pick photos at http://localhost:8001 (it opens automatically).

The camera serves its card as a DLNA media server. Over Wi-Fi it offers JPEG
(and video) files only: RAW (.ARW) files are not available this way.
Only the Python standard library is used.
"""
import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse
from xml.sax.saxutils import escape

DEFAULT_DESC = "http://10.0.0.1:64321/DmsRmtDesc.xml"
DEFAULT_OUT = Path.home() / "Pictures" / "Sony"
PAGE = Path(__file__).with_name("gallery.html")

CDS = "urn:schemas-upnp-org:service:ContentDirectory:1"
DEV = "{urn:schemas-upnp-org:device-1-0}"
DIDL = "{urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/}"
DC = "{http://purl.org/dc/elements/1.1/}"
UPNP = "{urn:schemas-upnp-org:metadata-1-0/upnp/}"
PAGE_SIZE = 50                     # the camera returns at most 50 entries per request
VARIANTS = {"JPEG_TN": "TN", "JPEG_SM": "SM", "JPEG_LRG": "LRG"}


class MediaServer:
    """Minimal UPnP ContentDirectory client."""

    def __init__(self, desc_url):
        with urllib.request.urlopen(desc_url, timeout=5) as r:
            desc = ET.fromstring(r.read())
        self.control = None
        for svc in desc.iter(DEV + "service"):
            if svc.findtext(DEV + "serviceType") == CDS:
                self.control = urljoin(desc_url, svc.findtext(DEV + "controlURL"))
        if not self.control:
            raise RuntimeError("the camera does not offer a ContentDirectory service")
        self.slots = threading.BoundedSemaphore(3)   # keep the camera from being flooded

    def _browse_page(self, object_id, start):
        body = (
            '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:Browse xmlns:u="{CDS}"><ObjectID>{escape(object_id)}</ObjectID>'
            "<BrowseFlag>BrowseDirectChildren</BrowseFlag><Filter>*</Filter>"
            f"<StartingIndex>{start}</StartingIndex><RequestedCount>{PAGE_SIZE}</RequestedCount>"
            "<SortCriteria></SortCriteria></u:Browse></s:Body></s:Envelope>").encode()
        req = urllib.request.Request(self.control, body, {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": f'"{CDS}#Browse"'})
        with self.slots, urllib.request.urlopen(req, timeout=30) as r:
            envelope = ET.fromstring(r.read())
        didl = ET.fromstring(envelope.find(".//Result").text)
        return list(didl), int(envelope.find(".//TotalMatches").text)

    def browse(self, object_id):
        """All children of a container, following the camera's paging."""
        children, start = [], 0
        while True:
            page, total = self._browse_page(object_id, start)
            children += page
            start += len(page)
            if not page or start >= total:
                return children

    def fetch(self, url, timeout=30):
        with self.slots, urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read()


def parse_item(el):
    title = el.findtext(DC + "title")
    item = {"id": el.get("id"), "title": title, "date": el.findtext(DC + "date") or "",
            "kind": "video" if "videoItem" in (el.findtext(UPNP + "class") or "") else "photo",
            "size": None, "resolution": None, "urls": {}}
    for res in el.findall(DIDL + "res"):
        info = res.get("protocolInfo", "")
        pn = re.search(r"DLNA\.ORG_PN=([A-Z_]+)", info)
        if res.get("size"):                       # the original file carries its size
            key = "ORG"
            item["size"] = int(res.get("size"))
            item["resolution"] = res.get("resolution")
        else:
            key = VARIANTS.get(pn.group(1)) if pn else None
        if key and res.text:
            item["urls"][key] = res.text.strip()
    if "ORG" not in item["urls"]:                 # fall back to the largest version offered
        for key in ("LRG", "SM", "TN"):
            if key in item["urls"]:
                item["urls"]["ORG"] = item["urls"][key]
                break
    return item


def folder_label(title):
    """Camera titles look like 2024-3-9; make them 2024-03-09."""
    try:
        return datetime.strptime(title, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return title


class Library:
    def __init__(self, server, out_dir):
        self.server = server
        self.out_dir = Path(out_dir)
        self.lock = threading.Lock()
        self.folders = None
        self.folder_items = {}
        self.items = {}
        self.thumbs = {}
        self.job = {"running": False, "queue": [], "done": 0, "failed": 0, "total": 0,
                    "current": None, "bytes_done": 0, "bytes_total": 0, "errors": []}
        self.job_cond = threading.Condition()
        threading.Thread(target=self._download_worker, daemon=True).start()

    # browsing

    def get_folders(self):
        if self.folders is None:
            # The card is laid out as 0 > PhotoRoot > Date > one container per day.
            def containers(node):
                return [c for c in self.server.browse(node) if c.tag == DIDL + "container"]
            photo_root = containers("0")[0]
            views = containers(photo_root.get("id"))
            date_view = next((c for c in views if c.findtext(DC + "title") == "Date"), views[0])
            days = containers(date_view.get("id"))
            folders = [{"id": c.get("id"), "title": folder_label(c.findtext(DC + "title")),
                        "count": int(c.get("childCount") or 0)} for c in days]
            self.folders = sorted(folders, key=lambda f: f["title"], reverse=True)
        return self.folders

    def get_folder(self, folder_id):
        if folder_id not in self.folder_items:
            items = [parse_item(e) for e in self.server.browse(folder_id) if e.tag == DIDL + "item"]
            with self.lock:
                for it in items:
                    self.items[it["id"]] = it
                self.folder_items[folder_id] = [it["id"] for it in items]
        return [self.public(self.items[i]) for i in self.folder_items[folder_id]]

    def public(self, it):
        return {k: it[k] for k in ("id", "title", "date", "kind", "size", "resolution")} | {
            "variants": sorted(it["urls"]),
            "saved": {v: self.is_saved(it, v) for v in ("ORG", "LRG") if v in it["urls"]}}

    def image(self, item_id, variant):
        it = self.items[item_id]
        url = it["urls"].get(variant) or it["urls"]["ORG"]
        if variant == "TN":
            if item_id not in self.thumbs:
                self.thumbs[item_id] = self.server.fetch(url)
            return self.thumbs[item_id]
        return self.server.fetch(url)

    # downloading

    def local_path(self, it, variant):
        day = it["date"][:10] or "undated"
        name = it["title"]
        if variant == "LRG":
            stem, dot, ext = name.rpartition(".")
            name = f"{stem}_2MP{dot}{ext}"
        return self.out_dir / day / name

    def is_saved(self, it, variant):
        path = self.local_path(it, variant)
        if not path.exists():
            return False
        return variant != "ORG" or it["size"] is None or path.stat().st_size == it["size"]

    def enqueue(self, ids, variant):
        if variant not in ("ORG", "LRG"):
            raise ValueError("variant must be ORG or LRG")
        added = 0
        with self.job_cond:
            queued = {(i, v) for i, v in self.job["queue"]}
            if not self.job["running"] and not self.job["queue"]:
                self.job.update(done=0, failed=0, total=0, bytes_done=0, bytes_total=0, errors=[])
            for item_id in ids:
                it = self.items.get(item_id)
                if not it or (item_id, variant) in queued or self.is_saved(it, variant):
                    continue
                self.job["queue"].append((item_id, variant))
                self.job["total"] += 1
                self.job["bytes_total"] += (it["size"] or 0) if variant == "ORG" else 0
                added += 1
            self.job_cond.notify()
        return added

    def cancel(self):
        with self.job_cond:
            self.job["total"] -= len(self.job["queue"])
            self.job["queue"].clear()

    def status(self):
        with self.job_cond:
            j = dict(self.job)
            j["queued"] = len(j.pop("queue"))
            return j

    def _download_worker(self):
        while True:
            with self.job_cond:
                while not self.job["queue"]:
                    self.job.update(running=False, current=None)
                    self.job_cond.wait()
                item_id, variant = self.job["queue"].pop(0)
                it = self.items[item_id]
                self.job.update(running=True, current=it["title"])
            try:
                self._download(it, variant)
                with self.job_cond:
                    self.job["done"] += 1
            except Exception as e:
                with self.job_cond:
                    self.job["failed"] += 1
                    self.job["errors"] = (self.job["errors"] + [f"{it['title']}: {e}"])[-5:]

    def _download(self, it, variant):
        path = self.local_path(it, variant)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        url = it["urls"].get(variant) or it["urls"]["ORG"]
        with self.server.slots, urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
            while chunk := r.read(256 * 1024):
                f.write(chunk)
                if variant == "ORG":
                    with self.job_cond:
                        self.job["bytes_done"] += len(chunk)
        os.replace(part, path)
        try:   # give the file the photo's own date
            ts = datetime.fromisoformat(it["date"]).timestamp()
            os.utime(path, (ts, ts))
        except ValueError:
            pass


def make_handler(lib):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, content_type, code=200, cache=False):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send(json.dumps(obj).encode(), "application/json", code)

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/":
                    self.send(PAGE.read_bytes(), "text/html; charset=utf-8")
                elif url.path == "/api/folders":
                    self.send_json({"folders": lib.get_folders(), "out": str(lib.out_dir)})
                elif url.path == "/api/folder":
                    self.send_json({"items": lib.get_folder(q["id"])})
                elif url.path == "/api/status":
                    self.send_json(lib.status())
                elif url.path == "/img":
                    self.send(lib.image(q["id"], q.get("v", "TN")), "image/jpeg", cache=True)
                else:
                    self.send_error(404)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except KeyError:
                self.send_json({"error": "unknown item"}, 404)
            except Exception as e:
                self.send_json({"error": str(e)}, 502)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            try:
                if self.path == "/api/download":
                    added = lib.enqueue(body.get("ids", []), body.get("variant", "ORG"))
                    self.send_json({"added": added})
                elif self.path == "/api/cancel":
                    lib.cancel()
                    self.send_json({"ok": True})
                else:
                    self.send_error(404)
            except Exception as e:
                self.send_json({"error": str(e)}, 400)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Download photos from a Sony camera over Wi-Fi")
    parser.add_argument("--desc", default=DEFAULT_DESC, help="camera's UPnP description URL")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help=f"download folder (default {DEFAULT_OUT})")
    parser.add_argument("--port", type=int, default=8001, help="local web port")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    try:
        server = MediaServer(args.desc)
    except Exception as e:
        sys.exit(f"Cannot reach the camera's media server at {args.desc}: {e}\n"
                 "Is the camera in Send to Smartphone mode and this PC on its Wi-Fi?")

    lib = Library(server, args.out)
    http = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(lib))
    http.daemon_threads = True
    url = f"http://localhost:{args.port}"
    print(f"Ready: {url}   saving to {args.out}   Ctrl+C to quit")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
