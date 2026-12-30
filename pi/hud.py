#!/usr/bin/env python3
"""Clock, weather and teleprompter for Waveshare's 1.69 inch SPI LCD on Raspberry Pi.

The HUD starts mirrored left to right. Use --no-mirror for direct viewing.

    python3 hud.py --lat 34.05 --lon -118.24
    python3 hud.py --preview preview.png
    python3 hud.py --demo
    python3 hud.py --demo --timezone America/Los_Angeles
    python3 hud.py timezone Asia/Tokyo  # change the running clock
    python3 hud.py --demo donut
    python3 hud.py --demo reader
    python3 hud.py --read meeting.txt --wpm 120 --paused
    python3 hud.py reader play       # from a second terminal
    python3 hud.py --demo --flip 90  # start a quarter-turn clockwise
    python3 hud.py flip              # while the HUD runs
    python3 hud.py flip 90           # clockwise, use -90 for counterclockwise
    python3 hud.py flip horizontal   # mirror left to right

The clock defaults to local time. Weather by Open-Meteo (https://open-meteo.com/).
"""

import argparse
import json
import math
import os
import socket
import struct
import sys
import time
from bisect import bisect_left
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from http.client import HTTPException
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import NamedTuple
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

W, H = 240, 280
CX, CY = W // 2, H // 2
# Largest centered circle that fits the LCD in every orientation.
RADIUS = min(W, H) // 2
DESIGN_RADIUS = 104  # Original layout coordinates before scaling.
DC, RESET, BACKLIGHT = 25, 27, 18  # BCM, SPI0 CE0
FONT = "DejaVuSans-Bold.ttf"
S = 3  # Supersample for smooth edges on the small display.

FLIPS = ("90", "-90", "180", "270", "horizontal", "vertical", "both")
READER_ACTIONS = ("play", "pause", "toggle", "back", "next", "slower", "faster", "restart")
TURNS = {
    90: Image.Transpose.ROTATE_270,  # Pillow names rotations counterclockwise.
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


class ControlRequest(NamedTuple):
    command: str
    reply_to: bytes | None


def clock_zone(name):
    """Resolve an IANA name, or let datetime.now use the system clock zone."""
    if name == "local":
        return None
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError(
            f"Unknown timezone {name!r}. Use --list-timezones to see available names."
        ) from exc


def control_address():
    # Linux abstract Unix socket, automatically released when the HUD exits.
    return f"\0waveshare-hud-{os.getuid()}"


def flip(axis="both"):
    """Change the running HUD and return confirmation after the SPI write."""
    axis = str(axis)
    if axis not in FLIPS:
        raise ValueError(f"Choose one of {FLIPS}")
    return send_control(axis)


def set_timezone(name):
    """Change the running clock without changing the Pi's system settings."""
    clock_zone(name)
    return send_control(f"timezone {name}")


def reader(action):
    """Control a running teleprompter from another Python script."""
    if action not in READER_ACTIONS:
        raise ValueError(f"Choose one of {READER_ACTIONS}")
    return send_control(f"reader {action}")


def send_control(command):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(3)
        client.bind("")  # Linux assigns an abstract return address.
        client.connect(control_address())
        client.send(command.encode())
        response = client.recv(512).decode()
        if response.startswith("Error:"):
            raise ValueError(response)
        return response


def listen_for_controls(control, updates):
    while True:
        data, address = control.recvfrom(256)
        command = data.decode("ascii", errors="replace")
        if command in FLIPS or command.startswith(("timezone ", "reader ")):
            updates.put(ControlRequest(command, address))


def reply(control, address, message):
    if not address:
        return
    try:
        control.sendto(message.encode(), socket.MSG_DONTWAIT, address)
    except OSError:
        pass  # A caller that exited early should not interrupt the clock.


def change_orientation(state, action):
    """Compose commands relative to what's currently visible on the LCD."""
    degrees, mirrored = state
    if action is None:
        return state
    if action in ("horizontal", "vertical"):
        # A screen-space reflection reverses the previous rotation.
        offset = 180 if action == "vertical" else 0
        return (offset - degrees) % 360, not mirrored
    turn = 180 if action == "both" else int(action)
    return (degrees + turn) % 360, mirrored


def orient(frame, state):
    degrees, mirrored = state
    if mirrored:
        frame = ImageOps.mirror(frame)
    if degrees:
        frame = frame.transpose(TURNS[degrees])
    return frame


def sample_weather(args):
    return (22 if args.celsius else 72, "PARTLY CLOUDY", "partly")


def conditions(code, day):
    if code in (0, 1):
        return ("SUNNY" if day else "CLEAR", "sun" if day else "moon")
    if code == 2:
        return "PARTLY CLOUDY", "partly" if day else "night"
    if code == 3:
        return "OVERCAST", "cloud"
    if code in (45, 48):
        return "FOG", "fog"
    if code in (51, 53, 55, 56, 57):
        return "DRIZZLE", "rain"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return ("SHOWERS" if code >= 80 else "RAIN", "rain")
    if code in (71, 73, 75, 77, 85, 86):
        return "SNOW", "snow"
    if code in (95, 96, 99):
        return "T-STORMS", "storm"
    return "WEATHER", ""


def get_weather(args):
    unit = "celsius" if args.celsius else "fahrenheit"
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={args.lat}&longitude={args.lon}"
        f"&current=temperature_2m,weather_code,is_day&temperature_unit={unit}"
    )
    with urlopen(url, timeout=8) as response:
        current = json.load(response)["current"]
    return (round(current["temperature_2m"]), *conditions(current["weather_code"], current["is_day"]))


