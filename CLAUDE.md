# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Linux tools for a Sony a6000 (ILCE‑6000), firmware 3.21: control it and bring its photos and videos to the PC, over Wi‑Fi or USB. Pure Python standard library plus system tools (`libusb` through `ctypes`, `udisksctl`, `nmcli`, `yad`, `notify-send`). **Do not add third‑party Python packages** (see `docs/adr/0003`).

The repo holds the new single app in `sonyremote/` (a package, work in progress) and the four older prototypes, one per camera mode, which it replaces. The app's design (Workspaces "Gallery" and "Remote") is settled in `GLOSSARY.md` and `docs/adr/`. Use the glossary's terms (Shot, Import, Import log, Backed up, Cleanup window, Workspace, Camera mode, Transport, Memory card, Preview…) in code, UI text and docs, and avoid the words it lists under _Avoid_.

`CAMERA_CAPABILITIES.md` is the reference for what the camera really does in each mode, all verified on the device. Check it before assuming an API exists, and update it when you verify something new. Mark anything not tested as such.

## Running

The app (Workspaces Gallery, Remote and Stop motion, Settings in `~/.config/sony-remote/`, caches in `~/.cache/sony-remote/`):

```
python3 -m sonyremote                 # opens its own chromium --app window -> http://localhost:8790
python3 -m sonyremote --no-window --port 8791 --card DIR   # use a folder as the Memory card (tests, card reader)
./install.sh --dev / ./uninstall.sh   # user-level `sony-remote` command and menu entry, run from this folder
./install.sh --check                  # report missing system programs (plain ./install.sh copies the app)
```

Test with a separate `XDG_CONFIG_HOME` and Import folder in the scratchpad so the real settings, Import log and
`~/Pictures` stay untouched. Modules: `detect` (Camera mode, Wi‑Fi through nmcli, udisks), `gallery` (UsbSource,
WifiSource: Shots), `importlog`, `jobs` (Import, Cleanup), `ptp`, `remote` (WifiRemote, UsbRemote; one camera session shared by Remote and Stop motion), `stopmotion` (sessions,
Frames, Export through ffmpeg), `apps` (program chosen to open folders), `server` (JSON API),
`web/` (one page, hash routes). Page JS check: `node --check sonyremote/web/app.js`.
UI checks that need clicks: drive headless chromium over the DevTools protocol (`--remote-debugging-port`); the Wi‑Fi
Remote can be faked with a small JSON‑RPC server that returns live view packets, by patching `detect.detect` and the
`WifiRemote` endpoint in a launcher script.

The older prototypes:

```
python3 sony_remote.py    # Wi-Fi, camera in Smart Remote          -> http://localhost:8000
python3 sony_gallery.py   # Wi-Fi, camera in Send to Smartphone    -> http://localhost:8001
python3 sony_usb.py       # USB, camera in PC Remote               -> http://localhost:8002
python3 sony_card.py      # USB, camera in Mass Storage            -> http://localhost:8003
```

Common flags: `--port`, `--no-browser`, `--out` (download folder). `sony_card.py --path DIR` works on any card folder (card reader).

There is no build step and no test suite yet. Checks used so far:

- `python3 -m py_compile <file>.py`
- inline page JS: `sed -n '/<script>/,/<\/script>/p' page.html | sed '1d;$d' > /tmp/x.js && node --check /tmp/x.js`
- UI check: `chromium --headless=new --disable-gpu --window-size=1200,800 --virtual-time-budget=8000 --screenshot=out.png http://localhost:PORT/` (pages accept `?day=YYYY-MM-DD` in `card.html`)

## Architecture (shared by all four prototypes)

Each script is one file: a protocol client for one Camera mode, a state or worker object, and a `ThreadingHTTPServer` that serves one HTML page (`index.html`, `gallery.html`, `usb.html`, `card.html`) plus a small JSON API. The page polls `/api/state` or `/api/status` about once a second and POSTs actions. Long work (downloads, copies) runs in a background worker thread with a job dict guarded by a `Condition`. Files are written as `.part` and renamed when complete.

| Script | Camera mode | Protocol | Address |
|---|---|---|---|
| `sony_remote.py` | Smart Remote (Wi‑Fi) | Sony Camera Remote API, JSON‑RPC POST | `http://192.168.122.1:8080/sony/camera` |
| `sony_gallery.py` | Send to Smartphone (Wi‑Fi) | UPnP/DLNA ContentDirectory (SOAP `Browse`) | `http://10.0.0.1:64321/DmsRmtDesc.xml`, files on `:60151` |
| `sony_usb.py` | PC Remote (USB `054c:094e`) | PTP with Sony SDIO extensions over libusb bulk transfers | interface 0, EP out `0x02`, in `0x81` |
| `sony_card.py` | Mass Storage (USB `054c:07c4`) | plain files, mounted read‑only with `udisksctl` | `DCIM/`, `PRIVATE/M4ROOT/` |

Camera behaviour the code depends on (details in `CAMERA_CAPABILITIES.md`):

- **Wi‑Fi addresses change with the mode**: 192.168.122.1 in Smart Remote, 10.0.0.1 in Send to Smartphone. No API can switch modes. Only the camera can.
- **Remote API**: call `startRecMode`, then wait about 3 s for the full method list. Live view is HTTP packets (8‑byte header, 128‑byte payload header, JPEG). Many methods return HTTP 403 (locked behind `actEnableMethods`; deliberately not used).
- **DLNA**: at most 50 entries per `Browse` (always page). Download URLs need their query string. No range requests. JPEG only (no RAW, no video).
- **PTP**: session = `OpenSession`, `SDIO_Connect` phases 1 and 2, `SDIO_GetExtDeviceInfo(0xC8)`, `SDIO_Connect` phase 3. Read settings with `0x9209`, buttons with `0x9207`, setting values with `0x9205` (the new value appears after about 0.5 to 1 s). A capture is fetched as object `0xFFFFC001` while setting `0xD215` has bit `0x8000`. **Never request live view `0xFFFFC002` or `GetStorageInfo`**: the camera stops answering, and only a USB reset (`libusb_reset_device`) recovers it. USB‑remote shots are not saved to the Memory card.
- **Mass Storage**: the card is exFAT. File mtimes read **as UTC** equal the camera clock. Embedded JPEG and ARW thumbnails lack the orientation flag (the app injects it). Videos are XAVC S with PCM audio, so browsers often cannot play them.

## Working with the real camera

- This PC has one Wi‑Fi card. Joining the camera's Wi‑Fi (`nmcli connection up id 'DIRECT-CXE0:ILCE-6000'`) cuts internet access, including Claude's, unless USB tethering or Ethernet is up. Check `ip route` first.
- Testing the shutter writes photos to the Memory card or the PC. Changing settings changes the camera: restore what you change and tell the user.
- Servers started in the background from a tool call ignore SIGINT. Stop them with `pkill -TERM -f '^python3 -m sonyremote'` (or `'^python3 sony_card.py'`). Anchor the pattern with `^`, otherwise `pkill -f` also matches the shell running it.
