# A local web UI served by Python's standard library

The app is a Python program using only the standard library that serves its interface to a browser window on `localhost` (opened with `chromium --app` when available). It needs nothing installed beyond what the system already has (Python, the system `libusb` through `ctypes`, `udisksctl`, `nmcli`, `yad`), and it reuses the protocol work and pages of the four earlier prototype scripts. Native folder dialogs and notifications come from `yad` and `notify-send`.

## Considered Options

- **A native toolkit (GTK or Qt):** a real desktop window, but extra packages or Python bindings to install, and a full rewrite of the interface.
- **Third‑party Python packages (gphoto2 bindings, pyusb):** installing packages was not wanted. The small PTP subset the camera needs is spoken directly through `libusb`.
