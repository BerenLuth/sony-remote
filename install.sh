#!/bin/sh
# Install Sony Remote for this user: the `sony-remote` command and an entry in the applications menu.
#
#   ./install.sh            check the system programs it needs, offer to install the missing ones, install the app
#   ./install.sh --check    only report what is installed and what is missing
#   ./install.sh --yes      install missing packages without asking
#   ./install.sh --no-deps  skip the check (install the app only)
#   ./install.sh --dev      run the app from this folder instead of a copy (for development)
#
# The app is plain Python (standard library only) plus common system programs. Missing programs are installed
# with the distribution's own package manager (pacman, apt, dnf or zypper), which asks for your password.
set -eu

SRC=$(cd "$(dirname "$0")" && pwd)
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN="$HOME/.local/bin"
APPS="$DATA/applications"
ICONS="$DATA/icons/hicolor/scalable/apps"
APPDIR="$DATA/sony-remote/app"

CHECK_ONLY=0 YES=0 DEPS=1 DEV=0
for arg in "$@"; do
    case "$arg" in
        --check) CHECK_ONLY=1 ;;
        --yes|-y) YES=1 ;;
        --no-deps) DEPS=0 ;;
        --dev) DEV=1 ;;
        -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $arg (see --help)" >&2; exit 2 ;;
    esac
done

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
ask() {   # ask "question" -> 0 for yes (default yes)
    [ "$YES" = 1 ] && return 0
    [ -t 0 ] || return 1
    printf '%s [Y/n] ' "$1"
    read -r answer || return 1
    case "$answer" in [nN]*) return 1 ;; *) return 0 ;; esac
}

# ---------------------------------------------------------------- package manager

PM=""
for pm in pacman apt-get dnf zypper; do
    command -v "$pm" >/dev/null 2>&1 && { PM=$pm; break; }
done

# pkg <key>: package name for the current package manager ("" when it has none)
pkg() {
    case "$PM:$1" in
        pacman:python)   echo python ;;           apt-get:python)  echo python3 ;;
        dnf:python)      echo python3 ;;          zypper:python)   echo python3 ;;
        pacman:libusb)   echo libusb ;;           apt-get:libusb)  echo libusb-1.0-0 ;;
        dnf:libusb)      echo libusb1 ;;          zypper:libusb)   echo libusb-1_0-0 ;;
        pacman:udisks)   echo udisks2 ;;          apt-get:udisks)  echo udisks2 ;;
        dnf:udisks)      echo udisks2 ;;          zypper:udisks)   echo udisks2 ;;
        pacman:xdg)      echo xdg-utils ;;        apt-get:xdg)     echo xdg-utils ;;
        dnf:xdg)         echo xdg-utils ;;        zypper:xdg)      echo xdg-utils ;;
        pacman:nmcli)    echo networkmanager ;;   apt-get:nmcli)   echo network-manager ;;
        dnf:nmcli)       echo NetworkManager ;;   zypper:nmcli)    echo NetworkManager ;;
        pacman:notify)   echo libnotify ;;        apt-get:notify)  echo libnotify-bin ;;
        dnf:notify)      echo libnotify ;;        zypper:notify)   echo libnotify-tools ;;
        pacman:gio)      echo glib2 ;;            apt-get:gio)     echo libglib2.0-bin ;;
        dnf:gio)         echo glib2 ;;            zypper:gio)      echo glib2-tools ;;
        pacman:yad)      echo yad ;;              apt-get:yad)     echo yad ;;
        dnf:yad)         echo yad ;;              zypper:yad)      echo yad ;;
        pacman:ffmpeg)   echo ffmpeg ;;           apt-get:ffmpeg)  echo ffmpeg ;;
        dnf:ffmpeg)      echo ffmpeg-free ;;      zypper:ffmpeg)   echo ffmpeg ;;
        *) echo "" ;;
    esac
}

# ---------------------------------------------------------------- dependency check

has_python() { command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; }
has_libusb() { python3 -c 'import ctypes.util, sys; sys.exit(not ctypes.util.find_library("usb-1.0"))' 2>/dev/null; }
has() { command -v "$1" >/dev/null 2>&1; }

