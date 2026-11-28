#!/usr/bin/python3
"""Chrome native messaging host: launch the installed Peak app."""
import json
import struct
import subprocess
import sys


def reply(message):
    data = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
    sys.stdout.buffer.flush()


try:
    header = sys.stdin.buffer.read(4)
    if len(header) != 4:
        raise ValueError("Missing request")
    length = struct.unpack("=I", header)[0]
    if length > 4096:
        raise ValueError("Request too large")
    request = json.loads(sys.stdin.buffer.read(length))
    if request != {"action": "open"}:
        raise ValueError("Unsupported request")
    subprocess.run(["/usr/bin/open", "-a", "/Applications/Peak Download Manager.app"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    reply({"ok": True})
except Exception as error:
    reply({"ok": False, "error": str(error)})
