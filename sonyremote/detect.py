"""Finding the camera: which Camera mode it is in, over which Transport, and Wi-Fi helpers."""
import json
import re
import subprocess
import urllib.request
from pathlib import Path

SONY_VENDOR = "054c"
REMOTE_API = "http://192.168.122.1:8080/sony/camera"
DLNA_DESC = "http://10.0.0.1:64321/DmsRmtDesc.xml"

MODES = {
    "mass_storage": {"transport": "usb", "workspace": "gallery", "label": "Mass Storage",
                     "menu": "Menu › Setup › USB Connection › Mass Storage"},
    "pc_remote": {"transport": "usb", "workspace": "remote", "label": "PC Remote",
                  "menu": "Menu › Setup › USB Connection › PC Remote"},
    "send_to_smartphone": {"transport": "wifi", "workspace": "gallery", "label": "Send to Smartphone",
                           "menu": "Playback › Send to Smartphone › Select on Smartphone"},
    "smart_remote": {"transport": "wifi", "workspace": "remote", "label": "Smart Remote",
                     "menu": "Menu › Application › Application List › Smart Remote Embedded"},
}
USB_PRODUCTS = {"07c4": "mass_storage", "094e": "pc_remote"}


def usb_mode():
    """Camera mode of a Sony camera on USB, or None."""
    for dev in Path("/sys/bus/usb/devices").iterdir():
        try:
            if (dev / "idVendor").read_text().strip() == SONY_VENDOR:
                return USB_PRODUCTS.get((dev / "idProduct").read_text().strip())
        except OSError:
            continue
    return None


def local_ipv4():
    out = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True).stdout
    return re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", out)


def _answers(url, body=None, timeout=1.5):
    try:
        req = urllib.request.Request(url, body, {"Content-Type": "application/json"} if body else {})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def wifi_mode():
    """Camera mode of a camera reachable over Wi-Fi, or None. Only probes when the PC is on a camera network."""
    ips = local_ipv4()
    if any(ip.startswith("192.168.122.") for ip in ips):
        body = json.dumps({"method": "getVersions", "params": [], "id": 1, "version": "1.0"}).encode()
        if _answers(REMOTE_API, body):
            return "smart_remote"
    if any(ip.startswith("10.0.") for ip in ips) and _answers(DLNA_DESC):
        return "send_to_smartphone"
    return None


def detect():
    usb, wifi = usb_mode(), wifi_mode()
    return {"usb": usb, "wifi": wifi}


def for_workspace(workspace, found):
    """Which Camera mode to use for a Workspace (USB first), or why none can be used."""
    workspace = "remote" if workspace == "stopmotion" else workspace     # Stop motion uses the Remote's modes
    for transport in ("usb", "wifi"):
        mode = found.get(transport)
        if mode and MODES[mode]["workspace"] == workspace:
            return {"ok": True, "mode": mode, "transport": transport, **MODES[mode]}
    wrong = [{"mode": m, "transport": t, **MODES[m]} for t, m in found.items() if m]
    needed = [{"mode": m, **info} for m, info in MODES.items() if info["workspace"] == workspace]
    return {"ok": False, "wrong": wrong, "needed": needed}


# ---------------------------------------------------------------- NetworkManager

def _nmcli(*args):
    r = subprocess.run(["nmcli", "-t", *args], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "nmcli failed")
    return [re.split(r"(?<!\\):", line) for line in r.stdout.splitlines() if line]


def _unescape(s):
    return s.replace("\\:", ":")


def saved_wifi():
    """Wi-Fi connections saved on this PC, camera-looking names (ILCE, DIRECT) first."""
    names = [_unescape(n) for n, t in _nmcli("-f", "NAME,TYPE", "connection", "show") if t == "802-11-wireless"]
    camera_like = lambda n: bool(re.search(r"ILCE|DIRECT", n, re.I))
    return sorted(names, key=lambda n: (not camera_like(n), n.lower()))


def active_wifi():
    for name, typ in _nmcli("-f", "NAME,TYPE", "connection", "show", "--active"):
        if typ == "802-11-wireless":
            return _unescape(name)
    return None


def connect_wifi(name):
    _nmcli("connection", "up", "id", name)


def has_other_internet():
    """True when a default route exists that is not over Wi-Fi (USB tethering, Ethernet)."""
    out = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True).stdout
    devs = re.findall(r"dev (\S+)", out)
    return any(not d.startswith("wl") for d in devs)


# ---------------------------------------------------------------- mounting (udisks)

def mounts():
    out = {}
    for line in Path("/proc/mounts").read_text().splitlines():
        dev, mnt, _fs, opts = line.split()[:4]
        out[dev] = (re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1), 8)), mnt), opts.split(","))
    return out


def sony_partitions():
    found = []
    for blk in sorted(Path("/sys/block").glob("sd*")):
        dev = (blk / "device").resolve()
        usb = next((p for p in [dev, *dev.parents] if (p / "idVendor").exists()), None)
        if usb and (usb / "idVendor").read_text().strip() == SONY_VENDOR:
            found += [f"/dev/{p.name}" for p in sorted(blk.glob(blk.name + "[0-9]*"))] or [f"/dev/{blk.name}"]
    return found


def udisks(action, dev, options=None):
    cmd = ["udisksctl", action, "-b", dev] + (["-o", options] if options else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip())
    m = re.search(r" at (.+?)\.?$", r.stdout.strip())
    return m.group(1) if m else None
