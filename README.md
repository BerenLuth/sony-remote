# Sony Remote

A Linux desktop app for the **Sony a6000** (ILCE‑6000): browse the photos and videos on the camera and import
them to your PC without duplicates, shoot from the PC with live view, and make stop‑motion videos. It works over
**USB** or **Wi‑Fi**, finds the camera by itself and explains how to connect it when it is not found.

![Gallery](docs/screenshots/gallery.png)

- **Gallery**: every Shot on the Memory card in one scrolling timeline, grouped by day. Import to
  `Import folder/YYYY/MM/`, RAW included if you want, and the app remembers what is already imported, even if you
  move or rename the copies later. Delete Shots from the camera, with a warning for any that are not backed up.
- **Remote**: shoot from the PC. Over Wi‑Fi with live view; over USB with full‑size files, RAW included, straight
  to the PC, and camera settings (quality, drive mode, image size, aspect ratio) that you can change.
- **Stop motion**: take Frames one by one into a session folder, see the previous Frame over the live view (onion
  skin), play the sequence back at any speed and export it as MP4, MKV, WebM or GIF.

Pure Python standard library plus common system tools: no Python packages to install, no account, nothing leaves
your PC. The page runs in its own window on `localhost`.

> **Tested on** a Sony a6000, firmware 3.21, on Arch Linux. Other Sony cameras with the same Wi‑Fi apps (Smart
> Remote, Send to Smartphone) and USB modes may work, but have not been tried.

## Install

On any Linux desktop with NetworkManager and systemd (Arch, Debian, Ubuntu, Fedora, openSUSE and derivatives):

```sh
git clone https://github.com/BerenLuth/sony-remote.git
cd sony-remote
./install.sh
```

Run the installer as your normal user, not with `sudo`. It checks what the app needs, offers to install what is
missing with your distribution's package manager (pacman, apt, dnf or zypper; it asks for your password), and
then adds a **Sony Remote** entry to the applications menu and a `sony-remote` command. The app is copied to
`~/.local/share/sony-remote/app`, so the cloned folder can be deleted afterwards.

| Program | Used for | |
|---|---|---|
| Python 3.9+ | the app | required |
| libusb | Remote and Stop motion over USB | required |
| udisks2 | reading the Memory card over USB | required |
| xdg-utils | opening folders, videos and the browser | required |
| NetworkManager | joining the camera's Wi‑Fi for you | optional |
| libnotify | notifications when an Import or an Export ends | optional |
| gio (glib2) | opening the Import folder with the program chosen in Settings | optional |
| yad | the folder picker in Settings | optional |
| ffmpeg | Stop‑motion Export | optional |
| Chromium, Chrome or Brave | the app in its own window (otherwise your default browser) | optional, not installed for you |

The installer also checks USB access to the camera. On GNOME‑based desktops (Ubuntu, Fedora…) the file manager
grabs any camera as soon as it is plugged in, which blocks the USB Remote; the installer offers to turn that off.
This only stops the file manager from showing cameras and phones as photo devices.

| Option | |
|---|---|
| `./install.sh --check` | only report what is installed and what is missing |
| `./install.sh --yes` | install missing packages without asking |
| `./install.sh --no-deps` | skip the check, install the app only |
| `./install.sh --dev` | run the app from the cloned folder instead of a copy (for development) |

**Update**: `git pull && ./install.sh`, then restart the app. Settings and the Import log are kept.
**Uninstall**: `./uninstall.sh` removes the app, the command and the menu entry. Your Settings, the Import log
(`~/.config/sony-remote/`) and every imported photo stay where they are.

## Connect the camera

Start **Sony Remote** from the applications menu and pick a Workspace. The app tells you if the camera is in the
wrong mode for it.

![Home](docs/screenshots/home.png)

| | Gallery | Remote and Stop motion |
|---|---|---|
| **USB** | **Menu › Setup › USB Connection › Mass Storage**, then plug in. Everything: RAW, videos, deleting. | **USB Connection › PC Remote**. Full‑size files and RAW, settings, no live view. |
| **Wi‑Fi** | **Playback › Send to Smartphone › Select on Smartphone**. JPEG photos only. | **Menu › Application › Application List › Smart Remote Embedded**. Live view; exposure is set on the camera. |

**Wi‑Fi, the first time:** join the camera's network (`DIRECT-xxxx:ILCE-6000`) once from your desktop's network
menu, with the password the camera shows. Then choose it under **Camera Wi‑Fi** in Settings: from then on the
app joins it when needed and goes back to your usual network afterwards. The camera's Wi‑Fi has no internet, so
while connected to it the PC is offline unless it also has a cable or USB tethering. The app never stores the
password.

## Gallery

Scroll through the whole Memory card; the sidebar jumps to a day. Click a Shot to open it full screen, or use the
circle (or Ctrl/Shift‑click) to select. Badges show videos, RAW files and what is already imported.

