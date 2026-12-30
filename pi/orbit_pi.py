#!/usr/bin/env python3
"""Local Wi-Fi receiver for Orbit HUD. Run beside hud.py and voxel_river.py."""

import argparse
import base64
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import time
from contextlib import closing, contextmanager
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Thread

from PIL import Image, ImageDraw, ImageFont, ImageOps

import hud
import voxel_river as river

POWER_ON_SECONDS = 3
MODES = {"donut", "river", "reader", "clock", "blank"}


def parse_diameter(value):
    """Canonical inches, or one of the two named settings."""
    if value in ("auto", "full"):
        return value
    if not isinstance(value, str):
        raise TypeError("Expected diameter in inches")
    inches = float(value)
    if not 0.50 <= inches <= 1.10 or round(inches, 2) != inches:
        raise ValueError("Use auto, full or 0.50 to 1.10 inches in hundredths")
    return "full" if inches == 1.10 else f"{inches:.2f}"


def parse_offset(value, limit):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise TypeError("Expected an integer pixel offset")
    number = int(value)
    if not -limit <= number <= limit:
        raise ValueError("Offset outside the panel")
    return number


def parse_layout(data):
    # At the smallest diameter (108 pixels), 66 and 86 are the maximum offsets.
    return parse_diameter(data["diameter"]), parse_offset(data["x"], 66), parse_offset(data["y"], 86)


def load_layout(path):
    if path:
        try:
            if path.exists():
                return parse_layout(json.loads(path.read_text()))
            # Migrate the previous receiver's diameter setting on first use.
            return parse_diameter(path.with_name("diameter").read_text().strip()), 0, 0
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return "auto", 0, 0


def placement(side, x, y):
    # Keep the preferred offsets when a temporary overlay or larger size limits travel.
    dx, dy = (240 - side) // 2, (280 - side) // 2
    return dx + max(-dx, min(dx, x)), dy + max(-dy, min(dy, y))


def display_radius(diameter, river_visible):
    if diameter == "auto":
        return river.RADIUS_PX if river_visible else 120
    if diameter == "full":
        return 120
    return float(diameter) * 25.4 / (2 * river.PITCH_MM)


def fingerprint(cert):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()


def print_pairing(host, port, pin, key):
    code = f"{host}:{port} {pin} {key}"
    print("Private pairing code for Orbit HUD (copy this entire line)", flush=True)
    print(code, flush=True)
    if shutil.which("qrencode"):
        subprocess.run(["qrencode", "-t", "ANSIUTF8"], input=code, text=True, check=False)


def local_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 80))
        return s.getsockname()[0]


def identity(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    cert, key, token = [folder / name for name in ("display.crt", "display.key", "pair.key")]
    if not (cert.exists() and key.exists()):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-days",
                "3650",
                "-subj",
                "/CN=Orbit HUD",
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            check=True,
            stderr=subprocess.DEVNULL,
        )
    if not token.exists():
        token.write_text(secrets.token_hex(16))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    pin = fingerprint(cert)
    return context, pin, token.read_text().strip()


# Challenge and reply are different lengths. Neither broadcasts a device ID or pairing code.
DISCOVERY_PREFIX = b"ORBIT1 "
CHALLENGE_SIZE = len(DISCOVERY_PREFIX) + 16


def discovery_response(packet, key):
    if len(packet) != CHALLENGE_SIZE + 32 or not packet.startswith(DISCOVERY_PREFIX):
        return None
    expected = hmac.digest(key, packet[:CHALLENGE_SIZE], "sha256")
    if not hmac.compare_digest(expected, packet[CHALLENGE_SIZE:]):
        return None
    return hmac.digest(key, packet, "sha256")


class DiscoveryHandler(socketserver.BaseRequestHandler):
    def handle(self):
        packet, sock = self.request
        reply = discovery_response(packet, self.server.key)
        if reply is not None:
            try:
                sock.sendto(reply, self.client_address)
            except OSError:
                pass  # The phone may have left the network.


