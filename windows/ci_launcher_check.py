"""CI only: call peak-chrome-launcher.exe the way Chrome does, then check single-instance hand-off."""
import json, struct, subprocess, sys, time, urllib.request
from pathlib import Path

dist = Path(sys.argv[1])
URL = "http://127.0.0.1:7878/api/health"
failed = False

def healthy(timeout):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(URL, timeout=2) as r:
                if json.load(r).get("ok"):
                    return True
        except OSError:
            time.sleep(0.5)
    return False

def report(label, ok, detail=""):
    global failed
    failed |= not ok
    print(f"{'PASS' if ok else 'FAIL'} {label}" + (f": {detail}" if detail else ""), flush=True)

msg = json.dumps({"action": "open"}).encode()
p = subprocess.run([str(dist / "peak-chrome-launcher.exe"), "chrome-extension://mdlpghkgoamjlfcgdiijooabbkmmcglf/"],
                   input=struct.pack("<I", len(msg)) + msg, capture_output=True, timeout=30)
out = p.stdout
reply = json.loads(out[4:4 + struct.unpack("<I", out[:4])[0]]) if len(out) >= 4 else None
report("launcher reply", bool(reply and reply.get("ok")), str(reply or out or p.stderr))
report("launcher started Peak", healthy(30))

second = subprocess.Popen([str(dist / "Peak Download Manager.exe")])
try:
    second.wait(timeout=15)
    report("second copy hands off and exits", True, f"exit code {second.returncode}")
except subprocess.TimeoutExpired:
    second.kill()
    report("second copy hands off and exits", False, "still running after 15s")
report("first copy still serving", healthy(5))

subprocess.run(["taskkill", "/F", "/IM", "Peak Download Manager.exe", "/T"], capture_output=True)
sys.exit(1 if failed else 0)