def poll_weather(args, updates):
    """Keep network delays off the clock's display loop."""
    while True:
        try:
            updates.put(get_weather(args))
        except (OSError, HTTPException, ValueError, KeyError, TypeError, OverflowError) as error:
            print(f"Weather unavailable ({error}). Retrying in 60 seconds.", file=sys.stderr)
            updates.put((None, "OFFLINE", ""))
            time.sleep(60)
        else:
            time.sleep(900)


@lru_cache(maxsize=32)
def font(size):
    return ImageFont.truetype(FONT, size * S)


def label(draw, x, y, text, size, width, green=255):
    """Center on the visible ink and fit long conditions and signed temperatures."""
    while True:
        face = font(size)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=face)
        if right - left <= width * S or size <= 8:
            break
        size -= 1
    draw.text((x * S - (left + right) / 2, y * S - (top + bottom) / 2), text, green, font=face)


def clock_digits(draw, now):
    # Each digit occupies a fixed 30 x 54 cell. Bevel the ends of each segment.
    digits = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")
    for char, x in zip(now.strftime("%H%M"), (44, 80, 130, 166)):
        for segment in digits[int(char)]:
            if segment in "agd":
                y = 89 + 24 * "agd".index(segment)
                points = [(2, 0), (6, -3), (24, -3), (28, 0), (24, 3), (6, 3)]
            else:
                y = 89 if segment in "fb" else 113
                dx = 24 if segment in "bc" else 0
                if char == "1":
                    dx = 12
                points = [(dx + 3, 2), (dx + 6, 5), (dx + 6, 19), (dx + 3, 22), (dx, 19), (dx, 5)]
            draw.polygon([((x + a) * S, (y + b) * S) for a, b in points], fill=255)
    for y in (103, 123):
        draw.ellipse((117 * S, (y - 3) * S, 123 * S, (y + 3) * S), fill=230)


