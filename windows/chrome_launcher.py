"""Chrome native messaging host for the installed Windows app."""
import json
import msvcrt
import os
from pathlib import Path
import struct
import subprocess
import sys


def open_peak():
    header = sys.stdin.buffer.read(4)
    if len(header) != 4:
        raise ValueError("Missing request header")
    length = struct.unpack("<I", header)[0]
    if length > 4096:
        raise ValueError("Request too large")
    payload = sys.stdin.buffer.read(length)
    if len(payload) != length:
        raise ValueError("Incomplete request")
    if json.loads(payload.decode("utf-8")) != {"action": "open"}:
        raise ValueError("Unsupported request")

    launcher = Path(sys.executable if getattr(sys, "frozen", False) else __file__)
    app_dir = launcher.resolve().parent
    subprocess.Popen(
        [str(app_dir / "Peak Download Manager.exe")],
        cwd=app_dir,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def main():
    msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    try:
        open_peak()
        response = {"ok": True}
    except (ValueError, OSError) as error:
        response = {"ok": False, "error": str(error)}

    payload = json.dumps(response).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("<I", len(payload)) + payload)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
