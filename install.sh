#!/bin/sh
# Install the local MarvinOS Voice package.
set -eu

ROOT="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
DEB="$("$ROOT/build.sh")"

if [ "$(id -u)" -eq 0 ]; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y "$DEB"
else
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "$DEB"
fi

echo "Installed. Open MarvinOS Voice from the app grid, or run: marvinos-voice"
