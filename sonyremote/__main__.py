"""Start Sony Remote: one running copy, shown in its own window (python3 -m sonyremote)."""
import argparse
import shutil
import subprocess
import sys
import urllib.request
import webbrowser

from .config import Settings, log, setup_logging
from .importlog import ImportLog

PORT = 8790


def already_running(url):
    try:
        with urllib.request.urlopen(url + "/api/ping", timeout=1) as r:
            return b"sony-remote" in r.read()
    except Exception:
        return False


def open_window(url):
    browser = next((b for b in ("chromium", "google-chrome-stable", "google-chrome", "brave") if shutil.which(b)), None)
    if browser:
        subprocess.Popen([browser, f"--app={url}", "--class=sony-remote", "--window-size=1280,860"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(prog="sony-remote", description="Manage a Sony a6000: Gallery and Remote")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-window", action="store_true", help="do not open a window")
    parser.add_argument("--card", metavar="FOLDER", help="use this folder as the Memory card (card reader)")
    args = parser.parse_args()
    url = f"http://localhost:{args.port}"

    if already_running(url):
        if not args.no_window:
            open_window(url)
        return

    setup_logging()
    from .server import App, serve                 # imported after logging is set up
    app = App(Settings(), ImportLog(), card_path=args.card)
    server = serve(app, args.port)
    log.info("Sony Remote running at %s", url)
    if not args.no_window:
        open_window(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.shutdown()
        log.info("Sony Remote stopped")


if __name__ == "__main__":
    sys.exit(main())
