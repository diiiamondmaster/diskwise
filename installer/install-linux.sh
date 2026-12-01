#!/bin/sh
# DiskWise installer for Linux.
# Installs to ~/.local/opt/diskwise with a ~/.local/bin/diskwise launcher.
# Requires: python3 with tkinter, curl, unzip; installs smartmontools if missing.
set -e

REPO="diiiamondmaster/diskwise"
ZIP_URL="https://github.com/${REPO}/releases/latest/download/DiskWise-linux64.zip"
INSTALL_DIR="${HOME}/.local/opt/diskwise"
BIN_DIR="${HOME}/.local/bin"

say() { printf '\033[1;36m==>\033[0m %s\n' "$1"; }
err() { printf '\033[1;31m%s\033[0m\n' "$1" >&2; }

say "DiskWise installer for Linux"

# ---- dependencies -----------------------------------------------------------
for c in curl unzip python3; do
    if ! command -v "$c" >/dev/null 2>&1; then
        err "'$c' is required but not installed."
        case "$(basename "$(command -v apt-get || echo apt-get)")" in
            apt-get) echo "  sudo apt install $c" ;;
        esac
        if command -v dnf >/dev/null 2>&1; then echo "  sudo dnf install $c"; fi
        if command -v pacman >/dev/null 2>&1; then echo "  sudo pacman -S $c"; fi
        exit 1
    fi
done

# tkinter present?
if ! python3 -c "import tkinter" >/dev/null 2>&1; then
    err "python3 tkinter module is missing (python3-tk package)."
    command -v apt-get >/dev/null 2>&1 && echo "  sudo apt install python3-tk"
    command -v dnf >/dev/null 2>&1 && echo "  sudo dnf install python3-tkinter"
    command -v pacman >/dev/null 2>&1 && echo "  sudo pacman -S tk"
    exit 1
fi

# smartmontools
if ! command -v smartctl >/dev/null 2>&1; then
    say "smartmontools not found - trying to install it"
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update && sudo apt-get install -y smartmontools || \
            err "install failed; later run: sudo apt install smartmontools"
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y smartmontools || err "install failed; later run: sudo dnf install smartmontools"
    elif command -v pacman >/dev/null 2>&1; then
        sudo pacman -S --noconfirm smartmontools || err "install failed"
    elif command -v zypper >/dev/null 2>&1; then
        sudo zypper install -y smartmontools || err "install failed"
    else
        err "Unknown package manager; please install smartmontools manually from smartmontools.org"
    fi
fi

# ---- download ---------------------------------------------------------------
mkdir -p "$INSTALL_DIR" "$BIN_DIR"
tmp=$(mktemp -d)
say "Downloading $ZIP_URL"
if ! curl -fL "$ZIP_URL" -o "$tmp/dw.zip"; then
    err "Download failed. Check your connection, or grab the zip from:"
    echo "  https://github.com/${REPO}/releases"
    exit 1
fi

say "Extracting to $INSTALL_DIR"
unzip -oq "$tmp/dw.zip" -d "$INSTALL_DIR"
rm -rf "$tmp"

# ---- launcher ----------------------------------------------------------------
cat > "$BIN_DIR/diskwise" <<EOF
#!/bin/sh
exec python3 "$INSTALL_DIR/src/diskwise" "\$@"
EOF
chmod +x "$BIN_DIR/diskwise"
chmod +x "$INSTALL_DIR/launcher.sh" 2>/dev/null || true

say "Installed: $BIN_DIR/diskwise"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "  note: $BIN_DIR is not on your PATH."
       echo "        add 'export PATH=\"\$HOME/.local/bin:\$PATH\"' to ~/.bashrc" ;;
esac

echo ""
printf '\033[1;32mDone!\033[0m Run \033[1mdiskwise\033[0m to start.\n'
echo "Tip: run 'sudo -E diskwise' (or enable udev rules) for full SMART data."
