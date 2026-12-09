"""Stop motion: Frames taken through a Remote session, numbered in order inside one folder per Stop-motion session.

Session folder: Stop-motion folder/<name or YYYY-MM-DD HH.MM.SS>/0001.JPG (+ 0001.ARW over USB in RAW + JPEG).
A session can be continued later: its Frames are read back from the folder. Removed Frames are moved to the
session's "removed" folder, never deleted. Export renders the Frames into one video with ffmpeg.
"""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .config import log
from .gallery import embedded_jpegs, jpeg_size, mpf_preview, read_slice, tiff_orientation, with_orientation

FRAME_NAME = re.compile(r"^(\d{4,})\.(JPG|JPEG|ARW)$", re.I)
BAD_NAME = re.compile(r'[/\\\x00-\x1f]')

# format -> (file extension, ffmpeg muxer, encoder options, label)
FORMATS = {
    "mp4": (".mp4", "mp4", ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-movflags", "+faststart"], "MP4 (H.264)"),
    "mkv": (".mkv", "matroska", ["-c:v", "libx264", "-crf", "16", "-preset", "slow"], "MKV (H.264, higher quality)"),
    "webm": (".webm", "webm", ["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-row-mt", "1"], "WebM (VP9)"),
    "gif": (".gif", "gif", ["-loop", "0"], "GIF (loops, large files)"),
}


def frame_image(path):
    """A Frame as shown and played: the 1616x1080 preview inside a camera JPEG or ARW, upright."""
    path = Path(path)
    if not path.exists():
        return None
    if path.suffix.upper() == ".ARW":
        jpegs, orientation = embedded_jpegs(path, 0)
        return with_orientation(read_slice(path, *max(jpegs, key=lambda j: j[1])), orientation) if jpegs else None
    place, orientation = mpf_preview(path)
    if place:                                          # full-size camera JPEG: use its preview
        return with_orientation(read_slice(path, *place), orientation)
    return path.read_bytes()                           # a Wi-Fi Preview is already small


def scan_frames(folder):
    """Frames found in a session folder, in number order."""
    by_number = {}
    for p in sorted(Path(folder).iterdir()) if Path(folder).is_dir() else []:
        m = FRAME_NAME.match(p.name)
        if m and p.is_file():
            kind = "RAW" if m.group(2).upper() == "ARW" else "JPEG"
            by_number.setdefault(int(m.group(1)), []).append(
                {"name": p.name, "path": str(p), "kind": kind, "size": p.stat().st_size})
    frames = []
    for n, files in sorted(by_number.items()):
        viewable = [f for f in files if f["kind"] == "JPEG"] or files
        frames.append({"n": n, "files": files, "image": viewable[0]["path"]})
    return frames


class StopMotion:
    def __init__(self, session, root, notify=None):
        self.session = session
        self.root = Path(root)
        self.notify = notify               # notify(title, body, folder) when an Export ends
        self.lock = threading.Lock()
        self.folder = None                 # chosen with new_session() or continue_session()
        self.frames = []                   # [{"n", "files": [{"name", "path", "kind", "size"}], "image": path}]
        self.number = None                 # number of the Frame being shot
        self.export_state = None
        session.target = self.target       # the camera session now saves into the Stop-motion session

    # ---- sessions

    def sessions(self):
        out = []
        for d in self.root.iterdir() if self.root.is_dir() else []:
            if d.is_dir():
                frames = scan_frames(d)
                out.append({"name": d.name, "frames": len(frames), "last": frames[-1]["n"] if frames else None,
                            "modified": d.stat().st_mtime, "current": d == self.folder})
        return sorted(out, key=lambda s: s["modified"], reverse=True)

    def _check_idle(self):
        if self.session.busy:
            raise RuntimeError("wait for the Frame being shot")
        if self.export_state and self.export_state["running"]:
            raise RuntimeError("wait for the Export to finish")

    def new_session(self, name=None):
        name = (name or "").strip() or time.strftime("%Y-%m-%d %H.%M.%S")
        if BAD_NAME.search(name) or name in (".", ".."):
            raise ValueError("a session name cannot contain / or \\")
        with self.lock:
            self._check_idle()
            folder, n = self.root / name, 2
            while folder.exists():
                folder, n = self.root / f"{name} ({n})", n + 1
            folder.mkdir(parents=True)
            self.folder, self.frames, self.export_state = folder, [], None
        log.info("stop motion: new session %s", folder)
        return self.snapshot()

    def continue_session(self, name):
        folder = self.root / name
        if BAD_NAME.search(name) or not folder.is_dir() or folder.parent != self.root:
            raise ValueError(f"no session called {name}")
        with self.lock:
            self._check_idle()
            self.folder, self.frames, self.export_state = folder, scan_frames(folder), None
        log.info("stop motion: continuing session %s (%d Frames)", folder, len(self.frames))
        return self.snapshot()

    def session_thumb(self, name):
        folder = self.root / name
        if BAD_NAME.search(name) or folder.parent != self.root:
            return None
        frames = scan_frames(folder)
        return frame_image(frames[-1]["image"]) if frames else None

    def _need_folder(self):
        if not self.folder:
            raise RuntimeError("choose a session first")
        return self.folder

    # ---- Frames

    def target(self, name, when=None, preview=False):
        ext = Path(name).suffix.upper() or ".JPG"
        return self._need_folder() / f"{self.number:04d}{ext}"

    def shoot(self):
        with self.lock:
            folder = self._need_folder()
            folder.mkdir(parents=True, exist_ok=True)
            used = [int(m.group(1)) for p in list(folder.iterdir()) + list((folder / "removed").glob("*"))
                    if (m := FRAME_NAME.match(p.name))]          # never reuse a number, removed Frames included
            self.number = max(used, default=0) + 1
        files = self.session.shoot()
        if not files:
            raise RuntimeError("the camera did not deliver a picture")
        viewable = [f for f in files if f["kind"] in ("JPEG", "Preview")] or files
        frame = {"n": self.number, "files": files, "image": viewable[0]["path"]}
        with self.lock:
            self.frames.append(frame)
        log.info("stop motion: Frame %d (%s)", self.number, ", ".join(f["name"] for f in files))
        return self._frame_json(frame)

    def remove(self, n):
        with self.lock:
            frame = next((f for f in self.frames if f["n"] == n), None)
            if not frame:
                raise KeyError(n)
            removed = self.folder / "removed"
            removed.mkdir(exist_ok=True)
            for f in frame["files"]:
                p = Path(f["path"])
                if p.exists():
                    p.rename(removed / p.name)
            self.frames.remove(frame)
        log.info("stop motion: Frame %d moved to %s", n, removed)
        return self.snapshot()

    def image(self, n):
        frame = next((f for f in self.frames if f["n"] == n), None)
        return frame_image(frame["image"]) if frame else None

    # ---- Export

    def export(self, fps, fmt, height):
        if fmt not in FORMATS:
            raise ValueError("unknown format")
        fps, height = int(fps), int(height)
        if not 1 <= fps <= 60 or not 120 <= height <= 4320:
            raise ValueError("frame rate must be 1 to 60, size 120 to 4320 pixels high")
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg is not installed")
        with self.lock:
            self._check_idle()
            folder, frames = self._need_folder(), list(self.frames)
            if not frames:
                raise RuntimeError("no Frames to export")
            ext, muxer, options, _ = FORMATS[fmt]
            out, n = folder / f"{folder.name} {fps}fps{ext}", 2
            while out.exists():
                out, n = folder / f"{folder.name} {fps}fps ({n}){ext}", n + 1
            self.export_state = {"running": True, "done": 0, "total": len(frames), "format": fmt, "fps": fps,
                                 "output": str(out), "error": None}
        threading.Thread(target=self._export, args=(frames, fps, muxer, options, height, out), daemon=True).start()
        return self.export_state

    def _export(self, frames, fps, muxer, options, height, out):
        tmp = Path(tempfile.mkdtemp(prefix="sony-remote-export-"))
        part = out.with_name(f".{out.name}.part")
        try:
            # number the inputs 1..N (removed Frames leave gaps); RAW-only Frames use their embedded preview
            for i, f in enumerate(frames, 1):
                src, link = Path(f["image"]), tmp / f"{i:06d}.jpg"
                if src.suffix.upper() == ".ARW":
                    link.write_bytes(frame_image(src) or b"")
                else:
                    os.symlink(src, link)
            # one size for the whole video: the first Frame's shape, upright, at the chosen height
            first = frame_image(frames[0]["image"])
            w, h = (first and jpeg_size(first)) or (3, 2)
            if first and _orientation_of(first) in (5, 6, 7, 8):          # the preview carries the photo's orientation
                w, h = h, w
            height -= height % 2
            width = max(2, round(height * w / h / 2) * 2)
            fit = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1")
            vf = (f"{fit},split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
                  if muxer == "gif" else f"{fit},format=yuv420p")
            cmd = ["ffmpeg", "-y", "-v", "error", "-nostats", "-progress", "pipe:1", "-framerate", str(fps),
                   "-i", str(tmp / "%06d.jpg"), "-vf", vf, *options, "-f", muxer, str(part)]
            log.info("stop motion: exporting %d Frames to %s", len(frames), out)
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for line in proc.stdout:
                if line.startswith("frame="):
                    with self.lock:
                        self.export_state["done"] = min(int(line.split("=", 1)[1] or 0), len(frames))
            err = proc.stderr.read()
            if proc.wait() != 0:
                raise RuntimeError(err.strip().splitlines()[-1] if err.strip() else f"ffmpeg failed ({proc.returncode})")
            os.replace(part, out)
            with self.lock:
                self.export_state.update(running=False, done=len(frames), size=out.stat().st_size)
            log.info("stop motion: exported %s", out)
            if self.notify:
                self.notify("Stop‑motion video saved", out.name, out.parent)
        except Exception as e:
            log.error("stop motion export failed: %s", e)
            with self.lock:
                self.export_state.update(running=False, error=str(e))
            if self.notify:
                self.notify("Stop‑motion Export failed", str(e), None)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            if part.exists():
                part.unlink()

    # ---- state

    def _frame_json(self, f):
        return {"n": f["n"], "files": [{"name": x["name"], "kind": x["kind"], "size": x["size"]} for x in f["files"]]}

    def snapshot(self):
        with self.lock:
            return {"folder": str(self.folder) if self.folder else None, "name": self.folder.name if self.folder else None,
                    "frames": [self._frame_json(f) for f in self.frames], "export": self.export_state}

    def detach(self):
        """Give the camera session back to the Remote Workspace."""
        if self.session.target == self.target:
            del self.session.target        # back to the class method


def _orientation_of(jpeg):
    """Orientation tag of a JPEG in memory (as added by with_orientation)."""
    i = jpeg.find(b"Exif\x00\x00")
    return tiff_orientation(jpeg, i + 6) if i >= 0 else 1