def weather_icon(draw, kind):
    """Draw in local coordinates around the icon center."""

    def line(x, y, u, v, width=2):
        draw.line(((76 + x) * S, (181 + y) * S, (76 + u) * S, (181 + v) * S), 255, width * S)

    def disk(x, y, r, fill):
        draw.ellipse(((76 + x - r) * S, (181 + y - r) * S, (76 + x + r) * S, (181 + y + r) * S), fill)

    if kind in ("sun", "partly", "moon", "night"):
        x, y = (-8, -6) if kind in ("partly", "night") else (0, 0)
        if kind in ("moon", "night"):
            r = 9 if x else 15
            disk(x, y, r, 255)
            disk(x + 5, y - 5, r - 1, 0)
        else:
            r = 6 if x else 10
            disk(x, y, r, 255)
            disk(x, y, r - 2, 0)
            for i in range(8):
                a = math.pi * i / 4
                c, s = math.cos(a), math.sin(a)
                line(x + (r + 3) * c, y + (r + 3) * s, x + (r + 8) * c, y + (r + 8) * s)
        if kind in ("sun", "moon"):
            return
    if kind == "fog":
        for y in (-9, -3, 3, 9):
            line(-15 if y != -3 else -10, y, 15 if y != 3 else 9, y)
        return

    base = 12 if kind in ("partly", "night") else 9 if kind == "cloud" else 4
    for inset, fill in ((-2, 0), (0, 255), (2, 0)):
        for x, r in ((-9, 7), (1, 11), (11, 7)):
            disk(x, base - r, r - inset, fill)
        draw.rectangle((67 * S, (181 + base - 8) * S, 87 * S, (181 + base - inset) * S), fill)
    if kind == "rain":
        for x in (-8, 1, 10):
            line(x, 8, x - 4, 16)
    elif kind == "snow":
        for x, y in ((-9, 10), (0, 15), (9, 10)):
            disk(x, y, 2, 255)
    elif kind == "storm":
        draw.polygon(
            [
                (x * S, y * S)
                for x, y in [(76, 188), (82, 188), (78, 193), (82, 193), (72, 202), (75, 195), (71, 195)]
            ],
            255,
        )


def render(now, weather, celsius=False, orientation=(0, True)):
    canvas = Image.new("L", (W * S, H * S))
    draw = ImageDraw.Draw(canvas)
    # Short instrument ticks on the sides. The circular boundary is invisible.
    for side in (-1, 1):
        for i in range(-8, 9):
            a = math.radians(i * 5)
            inner = 92 if i in (-4, 0, 4, 8) else 98
            points = [
                ((CX + side * r * math.cos(a)) * S, (CY + r * math.sin(a)) * S) for r in (inner, 102)
            ]
            draw.line(points, 210 if inner == 92 else 135, S + 1)
    draw.polygon([(114 * S, 44 * S), (126 * S, 44 * S), (120 * S, 50 * S)], 220)
    label(draw, CX, 67, now.strftime("%a  %d %b").upper(), 15, 120, 220)
    clock_digits(draw, now)
    zone = now.tzname()
    gap = max(24, 5 * len(zone) + 6) if zone else 9
    for left, right in ((48, CX - gap), (CX + gap, 192)):
        draw.line((left * S, 154 * S, right * S, 154 * S), 155, S)
    if zone:
        label(draw, CX, 154, zone, 14, 2 * gap - 6, 235)
    else:
        draw.polygon(
            [(116 * S, 154 * S), (120 * S, 150 * S), (124 * S, 154 * S), (120 * S, 158 * S)], 230
        )

    temp, description, icon = weather
    if icon:
        weather_icon(draw, icon)
    value = "--" if temp is None else str(temp)
    label(draw, 143 if icon else CX, 181, value + ("°C" if celsius else "°F"), 34, 87)
    label(draw, CX, 214, description, 14, 118, 221)

    # Scale the entire design in one pass so outer marks and text stay in view.
    r = DESIGN_RADIUS
    box = ((CX - r) * S, (CY - r) * S, (CX + r) * S, (CY + r) * S)
    size = 2 * RADIUS
    green = canvas.resize((size, size), Image.Resampling.LANCZOS, box=box)
    return center_frame(green, orientation)


