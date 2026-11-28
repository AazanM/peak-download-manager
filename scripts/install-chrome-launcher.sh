#!/bin/bash
set -euo pipefail
ID="${1:-mdlpghkgoamjlfcgdiijooabbkmmcglf}"
if [[ ! "$ID" =~ ^[a-p]{32}$ ]]; then
  echo "Usage: bash scripts/install-chrome-launcher.sh [EXTENSION_ID]" >&2
  exit 1
fi
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOSTDIR="$HOME/Library/Application Support/Peak Download Manager"
HOST="$HOSTDIR/chrome-launcher.py"
DIR="$HOME/Library/Application Support/Google/Chrome/NativeMessagingHosts"
mkdir -p "$DIR" "$HOSTDIR"
cp "$ROOT/scripts/chrome-launcher.py" "$HOST"
chmod +x "$HOST"
/usr/bin/python3 - "$DIR/com.peakdm.launcher.json" "$HOST" "$ID" <<'PY'
import json, sys
with open(sys.argv[1], 'w') as f:
    json.dump({'name': 'com.peakdm.launcher', 'description': 'Launch Peak Download Manager',
               'path': sys.argv[2], 'type': 'stdio',
               'allowed_origins': ['chrome-extension://' + sys.argv[3] + '/']}, f)
PY
echo "Installed Peak's Chrome launcher. Reload the extension in chrome://extensions."
