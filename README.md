# sony-remote

Four small browser apps for a Sony a6000: a Wi‑Fi remote, a Wi‑Fi gallery downloader, a USB remote and a USB card browser.
What the camera offers in each mode is documented in [CAMERA_CAPABILITIES.md](CAMERA_CAPABILITIES.md).

## Sony Remote (the app)

One app with three Workspaces: **Gallery** (scroll through the Shots on the Memory card, import them to
`Import folder/YYYY/MM/` without duplicates, delete Shots, clean up old Backed up ones), **Remote** (shoot from the PC) and
**Stop motion** (take Frames one by one into a session folder, onion skin over Wi‑Fi, play them back, export
MP4, MKV, WebM or GIF with ffmpeg).
It finds the camera over USB or Wi‑Fi and explains how to connect it when it is not found.

```
./install.sh          # checks and installs what it needs, adds the `sony-remote` command and a menu entry
sony-remote           # or: python3 -m sonyremote
```

### Install on another PC

Works on Linux desktops with NetworkManager and systemd (Arch, Debian/Ubuntu, Fedora, openSUSE and their
derivatives). No root is needed for the app itself; only missing system packages are installed with `sudo`.

1. **Copy this folder** to the other PC: a USB stick, `scp -r sony-remote other-pc:`, or an archive made with
   `tar czf sony-remote.tar.gz sony-remote` and unpacked there with `tar xzf sony-remote.tar.gz`.
   Only `sonyremote/`, `install.sh` and `uninstall.sh` are needed.
2. **Run the installer** from inside the folder, as your normal user (not with `sudo`):
   ```
   cd sony-remote
   ./install.sh
   ```
   It lists what the app needs and what is missing, then offers to install the missing programs with the
   distribution's package manager (pacman, apt, dnf or zypper), which asks for your password:

   | Program | Needed for | |
   |---|---|---|
   | Python 3.9+ | the app itself | required |
   | libusb | Remote and Stop motion over USB (PC Remote) | required |
   | udisks2 | reading the Memory card over USB (Mass Storage) | required |
   | xdg-utils | opening folders, videos and the browser | required |
   | NetworkManager | joining the Camera Wi‑Fi for you | optional |
   | libnotify (`notify-send`) | notifications when an Import or Export ends | optional |
   | gio (glib2) | opening the Import folder with the program chosen in Settings | optional |
   | yad | folder picker in Settings | optional |
   | ffmpeg | Stop‑motion video Export | optional |
   | Chromium, Chrome or Brave | the app in its own window (otherwise the default browser) | optional, not installed for you |

   It also checks USB access to the camera. On GNOME‑based desktops (Ubuntu, Fedora…) the file manager grabs
   cameras as soon as they are plugged in, which blocks PC Remote: the installer offers to turn that off
   (it only stops the file manager from showing cameras and phones as photo devices).
3. **Start it** from the applications menu (**Sony Remote**) or with `sony-remote` in a terminal.
   The installer copies the app to `~/.local/share/sony-remote/app`, so the copied folder can be deleted.

Installer options: `--check` only reports what is installed and missing, `--yes` installs missing packages
without asking, `--no-deps` skips the check, `--dev` runs the app from this folder instead of a copy (for
development: changes apply at the next start).

**First use on the new PC**

- Open **Settings** (gear icon) and choose the Import folder, Stop‑motion folder, Remote folder and the program
  that opens folders. Defaults are under `~/Pictures/Sony/`.
- **Wi‑Fi:** start Smart Remote or Send to Smartphone on the camera and join its network (`DIRECT-xxxx:ILCE-6000`)
  once from the desktop, with the password the camera shows. Then choose it under **Camera Wi‑Fi** in Settings,
  and from then on the app joins and leaves it for you. The app never stores the password itself.
- **USB:** set **Menu › Setup › USB Connection** to **Mass Storage** for the Gallery or **PC Remote** for Remote
  and Stop motion, then plug the camera in.
- The Import log is per PC: Shots imported on another PC show as not imported here. To keep the same state,
  copy `~/.config/sony-remote/import-log.jsonl` too, along with the imported files: a Shot counts as Backed up only
  when its PC copy is found, unchanged, in this PC's Import folder.