def center_frame(green, orientation):
    # Turn the square artwork pixel-for-pixel before placing it on the rectangular LCD.
    green = orient(green, orientation)
    size = green.width
    mask = Image.new("1", green.size)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), 1)
    frame = Image.new("L", (W, H))
    frame.paste(green, (CX - RADIUS, CY - RADIUS), mask)
    return frame


ANIMATION_FPS = 20
MEETING_SAMPLE = """Thanks for joining. Can we launch the pilot on Monday?

We tested the sign-up page with ten people. Three needed help finding the next step.

I suggest we move the button up and run one more test on Friday.

Who can take that on?"""


def wrap_notes(text, face, width=184):
    """Wrap by rendered pixel width and preserve explicit line and paragraph breaks."""
    lines = []
    for paragraph in text.strip().splitlines():
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}" if line else word
            if face.getlength(candidate) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            if face.getlength(word) <= width:
                line = word
                continue
            line = ""
            # Split a long name or URL without dropping any characters.
            for char in word:
                if face.getlength(line + char) > width:
                    lines.append(line)
                    line = ""
                line += char
        if line or (lines and lines[-1]):
            lines.append(line)
    return lines


class Teleprompter:
    """Position is measured in wrapped lines, independent of the display frame rate."""

    def __init__(self, text, wpm=120, size=19, paused=False):
        if not text.strip():
            raise ValueError("The notes file is empty.")
        self.face = ImageFont.truetype(FONT, size)
        self.caption = ImageFont.truetype(FONT, 13)
        self.lines, self.centers = [], []
        self.length = 0.0
        for line in wrap_notes(text, self.face):
            if line:
                self.lines.append(line)
                self.centers.append(self.length + 0.5)
                self.length += 1
            else:
                self.length += 0.4  # Give a new paragraph a little extra breathing room.
        self.spacing = size + 8
        self.lines_per_word = self.length / len(text.split())
        self.position = 0.0
        self.wpm = wpm
        self.paused = paused
        # Keep text bright near the cue and fade it out before the curved edges.
        fade = Image.new("L", (1, 2 * RADIUS))
        fade.putdata([min(255, max(0, (72 - abs(y - RADIUS)) * 5)) for y in range(2 * RADIUS)])
        self.fade = fade.resize((2 * RADIUS, 2 * RADIUS))

    @property
    def finished(self):
        return self.position >= self.length

    def advance(self, seconds):
        if not self.paused:
            delta = seconds * self.wpm * self.lines_per_word / 60
            self.position = min(self.length, self.position + delta)
            if self.finished:
                self.paused = True

    def control(self, action):
        if action in ("toggle", "play", "pause"):
            if not self.finished:
                self.paused = action == "pause" or (action == "toggle" and not self.paused)
        elif action in ("slower", "faster"):
            self.wpm = max(30, min(300, self.wpm + (10 if action == "faster" else -10)))
        elif action == "restart":
            self.position = 0.0
        elif action in ("back", "next"):
            current = min(bisect_left(self.centers, self.position), len(self.lines) - 1)
            if current and self.position < (self.centers[current - 1] + self.centers[current]) / 2:
                current -= 1
            step = 1 if action == "next" else -1
            self.position = self.centers[max(0, min(len(self.lines) - 1, current + step))]
        else:
            raise ValueError("Unknown reader action.")

    def status(self):
        state = "End" if self.finished else "Paused" if self.paused else "Playing"
        return f"{state}, {self.wpm} WPM"

    def render(self, orientation):
        square = Image.new("L", (2 * RADIUS, 2 * RADIUS))
        draw = ImageDraw.Draw(square)
        mid = RADIUS
        # Keep the first and last lines on the cue while their time elapses.
        offset = min(self.centers[-1], max(self.centers[0], self.position))
        start = bisect_left(self.centers, offset - 4)
        for i in range(start, bisect_left(self.centers, offset + 4)):
            dy = round((self.centers[i] - offset) * self.spacing)
            draw.text((28, mid + dy - 1), self.lines[i], 255, font=self.face, anchor="lm")
        square = ImageChops.multiply(square, self.fade)
        draw = ImageDraw.Draw(square)
        for side in (-1, 1):
            x = mid + side * 110
            draw.polygon([(x, mid - 5), (x - side * 8, mid), (x, mid + 5)], 255)
        title = "END" if self.finished else ("Ⅱ  " if self.paused else "") + f"{self.wpm} WPM"
        draw.text((mid, 29), title, 190, font=self.caption, anchor="mm")
        draw.rounded_rectangle((79, 208, 161, 211), 2, 48)
        end = 80 + round(80 * self.position / self.length)
        draw.line((80, 209, end, 209), 210, 2)
        return center_frame(square, orientation)


