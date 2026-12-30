"""Unprivileged receiver supervisor for the Orbit boot service."""

import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

REPO = "maxas10/orbit"
API = f"https://api.github.com/repos/{REPO}/"
# These three existing kits predate the auto-updater. Start with the installed copy.
BASE = "14761ec37b839cff9adcb1c0c68f3cd3cdbed0c4"
BUILTIN = Path(__file__).resolve().parent
ROOT = Path.home() / ".orbit-hud" / "updates"
FILES = ("orbit_pi.py", "hud.py", "voxel_river.py")
LIMIT = 1024 * 1024
INTERVAL = 300


def atomic(path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def fetch(url, limit=LIMIT):
    req = urllib.request.Request(url, headers={"User-Agent": "Orbit-Pi-receiver"})
    with urllib.request.urlopen(req, timeout=25) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Update exceeds size limit")
    return data


def changed(previous):
    head = json.loads(fetch(API + "commits/main", 5 * LIMIT))
    sha = head["sha"]
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Invalid revision")
    if previous == sha or sha == BASE:
        return previous, None
    if previous not in [p["sha"] for p in head["parents"]]:
        comparison = json.loads(fetch(API + "compare/" + previous + "..." + sha, 8 * LIMIT))
        if comparison["status"] != "ahead":
            raise ValueError("Branch history changed. Check the repository before reinstalling.")
        head = comparison
    paths = [f["filename"] for f in head["files"] if f["status"] != "removed"]
    for folder in ("pi/", ""):
        if any(folder + name in paths for name in FILES):
            return sha, folder
    kits = [p for p in paths if p.lower().endswith(".zip")]

    def order(path):
        match = re.search(r"\((\d+)\)\.zip$", path, re.IGNORECASE)
        return int(match[1]) if match else 0

    return sha, max(kits, key=order, default=None)


def extract(data):
    # Never unpack arbitrary paths, symlinks, installer scripts or APKs from an upload.
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        candidates = {}
        for item in archive.infolist():
            path = Path(item.filename)
            if path.is_absolute() or ".." in path.parts or path.name not in FILES:
                continue
            group = candidates.setdefault(path.parent, {})
            if path.name in group or item.file_size > LIMIT:
                raise ValueError("Duplicate or oversized module")
            group[path.name] = item
        matches = [g for g in candidates.values() if len(g) == len(FILES)]
        if len(matches) != 1:
            raise ValueError("Expected one complete Pi receiver in ZIP")
        return {name: archive.read(item) for name, item in matches[0].items()}


def stage(sha, source, directory):
    base = f"https://raw.githubusercontent.com/{REPO}/{sha}/"
    if source.lower().endswith(".zip"):
        modules = extract(fetch(base + urllib.parse.quote(source), 64 * LIMIT))
    else:
        modules = {name: fetch(base + source + name) for name in FILES}
    for name, contents in modules.items():
        compile(contents, name, "exec")
        (directory / name).write_bytes(contents)
    subprocess.run(
        [sys.executable, "-c", "import orbit_pi as p; p.Display().power_on()"],
        cwd=directory,
        check=True,
        timeout=20,
    )


def stop(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def launch(directory):
    ready = ROOT / "ready"
    ready.unlink(missing_ok=True)
    return subprocess.Popen(
        [sys.executable, "-u", str(directory / "orbit_pi.py"), *sys.argv[1:]],
        cwd=directory,
        env=dict(os.environ, ORBIT_UPDATE_STATE=str(ROOT)),
    )


def run():
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = ROOT / "state.json"
    status = ROOT / "status"
    status.unlink(missing_ok=True)
    previous, active = json.loads(state.read_text()) if state.exists() else (BASE, "")
    directory = ROOT / active if active else BUILTIN
    process = launch(directory)
    try:
        delay = 12
        while True:
            try:
                process.wait(timeout=delay)
                if active:
                    atomic(state, json.dumps([previous, ""]))
                raise SystemExit(1)
            except subprocess.TimeoutExpired:
                pass
            delay = INTERVAL
            try:
                sha, source = changed(previous)
                if sha == previous:
                    continue
                if source is None:
                    atomic(state, json.dumps([sha, active]))
                    previous = sha
                    continue
                atomic(status, "available")
                time.sleep(3)
                atomic(status, "updating")
                time.sleep(1)
                with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
                    stage(sha, source, Path(tmp))
                    target = ROOT / sha
                    if not target.exists():
                        Path(tmp).rename(target)
                stop(process)
                try:
                    process = launch(target)
                    for _ in range(100):
                        if process.poll() is not None:
                            raise RuntimeError("Receiver exited during startup")
                        if (ROOT / "ready").exists():
                            break
                        time.sleep(0.2)
                    else:
                        raise RuntimeError("Receiver failed startup check")
                    atomic(state, json.dumps([sha, sha]))
                    previous = active = sha
                    directory = target
                except Exception:
                    stop(process)
                    process = launch(directory)
                    raise
            except Exception as error:  # noqa: BLE001 - keep the installed HUD alive on any bad release.
                print(f"Orbit update check failed: {error}", file=sys.stderr)
                if status.exists():
                    atomic(status, "failed")
                    time.sleep(4)
            finally:
                status.unlink(missing_ok=True)
    finally:
        stop(process)
        status.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        pass
