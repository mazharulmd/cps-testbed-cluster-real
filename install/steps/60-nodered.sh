#!/bin/bash
# Node-RED and FlowFuse Dashboard 2. Usage: 60-nodered.sh <node-red/package.json>
# (package-lock.json next to it fixes the versions of the palettes)
source "$(dirname "$0")/common.sh"
pkg=${1:?package.json}
# always under /usr/local (the path of the systemd unit), whichever npm is installed
if [ "$(/usr/local/bin/node-red --version 2>/dev/null | grep -o 'v[0-9.]*' | head -1)" != "v$NODE_RED_VERSION" ]; then
  log "installing Node-RED $NODE_RED_VERSION"
  npm install -g --prefix /usr/local --unsafe-perm --no-audit --no-fund "node-red@$NODE_RED_VERSION"
fi
mkdir -p "$PREFIX/node-red"
# leave them alone if the right versions are there: palettes added in the editor stay
if node -e '
  const [lock, dir] = process.argv.slice(1); const l = require(lock).packages
  for (const k of Object.keys(l[""].dependencies)) if (require(`${dir}/node_modules/${k}/package.json`).version !== l["node_modules/" + k].version) process.exit(1)
' "$(cd "$(dirname "$pkg")" && pwd)/package-lock.json" "$PREFIX/node-red" 2>/dev/null; then
  log "dashboard palettes already installed"; exit 0
fi
log "installing the dashboard palettes"
cp "$pkg" "$(dirname "$pkg")/package-lock.json" "$PREFIX/node-red/"
cd "$PREFIX/node-red" && npm ci --omit=dev --no-audit --no-fund