@contextmanager
def reader_keyboard(enabled, updates):
    """Enable single-key controls only when launched from an interactive terminal."""
    if not enabled or not sys.stdin.isatty():
        yield
        return
    import termios
    import tty

    keys = {
        " ": "toggle",
        "b": "back",
        "n": "next",
        "+": "faster",
        "=": "faster",
        "-": "slower",
        "r": "restart",
    }
    fd = sys.stdin.fileno()

    def listen():
        while key := os.read(fd, 1):
            action = keys.get(key.decode("ascii", "ignore").lower())
            if action:
                updates.put(ControlRequest(f"reader {action}", None))

    print("Space play/pause | B back | N next | +/- speed | R restart | Ctrl+C exit", flush=True)
    previous = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        Thread(target=listen, daemon=True).start()
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous)


DONUT_SECONDS = 6


@lru_cache(maxsize=1)
def torus_mesh():
    """Build a ring of circular cross-sections, with outward unit normals."""
    around, tube = 64, 28
    vertices, faces = [], []
    for i in range(around):
        u = math.tau * i / around
        for j in range(tube):
            v = math.tau * j / tube
            c, s = math.cos(u), math.sin(u)
            radius = 0.68 + 0.32 * math.cos(v)
            vertices.append(
                (
                    radius * c,
                    radius * s,
                    0.32 * math.sin(v),
                    math.cos(v) * c,
                    math.cos(v) * s,
                    math.sin(v),
                )
            )
            row, next_row = i * tube, ((i + 1) % around) * tube
            k = (j + 1) % tube
            faces.append((row + j, next_row + j, next_row + k, row + k, i % 2, j % 2))
    return vertices, faces


def render_donut(seconds, orientation=(0, True)):
    """Project a tumbling torus with a fixed light and a rotating surface grid."""
    phase = math.tau * (seconds % DONUT_SECONDS) / DONUT_SECONDS
    tilt, spin = phase + 0.6, phase - 0.5
    ct, st = math.cos(tilt), math.sin(tilt)
    cs, ss = math.cos(spin), math.sin(spin)
    vertices, faces = torus_mesh()
    mid = RADIUS * S
    canvas = Image.new("L", (2 * mid, 2 * mid))
    draw = ImageDraw.Draw(canvas)
    points, depth, light = [], [], []
    for x, y, z, nx, ny, nz in vertices:
        y, z = ct * y - st * z, st * y + ct * z
        x, y = cs * x - ss * y, ss * x + cs * y
        # Allow for perspective and the antialiased edge at the closest approach.
        scale = mid * 0.95 / (1 - z / 4.5)
        points.append((mid + x * scale, mid + y * scale))
        depth.append(z)
        ny, nz = ct * ny - st * nz, st * ny + ct * nz
        nx, ny = cs * nx - ss * ny, ss * nx + cs * ny
        diffuse = max(0, -0.48 * nx - 0.64 * ny + 0.6 * nz)
        gloss = max(0, -0.27 * nx - 0.36 * ny + 0.893 * nz) ** 28
        light.append(12 + 120 * diffuse + 110 * gloss + 28 * (1 - abs(nz)) ** 3)

    # Paint distant faces first so the front of the ring hides the back.
    def distance(face):
        a, b, c, d = face[:4]
        return depth[a] + depth[b] + depth[c] + depth[d]

    for a, b, c, d, i, j in sorted(faces, key=distance):
        shade = int((light[a] + light[b] + light[c] + light[d]) / 4)
        draw.polygon((points[a], points[b], points[c], points[d]), shade)
        line = min(255, 80 + shade + int(28 * depth[a]))
        if not i:
            draw.line((points[a], points[d]), line, 3)
        if not j:
            draw.line((points[a], points[b]), line, 3)
    green = canvas.resize((2 * RADIUS, 2 * RADIUS), Image.Resampling.LANCZOS)
    return center_frame(green, orientation)


