#!/usr/bin/env bash
# Build the MarvinOS Voice Debian package into dist/.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${ROOT}/packaging/marvinos-voice/build-deb.sh" "$@"
