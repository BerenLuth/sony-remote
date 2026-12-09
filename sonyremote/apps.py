"""Programs that can open the Import folder: file managers and photo apps, found from the desktop entries."""
import configparser
import os
import shlex
import subprocess
from pathlib import Path

from .config import log

# photo apps that open a whole folder when given one (program name or Flatpak id -> program)
PHOTO_APPS = {"darktable": "darktable", "rawtherapee": "RawTherapee", "ART": "ART", "gthumb": "gThumb", "geeqie": "Geeqie",
              "org.darktable.Darktable": "darktable", "com.rawtherapee.RawTherapee": "RawTherapee",
              "org.gnome.gThumb": "gThumb", "org.geeqie.Geeqie": "Geeqie"}
SUGGESTED = [("darktable", "darktable", "photo library and RAW development, the closest to Lightroom"),
             ("RawTherapee", "rawtherapee", "RAW development with a folder browser")]


def app_dirs():
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    dirs = [home] + [Path(d) for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    return [d / "applications" for d in dirs]


def desktop_entries():
    """{desktop id: (path, entry)}; the first directory wins, as for the desktop itself."""
    found = {}
    for folder in app_dirs():
        for path in sorted(folder.glob("*.desktop")) if folder.is_dir() else []:
            if path.name in found or path.name == "sony-remote.desktop":
                continue
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.optionxform = str
            try:
                parser.read(path, encoding="utf-8")
                entry = dict(parser["Desktop Entry"])
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if entry.get("Type", "Application") == "Application" and entry.get("Hidden") != "true":
                found[path.name] = (path, entry)
    return found


def program_of(exec_line):
    try:
        words = shlex.split(exec_line)
    except ValueError:
        return None
    while words and (words[0] == "env" or "=" in words[0]):
        words.pop(0)
    if not words:
        return None
    if os.path.basename(words[0]) == "flatpak" and "run" in words:
        return next((w for w in words[words.index("run") + 1:] if not w.startswith("-")), None)
    return os.path.basename(words[0])


def system_default():
    try:
        r = subprocess.run(["xdg-mime", "query", "default", "inode/directory"], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or None
    except OSError:
        return None


def list_apps():
    entries = desktop_entries()
    default = system_default()
    apps, installed = [], set()
    for app_id, (_, e) in entries.items():
        prog = program_of(e.get("Exec", ""))
        if prog in PHOTO_APPS:
            kind = "photos"
            installed.add(PHOTO_APPS[prog])
        elif "inode/directory" in e.get("MimeType", "").split(";"):
            kind = "files"
        else:
            continue
        name = e.get("Name", app_id)
        if prog and prog.split(".")[-1].lower() not in name.lower():       # "Files" -> "Files (nautilus)"
            name = f"{name} ({prog})"
        apps.append({"id": app_id, "name": name, "kind": kind, "terminal": e.get("Terminal") == "true"})
    apps.sort(key=lambda a: (a["kind"], a["name"].lower()))
    default_name = entries[default][1].get("Name", default) if default in entries else default
    return {"apps": apps, "default": default_name,
            "missing": [{"name": n, "package": p, "why": w} for n, p, w in SUGGESTED if n not in installed]}


def open_folder(folder, app_id=None):
    """Open a folder with the chosen program, or the system default."""
    folder = str(folder)
    if app_id:
        path = desktop_entries().get(app_id, (None,))[0]
        if path:
            subprocess.Popen(["gio", "launch", str(path), folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return
        log.warning("%s is no longer installed: opening %s with the system default", app_id, folder)
    subprocess.Popen(["xdg-open", folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