def save_animation(path, orientation, prompter=None):
    """Preview a donut loop or up to twelve seconds of meeting notes."""

    def preview_frame(seconds):
        if prompter is None:
            return render_donut(seconds, orientation)
        prompter.paused = False
        prompter.position = 0
        prompter.advance(seconds)
        return prompter.render(orientation)

    if not path.lower().endswith(".gif"):
        frame = prompter.render(orientation) if prompter else render_donut(0, orientation)
        ImageOps.colorize(frame, "black", "#00ff00").save(path, "PNG")
        return
    frames = []
    palette = [v for g in range(256) for v in (0, g, 0)]
    seconds = 12 if prompter else DONUT_SECONDS
    for i in range(ANIMATION_FPS * seconds):
        frame = preview_frame(i / ANIMATION_FPS)
        frame.putpalette(palette)
        frames.append(frame)
        if prompter and prompter.finished:
            break
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        loop=0,
        duration=1000 // ANIMATION_FPS,
        optimize=False,
    )


# Portrait initialization for the ST7789V2, including Waveshare's panel timing
# and gamma values. See https://www.waveshare.com/wiki/1.69inch_LCD_Module
PANEL_SETUP = (
    (0x36, "00"),
    (0x3A, "05"),  # portrait, RGB565
    (0xB2, "0B 0B 00 33 35"),
    (0xB7, "11"),
    (0xBB, "35"),
    (0xC0, "2C"),
    (0xC2, "01"),
    (0xC3, "0D"),
    (0xC4, "20"),
    (0xC6, "13"),
    (0xD0, "A4 A1"),
    (0xD6, "A1"),
    (0xE0, "F0 06 0B 0A 09 26 29 33 41 18 16 15 29 2D"),
    (0xE1, "F0 04 08 08 07 03 28 32 40 3B 19 18 2A 2E"),
    (0xE4, "25 00 00"),
    (0x21, ""),
    (0x11, ""),  # inversion on, exit sleep
)