**Update:** copy the new folder over the old one and run `./install.sh` again (settings and the Import log are
kept), then Quit and restart the app.
**Uninstall:** `./uninstall.sh` removes the command, the menu entry and the copied app, and keeps
`~/.config/sony-remote/` (Settings, Import log, app log) and every imported Shot.

The sections below describe the older single-mode prototypes, kept until the app replaces them.

## Remote control (`sony_remote.py`)

Browser remote for a Sony a6000 (and similar cameras with the Camera Remote API) over Wi‑Fi:
live view, shutter, hold‑to‑zoom, self‑timer, exposure compensation and shooting info.

### Run

1. On the camera, start **Smart Remote Embedded** (or Smart Remote Control).
2. Connect this PC to the camera's Wi‑Fi (`DIRECT-xxxx:ILCE-6000`).
3. `python3 sony_remote.py` and the page opens at http://localhost:8000

Only the Python standard library is needed. Options: `--port`, `--endpoint`, `--no-browser`.

Keys: `Space` shutter, hold `+` / `-` to zoom.

### Live view in other programs

The app serves the live view as a standard MJPEG stream at http://localhost:8000/stream

- `mpv http://localhost:8000/stream` or `ffplay http://localhost:8000/stream`
- OBS: add a Media Source with that URL (uncheck "Local File")

## Gallery downloader (`sony_gallery.py`)

1. On the camera choose **Send to Smartphone > Select on Smartphone**.
2. Connect this PC to the camera's Wi‑Fi.
3. `python3 sony_gallery.py` and the page opens at http://localhost:8001

Pick a day on the left, select photos (click, shift+click for a range, or the select buttons),
choose **Original** or **2 MP**, then **Download**. Double‑click a photo to preview it.
Files go to `~/Pictures/Sony/<date>/` (change with `--out`), keep the photo's date,
and are skipped if already downloaded.

RAW (.ARW) files cannot be downloaded over Wi‑Fi: the camera only offers JPEGs this way.
For RAW, copy from the SD card or connect the camera by USB (Mass Storage mode).
Original JPEGs download at about 3.5 MB/s.

## USB remote (`sony_usb.py`)

1. On the camera set **USB Connection > PC Remote** and plug it in.
2. `python3 sony_usb.py` and the page opens at http://localhost:8002

Shoot with the button or `Space`. Each photo goes straight to `~/Pictures/Sony/usb/<date>/`
(change with `--out`), **RAW included**, and the JPEG appears in the page. File names get a time prefix
(`20261209-133717_DSC01532.ARW`) so nothing is overwritten. Quality, drive mode, image size and
aspect ratio can be changed from the page. Exposure settings stay locked in Intelligent Auto.

Needs only the Python standard library and the system `libusb`. Close gphoto2 or other camera
programs first: only one program can use the camera at a time. No live view over USB.

## USB card browser (`sony_card.py`)

1. On the camera set **USB Connection > Mass Storage** and plug it in.
2. `python3 sony_card.py` and the page opens at http://localhost:8003

The camera is found by its USB ID and its card is mounted **read‑only** (through udisks, no root needed).
Shows every photo (JPEG and RAW) and video, grouped by day, with a Photos / Videos filter.
Select (click, shift+click, or the select buttons), pick **RAW + JPEG**, **RAW** or **JPEG** for photos,
then **Copy to PC**. Double‑click to preview a photo or play a video. Files go to
`~/Pictures/Sony/<date>/` (change with `--out`), keep their card time, and are skipped if already copied
(also those downloaded with the Wi‑Fi gallery). **Eject** unmounts the card so the camera can be unplugged.

Works with a card reader too: `python3 sony_card.py --path /run/media/$USER/disk`.
Copies at about 14 MB/s.

## Notes

- The camera's API address depends on its mode: `192.168.122.1:8080` in remote mode.
  In media‑sharing mode it sits at `10.0.0.1` and has no remote API.
- Smart Remote Embedded allows only still photos, a 0 or 2 s self‑timer, and read‑only
  exposure values. Zoom only moves a power‑zoom lens. Exposure compensation reads 0 in Auto modes.
- Live view is 640×424 at about 16 fps.