- **Import** copies the selection to `Import folder/YYYY/MM/`, skipping what is already there; tick **Also import
  RAW files** to bring the `.ARW` too. A notification tells you when it is done and can open the folder.
- **Delete** (the bin button, or the Delete key) removes Shots from the camera, over USB only. It always asks
  first, and warns when a Shot is not **Backed up**, meaning imported with every file and its PC copy still
  present and unchanged.
- **Cleanup** lists the oldest months on the card and lets you delete only Shots that are Backed up, checking
  every PC copy again just before deleting. A comfortable way to free space.
- **Eject** unmounts the Memory card so the camera can be unplugged.

| | |
|---|---|
| ![Viewer](docs/screenshots/viewer.png) | ![Delete](docs/screenshots/delete.png) |

![Cleanup](docs/screenshots/cleanup.png)

The app keeps its own Import log, so the import state survives renaming, moving or editing the copies on the PC.
After deleting Shots, run **Menu › Setup › Recover Image DB** on the camera before shooting again, so its playback
list matches the card. A card reader works too: `sony-remote --card /path/to/card`.

## Remote

Press **Shoot** (or Space). Over USB each photo, RAW included, is saved straight to the Remote folder
(`Remote folder/YYYY/MM/`) and **not** to the Memory card, and quality, drive mode, image size and aspect ratio can
be changed from the panel. Over Wi‑Fi you get live view, zoom for power‑zoom lenses and the self‑timer; the photo
stays on the Memory card and a Preview (about 2 MP) is saved on the PC.

![Remote](docs/screenshots/remote.png)

## Stop motion

Each session is a folder (`Stop-motion folder/<session>/0001.JPG`, `0002.JPG`…). When you open the Workspace you
continue a previous session or start a new one.

- **Frame** (or Space) takes the next Frame. Over Wi‑Fi the last Frame is shown see‑through over the live view
  (**onion skin**, adjustable), so you can place things exactly.
- **Play** the sequence at 1 to 30 fps, step with ← →, or click the filmstrip. Removed Frames go to a `removed/`
  folder, never lost.
- **Export video** asks for the frame rate, the format (MP4, MKV, WebM, GIF) and the size, and saves the video in
  the session folder.

| | |
|---|---|
| ![Stop motion](docs/screenshots/stopmotion.png) | ![Export](docs/screenshots/export.png) |

A GIF exported by the app: ![Bouncing ball](docs/screenshots/stopmotion-sample.gif)

Over USB, Frames are full size (RAW too, if the camera is set to RAW + JPEG) but there is no live view, so no
onion skin; frame the shot on the camera's screen. Over Wi‑Fi, Frames are the camera's Previews.

## Settings and files

![Settings](docs/screenshots/settings.png)

| What | Where |
|---|---|
| Imported Shots | `~/Pictures/Sony/YYYY/MM/` (Import folder, changeable) |
| Remote Shots | `~/Pictures/Sony/Remote/` |
| Stop‑motion sessions and their videos | `~/Pictures/Sony/Stop motion/` |
| Settings, Import log, app log | `~/.config/sony-remote/` |
| Cache (photo shapes for the Gallery layout) | `~/.cache/sony-remote/` |

The Import log is per PC: on a new PC every Shot shows as not imported until you copy
`~/.config/sony-remote/import-log.jsonl` along with the imported files.

## Limitations

These come from the camera, not the app (details in [CAMERA_CAPABILITIES.md](CAMERA_CAPABILITIES.md)):

- Over Wi‑Fi the Gallery offers JPEG photos only (no RAW, no videos) and cannot delete.
- In Smart Remote, exposure settings are read‑only and only still photos can be taken.
- Over USB (PC Remote) there is no live view.
- The camera works in one mode at a time, and only the camera can switch modes.

## Development

```sh
python3 -m sonyremote                       # run from the clone, opens its own window on http://localhost:8790
python3 -m sonyremote --no-window --port 8791 --card DIR   # use a folder as the Memory card
./install.sh --dev                          # menu entry and command that run this folder
```

No build step and no third‑party Python packages ([why](docs/adr/0003-local-web-ui-stdlib.md)). The code is in
`sonyremote/`, the page in `sonyremote/web/`. The words used in the code and the interface are defined in
[GLOSSARY.md](GLOSSARY.md), design decisions are in [docs/adr/](docs/adr/), and what the camera really does in
each mode, verified on the device, is in [CAMERA_CAPABILITIES.md](CAMERA_CAPABILITIES.md).

The repository also keeps four earlier single‑mode prototypes, which the app replaces: `sony_remote.py` (Wi‑Fi
remote), `sony_gallery.py` (Wi‑Fi download), `sony_usb.py` (USB remote) and `sony_card.py` (USB card browser).
Each runs on its own with `python3 <file>` and opens a page on `localhost`.

Screenshots use generated sample images and a simulated camera.

---

Not affiliated with or endorsed by Sony. Sony, Alpha and ILCE are trademarks of Sony Group Corporation.