def rgb565(green):
    """Pack green into bits 10..5 of each big-endian RGB565 pixel."""
    pixels = bytearray(green.width * green.height * 2)
    pixels[0::2] = green.point(lambda g: g // 32).tobytes()
    pixels[1::2] = green.point(lambda g: (g // 4 % 8) * 32).tobytes()
    return pixels


def run_display(args, control):
    import spidev
    from gpiozero import DigitalOutputDevice as Pin

    updates = Queue()
    prompter = args.prompter
    with (
        closing(spidev.SpiDev()) as spi,
        Pin(DC) as dc,
        Pin(RESET) as reset,
        Pin(BACKLIGHT) as bl,
        reader_keyboard(prompter is not None, updates),
    ):
        spi.open(0, 0)
        spi.mode = 0
        spi.max_speed_hz = 32_000_000

        def command(number, data=b""):
            dc.off()
            spi.writebytes([number])
            if data:
                dc.on()
                spi.writebytes2(data)

        reset.on()
        time.sleep(0.01)
        reset.off()
        time.sleep(0.02)
        reset.on()
        time.sleep(0.12)
        for number, data in PANEL_SETUP:
            command(number, bytes.fromhex(data))
        time.sleep(0.12)
        command(0x29)  # Display on. Leave backlight off until the first frame.

        orientation = args.orientation
        donut = args.demo == "donut"
        reply_to = None
        Thread(target=listen_for_controls, args=(control, updates), daemon=True).start()
        weather = sample_weather(args) if args.demo else (None, "UPDATING", "")
        if not args.demo and not prompter:
            Thread(target=poll_weather, args=(args, updates), daemon=True).start()

        start = last = time.monotonic()
        first = True
        try:
            while True:
                tick = time.monotonic()
                x = y = 0
                if prompter:
                    prompter.advance(tick - last)
                    last = tick
                    frame = prompter.render(orientation)
                elif donut:
                    frame = render_donut(tick - start, orientation)
                else:
                    frame = render(datetime.now(args.timezone), weather, args.celsius, orientation)
                if (donut or prompter) and not first:
                    # Only refresh the animated square after clearing the full LCD.
                    x, y = CX - RADIUS, CY - RADIUS
                    frame = frame.crop((x, y, CX + RADIUS, CY + RADIUS))
                # The visible 280 rows occupy rows 20 through 299 of the 320-row RAM.
                command(0x2A, struct.pack(">HH", x, x + frame.width - 1))
                command(0x2B, struct.pack(">HH", y + 20, y + 20 + frame.height - 1))
                command(0x2C, rgb565(frame))
                if first:
                    bl.on()
                    first = False
                if reply_to:
                    degrees, mirrored = orientation
                    base = "Mirrored" if mirrored else "Unmirrored"
                    detail = "Donut" if donut else f"Time zone {args.timezone or 'local'}"
                    if prompter:
                        detail = prompter.status()
                    reply(
                        control,
                        reply_to,
                        f"Frame sent over SPI. {base} base, {degrees}° clockwise. {detail}.",
                    )
                    reply_to = None
                if prompter and prompter.paused:
                    delay = None
                elif donut or prompter:
                    delay = max(0, tick + 1 / ANIMATION_FPS - time.monotonic())
                else:
                    delay = 60 - time.time() % 60
                try:
                    update = updates.get(timeout=delay)
                except Empty:
                    continue
                if isinstance(update, ControlRequest):
                    if update.command.startswith("reader "):
                        if not prompter:
                            reply(
                                control,
                                update.reply_to,
                                "Error: Start the HUD with --read or --demo reader.",
                            )
                            continue
                        last = time.monotonic()
                        try:
                            prompter.control(update.command.split(" ", 1)[1])
                        except ValueError as exc:
                            reply(control, update.reply_to, f"Error: {exc}")
                            continue
                    elif update.command.startswith("timezone "):
                        if donut or prompter:
                            reply(control, update.reply_to, "Error: This mode has no clock.")
                            continue
                        try:
                            args.timezone = clock_zone(update.command.split(" ", 1)[1])
                        except ValueError as exc:
                            reply(control, update.reply_to, f"Error: {exc}")
                            continue
                    else:
                        orientation = change_orientation(orientation, update.command)
                    reply_to = update.reply_to
                else:
                    weather = update
        finally:
            bl.off()
            command(0x28)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    if sys.argv[1:2] in (["flip"], ["timezone"], ["reader"]):
        action = sys.argv[1]
        parser.prog += " " + action
        if action == "flip":
            parser.add_argument("value", choices=FLIPS, default="both", nargs="?")
        elif action == "reader":
            parser.add_argument("value", choices=READER_ACTIONS)
        else:
            parser.add_argument("value", help="IANA time zone or local")
        command = parser.parse_args(sys.argv[2:])
        try:
            send = {"flip": flip, "timezone": set_timezone, "reader": reader}[action]
            print(send(command.value))
        except ValueError as error:
            sys.exit(str(error))
        except TimeoutError:
            sys.exit("No frame confirmation. Restart the HUD with the updated hud.py and try again.")
        except OSError as error:
            sys.exit(f"Cannot reach the HUD. Start it under the same user on this Pi. ({error})")
        return
    parser.add_argument("--no-mirror", action="store_true", help="start with normal left-to-right text")
    parser.add_argument(
        "--flip",
        choices=FLIPS,
        nargs="?",
        const="both",
        help="rotate the starting view clockwise (180 if omitted), or toggle a mirror axis",
    )
    parser.add_argument("--lat", type=float, help="weather latitude in degrees")
    parser.add_argument("--lon", type=float, help="weather longitude in degrees (west is negative)")
    parser.add_argument("--celsius", action="store_true", help="use Celsius instead of Fahrenheit")
    parser.add_argument("--timezone", "--tz", default="local", help="IANA time zone, e.g. Europe/London")
    parser.add_argument(
        "--list-timezones", action="store_true", help="list installed time zones and exit"
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--read", type=Path, metavar="FILE", help="scroll a local UTF-8 text file")
    parser.add_argument("--wpm", type=int, default=120, help="reader speed in words per minute (30–300)")
    parser.add_argument("--font-size", type=int, default=19, help="reader text size in pixels (14–28)")
    parser.add_argument("--paused", action="store_true", help="wait for play before scrolling")
    modes.add_argument(
        "--demo",
        choices=("clock", "donut", "reader"),
        nargs="?",
        const="clock",
        help="offline weather clock (default demo), spinning donut or meeting notes",
    )
    parser.add_argument(
        "--preview",
        metavar="FILE",
        help="save a PNG without GPIO, or a GIF for the donut or reader",
    )
    args = parser.parse_args()
    if args.list_timezones:
        print("\n".join(sorted(available_timezones())))
        return
    try:
        args.timezone = clock_zone(args.timezone)
    except ValueError as error:
        parser.error(str(error))
    args.orientation = change_orientation((0, not args.no_mirror), args.flip)
    args.prompter = None
    if args.read or args.demo == "reader":
        if not 30 <= args.wpm <= 300 or not 14 <= args.font_size <= 28:
            parser.error("use --wpm 30 to 300 and --font-size 14 to 28")
        try:
            if args.read and args.preview and args.read.resolve() == Path(args.preview).resolve():
                parser.error("choose a preview file separate from your notes")
            text = args.read.read_text(encoding="utf-8-sig") if args.read else MEETING_SAMPLE
            args.prompter = Teleprompter(text, args.wpm, args.font_size, args.paused)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    if (args.lat is None) != (args.lon is None):
        parser.error("supply both --lat and --lon")
    if args.lat is not None and not (-90 <= args.lat <= 90 and -180 <= args.lon <= 180):
        parser.error("latitude must be in [-90, 90] and longitude in [-180, 180]")
    if args.lat is None and not (args.preview or args.demo or args.read):
        parser.error("set --lat and --lon for your weather, or use --demo or --read")
    if args.preview:
        if args.demo == "donut" or args.prompter:
            save_animation(args.preview, args.orientation, args.prompter)
            return
        if args.demo or args.lat is None:
            now = datetime(2026, 12, 28, 14, 38)
            if args.timezone:
                now = now.replace(tzinfo=timezone.utc).astimezone(args.timezone)
            weather = sample_weather(args)
        else:
            weather = get_weather(args)
            now = datetime.now(args.timezone)
        frame = render(now, weather, args.celsius, args.orientation)
        ImageOps.colorize(frame, "black", "#00ff00").save(args.preview, "PNG")
    else:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
            try:
                control.bind(control_address())
            except OSError as error:
                sys.exit(f"Cannot open control socket. Is the HUD already running? ({error})")
            run_display(args, control)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