@contextmanager
def discoverable(server):
    host, port = server.server_address
    # Broadcast reception needs a wildcard socket. Keep local preview tests local.
    bind_host = host if host.startswith("127.") else ""
    try:
        discovery = socketserver.UDPServer((bind_host, port), DiscoveryHandler)
    except OSError as error:
        print(
            f"Discovery unavailable on UDP {port}: {error}. Direct connections still work.", flush=True
        )
        yield
        return
    with discovery:
        discovery.key = server.key.encode("ascii")
        Thread(target=discovery.serve_forever, daemon=True).start()
        try:
            yield
        finally:
            discovery.shutdown()


class Receiver(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A disconnected client or failed handshake must not log private payloads.
        pass


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(6)
        with (
            self.server.tls.wrap_socket(self.request, server_side=True) as conn,
            conn.makefile("rb") as stream,
        ):
            while True:
                header = stream.read(4)
                if len(header) != 4:
                    return
                size = int.from_bytes(header, "big")
                if not 0 < size <= 180000:
                    return
                data = json.loads(stream.read(size))
                if not hmac.compare_digest(data.pop("key", ""), self.server.key):
                    conn.sendall(b"Denied\n")
                    return
                try:
                    action = data.get("action")
                    if action == "ping":
                        info = "Paired"
                    else:
                        validate(data)
                        self.server.commands.put_nowait(data)
                        info = "Sent"
                except (ValueError, OSError, TypeError, KeyError):
                    info = "Invalid request"
                except Full:
                    info = "Busy"
                conn.sendall((info + "\n").encode())
                if action != "frame":
                    return


def validate(data):
    action = data["action"]
    if action == "layout":
        parse_layout(data)
        return
    if action == "size":
        data["diameter"] = parse_diameter(data["diameter"])
        return
    if action in MODES or action in (
        "rotate",
        "mirror",
        "clear_nav",
        "end_video",
        "gps_wait",
        "weather_wait",
        "weather_stop",
    ):
        return
    if action in ("gps", "weather_location"):
        for name, low, high in (("lat", -90, 90), ("lon", -180, 180), ("accuracy", 0, 50_000_000)):
            if name == "accuracy" and name not in data:
                continue
            value = data[name]
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise TypeError("Invalid GPS reading")
            try:
                number = float(value)
            except OverflowError as exc:
                raise ValueError("Invalid GPS reading") from exc
            if not low <= number <= high:
                raise ValueError("Invalid GPS reading")
            data[name] = round(number, 2) if action == "weather_location" else number
        return
    if action == "bearing":
        if not -360 <= float(data["angle"]) <= 360 or not 0 <= int(data["meters"]) <= 50000000:
            raise ValueError
        return
    if action in ("text", "alert", "nav"):
        if not isinstance(data.get("text"), str) or not data["text"].strip() or len(data["text"]) > 6000:
            raise ValueError
        if not 30 <= int(data.get("wpm", 120)) <= 300:
            raise ValueError
        return
    if action == "control" and data.get("control") in hud.READER_ACTIONS:
        return
    if action == "frame":
        payload = base64.b64decode(data["image"], validate=True)
        with Image.open(io.BytesIO(payload), formats=["JPEG"]) as im:
            if max(im.size) > 720:
                raise ValueError
            data["image"] = im.convert("RGB")
        return
    raise ValueError


def gps_panel(data):
    canvas = Image.new("L", (240 * hud.S, 240 * hud.S))
    draw = ImageDraw.Draw(canvas)
    if data["action"] == "gps_wait":
        hud.label(draw, 120, 96, "GPS", 32, 172)
        hud.label(draw, 120, 137, "SEARCHING", 24, 198, 195)
        return canvas

    lat, lon = data["lat"], data["lon"]
    hud.label(draw, 120, 47, "LATITUDE", 17, 150, 185)
    hud.label(draw, 120, 79, f"{abs(lat):.5f}° {'S' if lat < 0 else 'N'}", 29, 207)
    hud.label(draw, 120, 119, "LONGITUDE", 17, 170, 185)
    hud.label(draw, 120, 151, f"{abs(lon):.5f}° {'W' if lon < 0 else 'E'}", 29, 212)
    accuracy = f"  ±{math.ceil(data['accuracy'])} m" if "accuracy" in data else ""
    hud.label(draw, 120, 196, "GPS" + accuracy, 18, 151, 210)
    return canvas


def maneuver(text):
    """Relative cues only. Don't invent a bearing for a street name."""
    s = text.lower()
    if re.search(r"\bu[ -]?turn\b|turn around", s):
        return 180
    for side, sign in (("left", -1), ("right", 1)):
        if re.search(r"\b" + side + r"\b", s):
            return sign * (45 if re.search("slight|keep|bear|fork", s) else 135 if "sharp" in s else 90)
    if re.search(r"\b(continue|straight|ahead)\b", s):
        return 0
    return None


def arrow(angle, label):
    """Project a faceted 3D pointer onto the circular HUD, clockwise from forward."""
    im = Image.new("RGB", (480, 480))
    d = ImageDraw.Draw(im)
    a = math.radians(angle)
    c, s = math.cos(a), math.sin(a)

    def project(x, y, z):
        u, v = x * c - y * s, x * s + y * c
        return (round(240 + 2 * u), round(212 + 1.63 * v - 1.16 * z))

    for r in (91, 94):
        d.ellipse((240 - 2 * r, 212 - 1.63 * r, 240 + 2 * r, 212 + 1.63 * r), outline="#143d36", width=2)
    for i in range(24):
        t = i * math.pi / 12 - a
        d.line(
            [project(math.sin(t) * r, math.cos(t) * r, 0) for r in (83 if i % 6 == 0 else 88, 92)],
            fill="#64d8bc" if i % 6 == 0 else "#32655d",
            width=3,
        )
    outline = [(0, -78), (55, 54), (0, 29), (-55, 54)]
    top = [project(x, y, 6) for x, y in outline]
    base = [project(x, y, -10) for x, y in outline]
    for i in sorted(range(4), key=lambda i: top[i][1] + top[i - 1][1]):
        d.polygon((base[i - 1], base[i], top[i], top[i - 1]), fill="#057568", outline="#09bf98", width=2)
    ridge = project(0, 6, 30)
    for i, color in enumerate(("#95ffe0", "#32efad", "#00b096", "#16d998")):
        d.polygon([top[i - 1], top[i], ridge], fill=color)
    d.line([top[0], ridge, top[2]], fill="#e1fff7", width=3)
    font = ImageFont.truetype(hud.FONT, 30)
    words = hud.wrap_notes(label, font, 316)
    if words:
        d.text((240, 394), words[0], font=font, fill="white", anchor="mm")
    if len(words) > 1:
        d.text(
            (240, 425), words[1][:12], font=ImageFont.truetype(hud.FONT, 23), fill="#81ddbb", anchor="mm"
        )
    return im.resize((240, 240), Image.Resampling.LANCZOS)


def notice(text, nav):
    canvas = Image.new("RGB", (240, 240))
    d = ImageDraw.Draw(canvas)
    color = "#56eaff" if nav else "#b6ff62"
    d.text(
        (120, 38),
        "MAPS" if nav else "MESSAGE",
        font=ImageFont.truetype(hud.FONT, 14),
        fill=color,
        anchor="mm",
    )
    font = ImageFont.truetype(hud.FONT, 18)
    lines = hud.wrap_notes(" ".join(text.split())[:240], font, 174)
    if len(lines) > 6:
        lines = lines[:6]
        lines[-1] = lines[-1][:-2] + "…"
    for i, line in enumerate(lines):
        d.text((120, 124 + (i - (len(lines) - 1) / 2) * 23), line, fill="white", font=font, anchor="mm")
    return canvas


class PhoneWeather:
    """Keep one request in flight and discard results from a stopped or moved session."""

    def __init__(self):
        self.results = Queue()
        self.busy = False
        self.stop()

    def stop(self):
        self.until = self.refresh = 0
        self.request = self.location = self.reading = None

    def update(self, data, now):
        self.until = now + 180
        if data["action"] == "weather_wait":
            self.request = self.location = None
            self.reading = (None, "GPS SEARCH", "")
            return
        lat, lon = round(data["lat"], 2), round(data["lon"], 2)
        if self.location:
            old_lat, old_lon = self.location
            dx = math.remainder(lon - old_lon, 360) * math.cos(math.radians(lat))
            if math.hypot(lat - old_lat, dx) * 111 < 3:
                return
        self.location = lat, lon
        self.request = None
        self.reading = (None, "UPDATING", "")
        self.refresh = now

    def fetch(self, args):
        try:
            result = hud.get_weather(args)
        except (OSError, HTTPException, ValueError, KeyError, TypeError, OverflowError):
            result = (None, "OFFLINE", "")
        self.results.put((args, result))

    def current(self, now, celsius):
        if self.until and now >= self.until:
            self.stop()
        try:
            request, result = self.results.get_nowait()
        except Empty:
            pass
        else:
            self.busy = False
            if request is self.request:
                self.reading = result
                self.refresh = now + (60 if result[0] is None else 900)
        if self.location and not self.busy and now >= self.refresh:
            lat, lon = self.location
            self.request = argparse.Namespace(lat=lat, lon=lon, celsius=celsius)
            self.busy = True
            Thread(target=self.fetch, args=(self.request,), daemon=True).start()
        return self.reading


class Display:
    def __init__(self, mirror=True, size_path=None):
        root = os.environ.get("ORBIT_UPDATE_STATE")
        self.status = Path(root) / "status" if root else None
        self.bearing_until = 0
        self.size_path = size_path
        self.diameter, self.x, self.y = load_layout(size_path)
        self.orientation = (0, mirror)
        self.mode = "clock"
        self.reader = None
        self.phone_weather = PhoneWeather()
        self.celsius = False
        self.weather = (72, "DEMO WEATHER", "partly")
        self.alert = self.nav = self.video = None
        self.video_until = self.nav_until = self.alert_until = 0
        self.start = self.last = time.monotonic()

    def apply(self, data, now):
        action = data["action"]
        if action in MODES or action == "text":
            self.mode = "reader" if action == "text" else action
            self.alert = self.nav = self.video = None
            self.start = self.last = now
            if self.mode == "reader":
                self.reader = hud.Teleprompter(
                    data.get("text", hud.MEETING_SAMPLE), int(data.get("wpm", 120))
                )
        elif action in ("layout", "size"):
            if action == "layout":
                self.diameter, self.x, self.y = parse_layout(data)
            else:
                self.diameter = parse_diameter(data["diameter"])
            if self.size_path:
                try:
                    temp = self.size_path.with_suffix(".tmp")
                    temp.write_text(json.dumps({"diameter": self.diameter, "x": self.x, "y": self.y}))
                    temp.replace(self.size_path)
                except OSError as e:
                    print(f"Could not save display layout: {e}", flush=True)
        elif action == "control" and self.mode == "reader":
            self.reader.control(data["control"])
        elif action in ("rotate", "mirror"):
            self.orientation = hud.change_orientation(
                self.orientation, "90" if action == "rotate" else "horizontal"
            )
        elif action in ("weather_location", "weather_wait"):
            if not self.phone_weather.until:
                self.apply({"action": "clock"}, now)
            self.phone_weather.update(data, now)
        elif action == "weather_stop":
            self.phone_weather.stop()
        elif action in ("gps", "gps_wait"):
            self.bearing_until = self.nav_until = now + 4
            self.nav = gps_panel(data)
        elif action == "bearing":
            self.bearing_until = self.nav_until = now + 5
            self.nav = arrow(float(data["angle"]), f"{int(data['meters'])} m")
        elif action == "nav" and now >= self.bearing_until:
            angle = maneuver(data["text"])
            self.nav = notice(data["text"], True) if angle is None else arrow(angle, data["text"])
            self.nav_until = now + 150
        elif action == "clear_nav":
            self.nav = None
            self.bearing_until = 0
        elif action == "alert":
            self.alert = notice(data["text"], False)
            self.alert_until = now + 8
        elif action == "frame":
            self.video = data["image"]
            self.video_until = now + 3
        elif action == "end_video":
            self.video = None

    def update_notice(self):
        if self.status:
            try:
                state = self.status.read_text()
            except OSError:
                return None
            lines = {
                "available": ("UPDATE", "AVAILABLE"),
                "updating": ("UPDATING,", "DO NOT", "UNPLUG"),
                "failed": ("UPDATE", "FAILED"),
            }.get(state)
            if lines:
                canvas = Image.new("L", (240 * hud.S, 240 * hud.S))
                for i, line in enumerate(lines):
                    hud.label(
                        ImageDraw.Draw(canvas), 120, 120 + 38 * (i - (len(lines) - 1) / 2), line, 30, 186
                    )
                return self.place(hud.orient(canvas, self.orientation))
        return None

    def power_on(self):
        # Use the same layout, green palette and optical mirror as the clock.
        canvas = Image.new("L", (240 * hud.S, 240 * hud.S))
        hud.label(ImageDraw.Draw(canvas), 120, 120, "POWER ON", 36, 206)
        return self.place(hud.orient(canvas, self.orientation))

    def render(self, now):
        elapsed = now - self.start
        delta = now - self.last
        self.last = now
        if now >= self.nav_until:
            self.nav = None
        if now >= self.alert_until:
            self.alert = None
        if now >= self.video_until:
            self.video = None
        update = self.update_notice()
        if update is not None:
            return update
        weather = self.phone_weather.current(now, self.celsius) or self.weather
        overlay = self.video or self.nav or self.alert
        show_river = self.mode == "river" and overlay is None
        side = 2 * int(display_radius(self.diameter, show_river))
        if overlay is not None:
            if overlay is self.video:
                # Fit the diagonal inside the circle, leaving room for pixel rounding.
                factor = (side - 4) / math.hypot(overlay.width, overlay.height)
                video = overlay.resize(
                    (max(1, round(overlay.width * factor)), max(1, round(overlay.height * factor))),
                    Image.Resampling.BILINEAR,
                )
                square = Image.new("RGB", (side, side))
                square.paste(video, ((side - video.width) // 2, (side - video.height) // 2))
            else:
                square = overlay
            square = hud.orient(square, self.orientation)
        elif show_river:
            square = hud.orient(river.scene(elapsed, side), self.orientation)
        else:
            if self.mode == "reader":
                self.reader.advance(delta)
                green = self.reader.render(self.orientation)
            elif self.mode == "donut":
                green = hud.render_donut(elapsed, self.orientation)
            elif self.mode == "clock":
                green = hud.render(datetime.now(), weather, self.celsius, self.orientation)
            else:
                return Image.new("RGB", (240, 280))
            square = green.crop((0, 20, 240, 260))
        return self.place(square, show_river)

    def place(self, square, show_river=False):
        radius = display_radius(self.diameter, show_river)
        side = 2 * int(radius)
        out = Image.new("RGB", (240, 280))
        if square.width != side:
            square = square.resize((side, side), Image.Resampling.LANCZOS)
        if square.mode == "L":
            square = ImageOps.colorize(square, "black", "#00ff00")
        mask = CIRCLE_MASK if side == 240 else river.aperture(radius)
        out.paste(square, placement(side, self.x, self.y), mask)
        return out


CIRCLE_MASK = Image.new("1", (240, 240))
ImageDraw.Draw(CIRCLE_MASK).ellipse((0, 0, 239, 239), 1)


@contextmanager
def lcd(preview):
    if preview:

        def write(frame):
            temp = preview.with_suffix(".tmp")
            frame.save(temp, "PNG")
            temp.replace(preview)

        yield write
        return
    import spidev
    from gpiozero import DigitalOutputDevice as Pin

    with (
        closing(spidev.SpiDev()) as spi,
        Pin(hud.DC) as dc,
        Pin(hud.RESET) as reset,
        Pin(hud.BACKLIGHT) as light,
    ):
        spi.open(0, 0)
        spi.max_speed_hz = 32000000
        spi.mode = 0

        def command(n, data=b""):
            dc.off()
            spi.writebytes([n])
            if data:
                dc.on()
                spi.writebytes2(data)

        for state, delay in [(1, 0.01), (0, 0.02), (1, 0.12)]:
            reset.value = state
            time.sleep(delay)
        for number, data in hud.PANEL_SETUP:
            command(number, bytes.fromhex(data))
        time.sleep(0.12)
        command(0x29)

        def write(frame):
            command(0x2A, struct.pack(">HH", 0, 239))
            command(0x2B, struct.pack(">HH", 20, 299))
            command(0x2C, river.rgb565(frame))
            light.value = bool(frame.getbbox())

        try:
            yield write
        finally:
            light.off()
            command(0x28)


def start_display(display, write, host):
    # No network, certificate or phone dependency for the first visible frame.
    update = display.update_notice()
    write(update or display.power_on())
    if update is None:
        time.sleep(POWER_ON_SECONDS)
    while True:
        write(display.render(time.monotonic()))
        if host:
            return host
        try:
            return local_address()
        except OSError:
            # No default route yet. Keep the local clock alive while Wi-Fi starts.
            time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", help="LAN IPv4 of this Pi")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--preview", type=Path, help="write PNG instead of opening SPI")
    parser.add_argument("--no-mirror", action="store_true")
    parser.add_argument("--reset-key", action="store_true")
    parser.add_argument("--service", action="store_true", help="omit private pairing details from logs")
    parser.add_argument("--pair-code", action="store_true", help="show existing pairing code and exit")
    parser.add_argument("--lat", type=float, help="optional live weather latitude")
    parser.add_argument("--lon", type=float, help="optional live weather longitude")
    parser.add_argument("--celsius", action="store_true")
    args = parser.parse_args()
    if (args.lat is None) != (args.lon is None) or (
        args.lat is not None and not (-90 <= args.lat <= 90 and -180 <= args.lon <= 180)
    ):
        parser.error("Supply valid latitude and longitude together")
    os.umask(0o077)
    folder = Path.home() / ".orbit-hud"
    if args.pair_code:
        if args.service or args.reset_key:
            parser.error("Run --pair-code separately from --service or --reset-key")
        try:
            print_pairing(
                args.host or local_address(),
                args.port,
                fingerprint(folder / "display.crt"),
                (folder / "pair.key").read_text().strip(),
            )
        except OSError:
            parser.error("Connect to Wi-Fi and start the receiver under this account first.")
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as lock:
        try:
            lock.bind(hud.control_address())
        except OSError:
            parser.error("Stop the existing display script first.")
        if args.reset_key:
            (folder / "pair.key").unlink(missing_ok=True)
        with lcd(args.preview) as write:
            display = Display(not args.no_mirror, folder / "layout.json")
            display.celsius = args.celsius
            if args.celsius:
                display.weather = (22, "DEMO WEATHER", "partly")
            if args.lat is not None:
                display.weather = (None, "UPDATING", "")
            host = start_display(display, write, args.host)
            tls, pin, key = identity(folder)
            commands = Queue(8)
            if args.lat is not None:
                Thread(target=hud.poll_weather, args=(args, commands), daemon=True).start()
            while True:
                with Receiver((host, args.port), Handler) as server:
                    server.tls, server.key, server.commands = tls, key, commands
                    if not args.service:
                        print_pairing(host, server.server_address[1], pin, key)
                    with discoverable(server):
                        host = run_receiver(server, display, write, follow_address=not args.host)


def run_receiver(server, display, write, follow_address):
    if display.status:
        display.status.with_name("ready").touch()
    next_check = time.monotonic() + 5
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        while True:
            tick = time.monotonic()
            if follow_address and tick >= next_check:
                next_check = tick + 5
                try:
                    address = local_address()
                except OSError:
                    pass  # Keep the clock running through temporary Wi-Fi loss.
                else:
                    if address != server.server_address[0]:
                        return address
            write(display.render(tick))
            active = display.mode in ("river", "donut") or (
                display.mode == "reader" and not display.reader.paused
            )
            delay = 0.06 if active and not (display.nav or display.alert or display.video) else 0.5
            try:
                data = server.commands.get(timeout=max(0, tick + delay - time.monotonic()))
            except Empty:
                continue
            if isinstance(data, tuple):
                display.weather = data
            else:
                display.apply(data, time.monotonic())
    finally:
        server.shutdown()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