MISSING=""        # package keys to install
MISSING_REQUIRED=0
check() {   # check <key> <required 1|0> <test command...> -- description
    key=$1 required=$2; shift 2
    desc=""
    cmd=""
    while [ $# -gt 0 ] && [ "$1" != "--" ]; do cmd="$cmd $1"; shift; done
    shift; desc="$*"
    if eval "$cmd"; then
        printf '  \033[32mok\033[0m       %s\n' "$desc"
    else
        if [ "$required" = 1 ]; then
            printf '  \033[31mmissing\033[0m  %s\n' "$desc"; MISSING_REQUIRED=1
        else
            printf '  \033[33mmissing\033[0m  %s (optional)\n' "$desc"
        fi
        MISSING="$MISSING $key"
    fi
}

if [ "$DEPS" = 1 ]; then
    bold "Checking what Sony Remote needs"
    check python 1 has_python -- "Python 3.9 or newer: runs the app"
    if has_python; then
        check libusb 1 has_libusb -- "libusb: USB Remote and Stop motion (PC Remote mode)"
    fi
    check udisks 1 has udisksctl -- "udisks: reads the Memory card over USB (Mass Storage mode)"
    check xdg 1 "has xdg-open && has xdg-mime" -- "xdg-utils: opens folders, videos and the browser"
    check nmcli 0 has nmcli -- "NetworkManager: joins the Camera Wi‑Fi for you"
    check notify 0 has notify-send -- "notify-send: notifications when an Import or Export ends"
    check gio 0 has gio -- "gio: opens the Import folder with the program chosen in Settings"
    check yad 0 has yad -- "yad: folder picker in Settings (you can also type the path)"
    check ffmpeg 0 has ffmpeg -- "ffmpeg: Stop-motion video Export"
    if has chromium || has google-chrome-stable || has google-chrome || has brave; then
        printf '  \033[32mok\033[0m       %s\n' "Chromium-based browser: shows the app in its own window"
    else
        printf '  \033[33mnone\033[0m     %s\n' "Chromium-based browser (optional): without one the app opens in your default browser"
    fi

    if [ -n "$MISSING" ]; then
        PKGS=""
        for key in $MISSING; do PKGS="$PKGS $(pkg "$key")"; done
        PKGS=$(echo $PKGS)
        if [ -z "$PM" ] || [ -z "$PKGS" ]; then
            echo "Install the missing programs with your package manager, then run this script again."
        else
            case "$PM" in
                pacman)  INSTALL="sudo pacman -S --needed $PKGS" ;;
                apt-get) INSTALL="sudo apt-get install $PKGS" ;;
                dnf)     INSTALL="sudo dnf install $PKGS" ;;
                zypper)  INSTALL="sudo zypper install $PKGS" ;;
            esac
            echo
            echo "To install them: $INSTALL"
            if [ "$CHECK_ONLY" = 0 ] && ask "Install them now?"; then
                [ "$PM" = apt-get ] && sudo apt-get update
                $INSTALL
                MISSING_REQUIRED=0
                has_python && has_libusb && has udisksctl && has xdg-open || MISSING_REQUIRED=1
            fi
        fi
    fi

    # ---- camera access
    echo
    bold "Checking camera access"
    if ls /usr/lib/udev/rules.d/70-uaccess.rules /lib/udev/rules.d/70-uaccess.rules >/dev/null 2>&1; then
        printf '  \033[32mok\033[0m       %s\n' "USB cameras are usable by the logged-in user (systemd uaccess rule)"
    else
        printf '  \033[33mcheck\033[0m    %s\n' "No systemd uaccess rule found. If the USB Remote cannot open the camera, add a udev rule:"
        echo  '           SUBSYSTEM=="usb", ATTR{idVendor}=="054c", MODE="0660", TAG+="uaccess"'
        echo  '           in /etc/udev/rules.d/70-sony-remote.rules'
    fi
    GVFS_GPHOTO=""
    for f in /usr/lib/gvfs/gvfs-gphoto2-volume-monitor /usr/libexec/gvfs-gphoto2-volume-monitor \
             /usr/lib/x86_64-linux-gnu/gvfs/gvfs-gphoto2-volume-monitor /usr/lib64/gvfs/gvfs-gphoto2-volume-monitor; do
        [ -x "$f" ] && GVFS_GPHOTO=$f
    done
    if [ -n "$GVFS_GPHOTO" ] && ! systemctl --user is-enabled gvfs-gphoto2-volume-monitor.service 2>/dev/null | grep -q masked; then
        printf '  \033[33mconflict\033[0m %s\n' "The desktop's file manager takes cameras as soon as they are plugged in (gvfs-gphoto2)."
        echo  "           In PC Remote mode that blocks Sony Remote. Turning it off only stops the file manager from"
        echo  "           showing cameras and phones as photo devices; Mass Storage and the Memory card are not affected."
        if [ "$CHECK_ONLY" = 0 ] && ask "           Turn it off now?"; then
            systemctl --user mask --now gvfs-gphoto2-volume-monitor.service && echo "           turned off (undo: systemctl --user unmask gvfs-gphoto2-volume-monitor.service)"
        fi
    else
        printf '  \033[32mok\033[0m       %s\n' "No other program takes the camera over USB"
    fi
    echo
fi

[ "$CHECK_ONLY" = 1 ] && exit 0
if [ "$MISSING_REQUIRED" = 1 ]; then
    echo "Some required programs are missing: install them and run ./install.sh again." >&2
    exit 1
fi

# ---------------------------------------------------------------- the app

bold "Installing Sony Remote"
mkdir -p "$BIN" "$APPS" "$ICONS"
if [ "$DEV" = 1 ]; then
    RUNFROM=$SRC
    echo "  runs from this folder: $SRC (keep it here)"
else
    RUNFROM=$APPDIR
    rm -rf "$APPDIR"
    mkdir -p "$APPDIR"
    cp -R "$SRC/sonyremote" "$APPDIR/"
    find "$APPDIR" -name __pycache__ -type d -prune -exec rm -rf {} +
    echo "  app copied to $APPDIR"
fi

cat > "$BIN/sony-remote" <<EOF
#!/bin/sh
# Sony Remote launcher (created by install.sh)
PYTHONPATH="$RUNFROM\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m sonyremote "\$@"
EOF
chmod 755 "$BIN/sony-remote"
cp "$SRC/sonyremote/web/icon.svg" "$ICONS/sony-remote.svg"

cat > "$APPS/sony-remote.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Sony Remote
Comment=Import Shots from a Sony a6000, control it and make stop-motion videos
Exec=$BIN/sony-remote
Icon=sony-remote
Terminal=false
Categories=Graphics;Photography;
StartupWMClass=sony-remote
EOF
command -v update-desktop-database >/dev/null && update-desktop-database -q "$APPS" 2>/dev/null || true

echo "  command: $BIN/sony-remote, menu entry: Sony Remote"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "  note: $BIN is not in PATH; start it from the applications menu" ;; esac
echo "Done."
