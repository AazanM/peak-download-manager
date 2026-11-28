"""Exercise the Peak backend API and download engines without opening its GUI."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.error
import urllib.request
import base64
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def main():
    # Isolate backend settings/history/cache from the developer or CI account.
    scratch = Path(tempfile.mkdtemp(prefix="peak-smoke-")).resolve()
    data_home = scratch / "profile"
    data_home.mkdir()
    if os.name == "nt":
        os.environ["APPDATA"] = str(data_home)
    else:
        os.environ["HOME"] = str(data_home)
    sys.path.insert(0, str(BACKEND))

    server = None
    httpd = None
    core_failed = False
    logs = []
    try:
        import server as backend

        def bencode(value):
            if isinstance(value, int):
                return b"i" + str(value).encode() + b"e"
            if isinstance(value, bytes):
                return str(len(value)).encode() + b":" + value
            if isinstance(value, str):
                return bencode(value.encode("utf-8"))
            if isinstance(value, list):
                return b"l" + b"".join(bencode(v) for v in value) + b"e"
            if isinstance(value, dict):
                return b"d" + b"".join(bencode(k) + bencode(v) for k, v in sorted(value.items())) + b"e"
            raise TypeError(value)

        names = ["CON.txt", "a:b?.mp4", "name. ", "aux", "ok.mp4"]
        cleaned = [backend.sanitize_filename(n) for n in names]
        name_ok = (cleaned[0] == "_CON.txt" and cleaned[1] == "ab.mp4" and cleaned[2] == "name"
                   and cleaned[3] == "_aux" and cleaned[4] == "ok.mp4")
        picker_ok = backend.picker_path("D:\\") == "D:\\" and backend.picker_path("D:") == "D:\\"
        print(f"{'PASS' if name_ok else 'FAIL'} filename sanitizer: {cleaned}", flush=True)
        print(f"{'PASS' if picker_ok else 'FAIL'} drive root handling", flush=True)
        if not name_ok or not picker_ok:
            core_failed = True

        # Route Python-launched yt-dlp to the requirements-installed package and
        # use build.ps1's bin folder when tools have been provisioned there.
        backend.YTDLP = shutil.which("yt-dlp") or sys.executable
        if backend.YTDLP == sys.executable:
            # yt-dlp is normally installed as a console script by requirements.
            backend.YTDLP = "yt-dlp"
        backend.FFMPEG_DIR = str((ROOT / "windows" / "bin").resolve())
        backend.shutdown = lambda *_: None
        server = backend
        httpd = backend.serve()
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://{backend.HOST}:{backend.PORT}"
        dest = scratch / "Téléchargements ✓"
        dest.mkdir(parents=True)

        def request(path, payload=None, timeout=12):
            data = None if payload is None else json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(base + path, data=data,
                                         headers={"Content-Type": "application/json", "Origin": base} if data else {},
                                         method="POST" if data else "GET")
            with urllib.request.urlopen(req, timeout=timeout) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}

        def report(label, ok, detail=""):
            print(f"{'PASS' if ok else 'FAIL'} {label}" + (f": {detail}" if detail else ""), flush=True)
            return ok

        try:
            health = request("/api/health")
            if not report("health", health.get("ok") is True, str(health)):
                core_failed = True
            settings0 = request("/api/settings")
            saved = request("/api/settings", {"download_dir": str(dest), "video_dir": str(dest), "filename": "title"})
            settings1 = request("/api/settings")
            good = saved.get("download_dir") == str(dest) and settings1.get("download_dir") == str(dest)
            if not report("settings GET/POST", good, f"download_dir={settings1.get('download_dir')!r}"):
                core_failed = True

            torrent_file = scratch / "tiny.torrent"
            torrent_file.write_bytes(bencode({"announce": "https://tracker.invalid/announce", "info": {
                "length": 3, "name": "tiny.txt", "piece length": 16384, "pieces": b"x" * 20}}))
            try:
                torrent_meta = request("/api/torrent/meta", {"url": str(torrent_file)}, timeout=15)
                torrent_ok = torrent_meta.get("name") == "tiny.txt" or bool(torrent_meta.get("files"))
                if not report("local .torrent meta", torrent_ok, str(torrent_meta)):
                    core_failed = True
            except Exception as exc:
                if not report("local .torrent meta", False, str(exc)):
                    core_failed = True

            def submit(label, urls, mode, min_size, ext_hint=None):
                nonlocal core_failed
                job = None
                last_error = ""
                before = {p for p in dest.rglob("*") if p.is_file()}
                for url in urls:
                    try:
                        job = request("/api/download", {"url": url, "mode": mode, "folder": str(dest)}, timeout=15)
                        break
                    except Exception as exc:
                        last_error = str(exc)
                        # A HTTP error body means the backend handled the URL;
                        # fallback only on transport/remote rejection errors.
                        if isinstance(exc, urllib.error.HTTPError) and exc.code not in (400, 403, 404, 408, 429, 500, 502, 503, 504):
                            break
                if not job or not job.get("id"):
                    report(label, False, f"could not create job: {last_error or job}")
                    core_failed = True
                    return
                deadline = time.time() + 180
                final = job
                while time.time() < deadline:
                    try:
                        items = request("/api/jobs")
                        final = next((j for j in items if j.get("id") == job["id"]), final)
                    except Exception as exc:
                        last_error = str(exc)
                    if final.get("status") in ("done", "error", "cancelled", "paused"):
                        break
                    time.sleep(2)
                path = Path(final.get("file") or "")
                if not path.is_file():
                    candidates = [p for p in dest.rglob("*") if p.is_file() and p not in before and not p.name.endswith((".part", ".ytdl"))]
                    if ext_hint:
                        matches = [p for p in candidates if p.suffix.lower() in ext_hint]
                        candidates = matches or candidates
                    path = max(candidates, key=lambda p: p.stat().st_size) if candidates else path
                size = path.stat().st_size if path.is_file() else 0
                ok = final.get("status") == "done" and path.is_file() and size >= min_size
                detail = f"status={final.get('status')}, size={size}, file={path}; error={final.get('error') or last_error or '(none)'}"
                if not report(label, ok, detail):
                    core_failed = True

            submit("direct file", [
                "https://proof.ovh.net/files/1Mb.dat",
                "https://speed.hetzner.de/1MB.bin",
            ], "file", 100_000, {".dat", ".bin"})
            # Archive.org hosts a stable, public sample with progressive MP4.
            submit("short video", [
                "https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/360/Big_Buck_Bunny_360_10s_1MB.mp4",
                "https://vimeo.com/76979871",
            ], "video", 10_000, {".mp4", ".mkv", ".webm"})

            # Optional metadata check. A timeout or unavailable network is a warning.
            magnet = "magnet:?xt=urn:btih:4a1e3a9a5c2e8c9b2c1e6f1d72a4c87298f4a1b3&dn=Debian+12.0.0+amd64+DVD-1.iso"
            try:
                # Bound the endpoint's potentially long DHT metadata lookup at
                # the client, as the current API does not expose a timeout.
                result = request("/api/torrent/meta?timeout=8", {"url": magnet}, timeout=12)
                report("optional torrent meta", True, ("ok: " if result.get("files") else "WARN: ") + str(result.get("error") or result.get("name") or result))
            except Exception as exc:
                report("optional torrent meta", True, f"WARN: {exc}")
        except Exception:
            core_failed = True
            logs.append(traceback.format_exc())
            report("backend smoke", False, logs[-1].strip())
    except Exception:
        core_failed = True
        logs.append(traceback.format_exc())
        print("FAIL backend startup:\n" + logs[-1], flush=True)
    finally:
        if httpd:
            httpd.shutdown()
            httpd.server_close()
        if server:
            try:
                for proc in list(server.procs.values()):
                    server.kill_tree(proc)
                if server.worker.proc:
                    server.worker.proc.kill()
                server.lt_engine.stop()
            except Exception:
                logs.append(traceback.format_exc())
        log_path = Path(os.environ.get("PEAK_SMOKE_LOG", "peak-smoke-server.log"))
        log_path.write_text("\n".join(logs), encoding="utf-8")
        print(f"Server traceback log: {log_path.resolve()}", flush=True)
    return 1 if core_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
