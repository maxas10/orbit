#!/usr/bin/env python3
"""Run python3 pi-headless-check.py on the Pi, then run with --report after reconnecting."""

import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
LOG = HOME / "orbit-headless.log"
BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def read(path):
    try:
        return Path(path).read_text().strip().rstrip("\x00")
    except OSError:
        return "unknown"


def run(*args):
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=2, check=False
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def interfaces():
    try:
        return json.loads(run("ip", "-j", "addr", "show"))
    except ValueError:
        return []


def ssh_device():
    session = os.environ.get("SSH_CONNECTION", "").split()
    if len(session) == 4:
        for item in interfaces():
            if any(addr.get("local") == session[2] for addr in item.get("addr_info", [])):
                return item["ifname"]
    return "unknown"


def snapshot(user):
    hdmi = []
    for path in sorted(Path("/sys/class/drm").glob("card*-HDMI-A-*/status")):
        hdmi.append(f"{path.parent.name}={read(path)}")
    wifi = []
    for item in interfaces():
        name = item["ifname"]
        path = Path("/sys/class/net") / name
        if not name.startswith("wl") and not (path / "wireless").exists():
            continue
        addr = [a["local"] for a in item["addr_info"] if a["family"] == "inet"]
        wifi.append(f"{name}={item.get('operstate', '?')},{','.join(addr) or 'no IPv4'}")
    power = run("vcgencmd", "get_throttled")
    if not power.startswith("throttled=0x"):
        power = "throttled=unavailable"
    parts = [*hdmi, *(wifi or ["wifi=not-detected"]), power]
    for name, unit in (
        ("ssh", "ssh.service"),
        ("orbit", f"orbit-hud@{user}.service"),
        ("desktop", "display-manager.service"),
    ):
        parts.append(f"{name}={run('systemctl', 'is-active', unit) or 'unknown'}")
    return " ".join(parts)


def record(user, device, duration=120):
    os.umask(0o077)
    started = time.monotonic()
    with LOG.open("w") as output:

        def save(message):
            print(
                datetime.datetime.now().isoformat(timespec="seconds"), message, file=output, flush=True
            )
            os.fsync(output.fileno())

        save(f"boot={BOOT} SSH-interface={device} model={read('/proc/device-tree/model')}")
        previous, last = "", -10
        while time.monotonic() - started < duration:
            now = time.monotonic() - started
            status = snapshot(user)
            if previous != status or now - last >= 10:
                save(f"+{now:.0f}s {status}")
                previous, last = status, now
            time.sleep(2)
        save("Recording finished")


def report():
    if not LOG.exists():
        raise SystemExit("No log yet. Run this file without --report first.")
    log = LOG.read_text()
    print(log, end="")
    if f"boot={BOOT}" not in log:
        print("Pi rebooted after recording started. A manual reset also changes this ID.")
    else:
        print("Same boot. No reboot since recording started.")
    print("Now:", snapshot(run("id", "-un")))


def main():
    if sys.argv[1:] == ["--report"]:
        report()
    elif len(sys.argv) == 4 and sys.argv[1] == "--record":
        record(*sys.argv[2:])
    else:
        if os.geteuid() == 0:
            raise SystemExit("Run as your regular Pi user without sudo.")
        user = run("id", "-un")
        device = ssh_device()
        print("SSH interface:", device)
        print("Before:", snapshot(user))
        print("Starting a temporary two-minute monitor under your account.", flush=True)
        subprocess.run(
            [
                "sudo",
                "systemd-run",
                "--collect",
                "--unit=orbit-headless-check",
                "--uid=" + user,
                "--setenv=HOME=" + str(HOME),
                "/usr/bin/python3",
                str(Path(__file__).resolve()),
                "--record",
                user,
                device,
            ],
            check=True,
        )
        print("After reconnecting, run: python3 pi-headless-check.py --report")


if __name__ == "__main__":
    main()
