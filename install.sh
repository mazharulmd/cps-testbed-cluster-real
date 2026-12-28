#!/bin/bash
# Install the CPS testbed on Ubuntu 24.04:   ./install.sh        (options: ./install.sh --help)
# Safe to run again: what is already installed is skipped.
here=$(cd "$(dirname "$0")" && pwd)
case " $* " in *" -h "*|*" --help "*) exec bash "$here/install/install.sh" --help ;; esac
[ "$(id -u)" = 0 ] && exec bash "$here/install/install.sh" "$@"
command -v sudo >/dev/null || { echo "Run this as root (sudo is not installed)."; exit 1; }
exec sudo bash "$here/install/install.sh" "$@"
