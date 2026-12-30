#!/usr/bin/env python3
"""Sunstone Run — a looping first-person voxel flight for a Waveshare 240x280 LCD.

python3 voxel_river.py
python3 voxel_river.py --no-mirror --preview river.gif
python3 voxel_river.py --flip 90
"""

import argparse
import math
import random
import socket
import struct
import sys
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

WIDTH, HEIGHT = 240, 280
# The Waveshare panel has a 0.11655 mm pixel pitch on both axes.
PITCH_MM = 0.11655
RADIUS_PX = 0.75 * 25.4 / (2 * PITCH_MM)
DIAMETER = 2 * int(RADIUS_PX)
LEFT, TOP = (WIDTH - DIAMETER) // 2, (HEIGHT - DIAMETER) // 2
S = 2
MID = WIDTH * S // 2
FOCAL = 130 * S
PERIOD = 80
SECONDS = 16
GEMS = (10, 30, 50, 70)
TAU = math.tau
FOG = (180, 220, 222)


def channel(z):
    return 3.1 * math.sin(TAU * z / 40) + 0.9 * math.sin(TAU * z / 20)


def altitude(z):
    return 2.25 + 0.38 * math.sin(TAU * z / 20) + 0.09 * math.sin(TAU * z / 5)


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def tint(color, factor):
    return tuple(min(255, int(c * factor)) for c in color)


@lru_cache(maxsize=1)
def backdrop():
    """Wraparound distant skyline and water, with a fixed midday light."""
    rng = random.Random(24)
    sky = Image.new("RGB", (760 * S, 2 * WIDTH * S))
    d = ImageDraw.Draw(sky)
    base = WIDTH * S
    for y in range(-WIDTH, WIDTH):
        if y < 0:
            c = mix((48, 143, 233), (255, 241, 198), max(0, 1 + y / 132) ** 1.65)
        else:
            c = (0, 0, 0)
        d.rectangle((0, base + y * S, sky.width, base + (y + 1) * S - 1), c)
    glow = Image.new("L", sky.size)
    brush = ImageDraw.Draw(glow)
    for r in range(36, 9, -1):
        brush.ellipse(
            ((427 - r) * S, base - (66 + r) * S, (427 + r) * S, base - (66 - r) * S),
            round(235 * ((36 - r) / 26) ** 1.7),
        )
    sky.paste((255, 245, 173), (0, 0, *sky.size), glow)
    d.rectangle((418 * S, base - 75 * S, 436 * S, base - 57 * S), (255, 255, 224))
    for x, y in [(239, 77), (320, 92), (370, 46), (456, 90), (485, 55), (282, 48)]:
        for i in range(6):
            left, h = x + rng.randrange(-32, 27), rng.randrange(4, 14)
            top = base - (y + h) * S
            right = (left + rng.randrange(13, 36)) * S
            d.rectangle((left * S, top, right, base - y * S), (211, 235, 249))
            d.rectangle((left * S, top, right, base - (y + 3) * S), (255, 254, 245))
    for layer, color in enumerate([(122, 164, 205), (87, 151, 173), (61, 146, 150)]):
        for x in range(152, 595, 3):
            peak = 1 - abs((x / 82 + 0.2 * layer) % 1 - 0.5) * 2
            h = int(
                (15 + peak * peak * 31 + 5 * math.sin(x * 0.14) + rng.randrange(5)) * (1 - 0.31 * layer)
            )
            c = tint(color, 1.06 if (x / 82 + 0.2 * layer) % 1 < 0.5 else 0.96)
            d.rectangle((x * S, base - h * S, (x + 3) * S, base), c)
            if not layer and h > 33:
                d.rectangle(
                    (x * S, base - h * S, (x + 3) * S, base - (33 + rng.randrange(-3, 3)) * S),
                    (217, 239, 253),
                )
    return sky


@lru_cache(maxsize=1)
def valley():
    """Build a repeating strip of voxel columns. Each box stays in its own grid cell."""
    rng = random.Random(328)
    rows = [{} for _ in range(PERIOD)]
    heights = {}

    def block(x, z, y, h, color, inset=0, light=1, detail=None):
        faces = (
            tint(color, light),
            tint(color, light * 0.74),
            tint(color, light * 0.88),
            tint(color, light * 0.57),
        )
        rows[z % PERIOD].setdefault(x, []).append((y, y + h, inset, faces, detail))

    for z in range(PERIOD):
        for x in range(-21, 22):
            bank = abs(x + 0.5 - channel(z + 0.5))
            depth = bank - 3.75 - 0.55 * math.sin(0.53 * z + x * 0.11)
            if depth < 0:
                continue
            h = 1 + int(depth * (0.40 + 0.24 * math.sin(z * 0.32 + x * 0.13)) + rng.random() * 0.43)
            heights[x, z] = h
            sand = depth < 0.85
            soil = (200, 133, 84) if h < 4 else (148, 119, 120)
            block(x, z, 0, h - 0.27, soil, light=rng.uniform(0.85, 1.08), detail="soil")
            turf = (
                (255, 215, 137) if sand else rng.choice([(148, 208, 70), (129, 198, 76), (154, 212, 83)])
            )
            block(x, z, h - 0.27, 0.27, turf, light=rng.uniform(0.94, 1.04))
            if not sand and rng.random() < 0.22:
                block(x, z, h, 0.31, (66, 146, 58), 0.43)
                block(
                    x,
                    z,
                    h + 0.3,
                    0.19,
                    rng.choice([(255, 119, 88), (255, 222, 55), (255, 247, 215)]),
                    0.37,
                )

    # Terraces for the buildings. Keep a navigable channel through the middle.
    houses = [(14, 1), (34, -1), (55, 1), (73, -1)]
    sites = []
    for z, side in houses:
        x = round(channel(z) + side * 7)
        sites.append((x, z))
        for dz in range(-3, 4):
            for dx in range(-3, 4):
                u, v = x + dx, z + dz
                rows[v][u] = []
                heights[u, v] = 2
                block(u, v, 0, 1.7, (191, 125, 79))
                block(u, v, 1.7, 0.3, (151, 206, 77), light=rng.uniform(0.91, 1.04))
        for dz in range(-2, 3):
            for dx in range(-2, 3):
                u, v = x + dx, z + dz
                wall = (124, 68, 47) if abs(dx) == 2 and abs(dz) == 2 else (255, 228, 167)
                block(u, v, 2, 1, wall)
                window = (not dx and abs(dz) == 2) or (not dz and abs(dx) == 2)
                block(u, v, 3, 1, (84, 50, 47) if window else wall, detail="window" if window else None)
                block(u, v, 4, 1, wall)
                if abs(dx) < 2:
                    block(u, v, 5, 2 - abs(dx), (249, 206, 138))
        for dz in range(-3, 4):
            for dx in range(-3, 4):
                roof = (232, 74, 56) if side == 1 else (47, 113, 167)
                block(x + dx, z + dz, 7.2 - abs(dx), 1.02, roof, light=rng.uniform(0.89, 1.05))
        block(x + 2, z + 1, 5.5, 2.5, (151, 84, 72))
        block(x + 2, z + 1, 8, 0.3, (94, 76, 89))

    trees = []
    for _ in range(620):
        x, z = rng.randrange(-20, 20), rng.randrange(PERIOD)
        if (x, z) not in heights or abs(x + 0.5 - channel(z)) < 5.6:
            continue
        if any(abs(x - a) < 5 and abs(z - b) < 5 for a, b in sites):
            continue
        if any((x - a) ** 2 + min(abs(z - b), PERIOD - abs(z - b)) ** 2 < 14 for a, b in trees):
            continue
        trees.append((x, z))
        y = heights[x, z]
        pink = rng.random() < 0.26
        block(x, z, y, 3, (113, 63, 51), 0.2)
        layers = [(2, 1), (3, 2), (4, 1)] if pink else [(2, 1), (3, 1), (4, 0), (5, 0)]
        for level, r in layers:
            shade = (254, 128, 158) if pink else (37, 148, 91)
            for dz in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if dx * dx + dz * dz > r * r + 1:
                        continue
                    block(
                        x + dx,
                        z + dz,
                        y + level,
                        1,
                        shade,
                        light=(0.76 + level * 0.084) * rng.uniform(0.85, 1.07),
                    )

    # Stone bridges carry a pair of signal posts.
    for z in (22, 62):
        x = round(channel(z))
        for dx in range(-7, 8):
            u = x + dx
            bottom = 0 if abs(dx) >= 4 else 3 if abs(dx) == 3 else 4 if abs(dx) == 2 else 5
            for y in range(bottom, 6):
                block(
                    u,
                    z,
                    y,
                    1,
                    (222, 177, 124) if z == 22 else (143, 159, 182),
                    light=rng.uniform(0.83, 1.08),
                )
            block(u, z, 6, 0.42, (144, 76, 52))
            if abs(dx) % 2 == 0:
                block(u, z, 6.42, 0.65, (253, 214, 154), 0.14)
            if abs(dx) == 4:
                block(u, z, 7, 2, (121, 68, 47), 0.31)
                block(u, z, 9, 0.85, (255, 176, 56), 0.04)
                block(u, z, 9.85, 0.3, (169, 53, 44))
    for row in rows:
        for stack in row.values():
            stack.sort(key=lambda b: b[0])
    return rows


@lru_cache(maxsize=1)
def water():
    rng = random.Random(3)
    gradient = Image.new("RGB", (WIDTH, WIDTH))
    draw = ImageDraw.Draw(gradient)
    for y in range(WIDTH):
        draw.line((0, y, WIDTH, y), mix((9, 111, 187), (2, 212, 196), min(1, y / 122) ** 0.8))
    glints = [(rng.randrange(WIDTH), rng.random(), rng.random() * TAU) for _ in range(170)]
    return gradient, glints


def river(im, horizon, t):
    """Mirror the banks in shallow horizontal strips, through the open water mask."""
    height = im.height - horizon
    mask = im.getchannel("B").point([255] + [0] * 255)
    base, glints = water()
    ripples = base.copy()
    draw = ImageDraw.Draw(ripples)
    for x, phase, seed in glints:
        f = (phase + t * 0.25) % 1
        x = (x + 3 * math.sin(t * math.pi + seed)) % WIDTH
        y = round(f * f * 145)
        draw.line((x, y, x + 1 + seed * f * 2, y), (143, 248, 237) if seed < 4 else (12, 135, 177))
    # Pixel-sized steps in the reflection read clearly even on the small panel.
    strip = im.crop((0, 0, im.width, horizon)).resize((WIDTH, 54), Image.Resampling.BOX)
    reflection = Image.new("RGB", (WIDTH, 54))
    for y in range(54):
        shift = round(3 * math.sin(y * 3.7 + t * math.pi) + math.sin(y * 1.7 - t * TAU))
        reflection.paste(strip.crop((0, 53 - y, WIDTH, 54 - y)), (shift, y))
    size = (im.width, height)
    surface = ripples.crop((0, 0, WIDTH, height // S)).resize(size, Image.Resampling.NEAREST)
    surface = Image.blend(surface, reflection.resize(size, Image.Resampling.NEAREST), 0.34)
    im.paste(surface, (0, horizon), mask.crop((0, horizon, im.width, im.height)))


def decorate(draw, kind, p, q, color, seed):
    """Inlay details on a wall between two projected vertical edges."""
    x, y, v = p
    x2, y2, v2 = q

    def point(a, b):
        return (x + (x2 - x) * a, (1 - b) * (y + (y2 - y) * a) + b * (v + (v2 - v) * a))

    def panel(a, b, w, h, fill):
        draw.polygon([point(a, b), point(a + w, b), point(a + w, b + h), point(a, b + h)], fill)

    if kind == "window":
        for a in (0.10, 0.55):
            panel(a, 0.08, 0.35, 0.36, (250, 236, 147))
            panel(a, 0.52, 0.35, 0.36, (255, 176, 58))
    elif kind == "soil":
        for i in range(4):
            a = ((seed * 7 + i * 3) % 10) / 13
            b = ((seed + i * 7) % 9) / 11
            panel(a, b, 0.21, 0.14, tint(color, 1.12 if i % 2 else 0.84))


@lru_cache(maxsize=8192)
def hazy(colors, distance):
    if distance < 9:
        return colors
    fog = min(1, ((distance - 8) / 34) ** 1.35)
    return tuple(mix(c, FOG, fog) for c in colors)


def scene(seconds, size=DIAMETER):
    """Render the view from a glider following the river at five blocks per second."""
    z = seconds % SECONDS * PERIOD / SECONDS
    eye = altitude(z)
    camera = channel(z)
    horizon = round(S * (109 + 5 * math.sin(TAU * z / 40)))
    pan = round(FOCAL * (channel(z + 8) - camera) / 8)
    cx = MID - pan
    left = 380 * S - MID + round(0.7 * pan)
    im = backdrop().crop((left, WIDTH * S - horizon, left + 2 * MID, WIDTH * S - horizon + 2 * MID))
    draw = ImageDraw.Draw(im)
    rect, poly = draw.rectangle, draw.polygon
    rows = valley()
    for row in range(int(z) + 41, int(z) - 1, -1):
        distance = row - z
        rear = FOCAL / (distance + 1)
        near = FOCAL / max(0.04, distance)
        if rear * 2.8 > WIDTH * S:
            continue
        blocks = rows[row % PERIOD]
        limit = distance + 1
        lo = max(-24, math.floor(camera - cx / FOCAL * limit))
        hi = min(23, math.ceil(camera + (2 * MID - cx) / FOCAL * limit))
        for x in sorted(range(lo, hi), key=lambda x: -abs(x + 0.5 - camera)):
            if x not in blocks:
                continue
            a = x - camera
            b = a + 1
            for low, high, pad, colors, kind in blocks[x]:
                if (low - eye) * rear > horizon:
                    break
                if (eye - high) * rear > 2 * MID - horizon:
                    continue
                light, front, right, left_side = hazy(colors, int(distance))
                n = near if not pad else FOCAL / max(0.04, distance + pad)
                f = rear if not pad else FOCAL / (distance + 1 - pad)
                l = round(cx + (a + pad) * n)
                r = round(cx + (b - pad) * n)
                u = round(horizon + (eye - high) * n)
                v = round(horizon + (eye - low) * n)
                bl = round(cx + (a + pad) * f)
                br = round(cx + (b - pad) * f)
                bu = round(horizon + (eye - high) * f)
                bv = round(horizon + (eye - low) * f)
                if b - pad < 0:
                    poly([(r, u), (br, bu), (br, bv), (r, v)], right)
                if a + pad > 0:
                    poly([(l, u), (bl, bu), (bl, bv), (l, v)], left_side)
                if high < eye:
                    poly([(l, u), (r, u), (br, bu), (bl, bu)], light)
                elif low > eye:
                    poly([(l, v), (r, v), (br, bv), (bl, bv)], left_side)
                if distance + pad > 0:
                    rect((l, u, r, v), front)
                if kind and 0.3 < distance < 13:
                    if b - pad < 0:
                        decorate(draw, kind, (r, u, v), (br, bu, bv), right, x + row % PERIOD)
                    if a + pad > 0:
                        decorate(draw, kind, (l, u, v), (bl, bu, bv), left_side, x + row % PERIOD)
                    decorate(draw, kind, (l, u, v), (r, u, v), front, x + row % PERIOD)
        if row % PERIOD == 52 and 1 < distance < 29:
            mill_x = round(channel(55) + 7) + 0.5
            sails(draw, cx + (mill_x - camera) * near, horizon + (eye - 5.7) * near, near, seconds)
        if row % PERIOD in GEMS and 1.3 < distance < 28:
            crystal(
                draw,
                cx + (channel(row) - camera) * near,
                horizon + (eye - altitude(row)) * near,
                near,
                seconds,
            )
    river(im, horizon, seconds)
    instruments(draw, z)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def sails(draw, x, y, scale, t):
    """Four canvas sails on the third cottage, one full turn every four seconds."""
    for k in range(4):
        angle = (k + t) * TAU / 4
        c, s = scale * math.cos(angle), scale * math.sin(angle)

        def corner(u, v, c=c, s=s):
            return (x + u * c - v * s, y + u * s + v * c)

        draw.polygon(
            [corner(0.7, 0), corner(3.7, 0), corner(3.7, 0.88), corner(0.7, 0.38)], (255, 244, 197)
        )
        draw.line([corner(0, 0), corner(3.85, 0)], (112, 55, 46), max(1, round(scale * 0.18)))
        draw.line([corner(3.2, 0), corner(3.2, 0.8)], (229, 85, 47), max(1, round(scale * 0.25)))
    r = scale * 0.35
    draw.rectangle((x - r, y - r, x + r, y + r), (100, 46, 42))


def crystal(draw, x, y, scale, t):
    y += 0.085 * scale * math.sin(t * math.pi * 2)
    r = scale * 0.41 * min(1, max(0.05, (FOCAL / scale - 1.3) / 0.75))
    h = r * 1.42
    for k in range(4):
        angle = t * math.pi + k * math.pi / 2
        if math.sin(angle + math.pi / 4) < 0:
            continue
        a, b = math.cos(angle) * r, math.cos(angle + math.pi / 2) * r
        draw.polygon([(x, y - h), (x + a, y), (x + b, y)], [(255, 251, 156), (255, 202, 41)][k % 2])
        draw.polygon([(x, y + h), (x + a, y), (x + b, y)], [(255, 162, 22), (255, 104, 13)][k % 2])
    for k in range(6):
        phase = (t + k * 0.37) % 1
        u = x + math.cos(k * 4 + t * math.pi) * r * 1.55
        v = y + r * (1.7 - 3.4 * phase)
        q = max(0.7, r * 0.14 * math.sin(phase * math.pi))
        draw.rectangle((u - q, v - q, u + q, v + q), (255, 252, 175))


def instruments(draw, z):
    """The four sockets in the glider light up as each sunstone is caught."""
    for target in GEMS:
        age = (z - target + 1.3) / 5
        if 0 <= age < 0.55:
            fraction = age / 0.55
            for i in range(24):
                angle = i * TAU / 24
                r = S * (16 + (76 + i % 3 * 14) * fraction)
                x = MID + r * math.cos(angle)
                y = MID + r * math.sin(angle)
                w = S * (1 - fraction) * (1 + i % 3)
                draw.rectangle(
                    (x - w, y - w, x + w, y + w), (255, 245, 151) if i % 2 else (255, 173, 32)
                )
    for x, y in [(1, 0), (0, 1)]:
        draw.line(
            (MID - x * 4 * S, MID - y * 4 * S, MID + x * 4 * S, MID + y * 4 * S), (255, 255, 249), S
        )
    bob = 1.8 * math.sin(z * TAU / 5)
    roll = 7 * math.sin(TAU * z / 40)

    def p(x, y):
        return (MID + x * S, (y + bob + roll * x / 100) * S)

    for side in [-1, 1]:

        def plate(points, color, side=side):
            draw.polygon([p(x * side, y) for x, y in points], color)

        plate([(0, 197), (24, 197), (87, 167), (90, 183), (48, 249), (0, 249)], (26, 49, 68))
        plate([(22, 202), (86, 170), (87, 180), (32, 218)], (215, 73, 35))
        plate([(23, 202), (86, 170), (86, 175), (26, 209)], (255, 153, 43))
        plate([(54, 188), (62, 184), (66, 194), (58, 199)], (255, 239, 171))
        plate([(34, 221), (84, 188), (79, 196), (41, 224)], (92, 245, 249))
        plate([(0, 196), (23, 196), (37, 208), (33, 226), (0, 226)], (66, 96, 108))
        plate([(0, 200), (23, 200), (33, 210), (29, 220), (0, 220)], (17, 43, 59))
        plate([(0, 228), (27, 228), (32, 245), (0, 245)], (176, 67, 40))
        plate([(0, 228), (5, 228), (6, 245), (0, 245)], (255, 179, 67))
    for i, target in enumerate(GEMS):
        x = -19.5 + i * 13
        for r, c in [(6, (6, 23, 47)), (4.5, (255, 211, 67) if z >= target - 1.3 else (72, 113, 133))]:
            draw.polygon([p(x - r, 210), p(x, 210 - r), p(x + r, 210), p(x, 210 + r)], c)


# ST7789V2 portrait setup for the Waveshare 1.69-inch 240 x 280 panel.
# BCM GPIO numbers and SPI bus match the clock and teleprompter.
DC, RESET, BACKLIGHT = 25, 27, 18
PANEL_SETUP = (
    (0x36, "00"),
    (0x3A, "05"),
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
    (0x11, ""),
)
FLIPS = ("90", "-90", "180", "270", "horizontal", "vertical", "both")


def turn(state, action):
    degrees, mirrored = state
    if action in ("horizontal", "vertical"):
        return ((180 if action == "vertical" else 0) - degrees) % 360, not mirrored
    return (degrees + (180 if action == "both" else int(action))) % 360, mirrored


@lru_cache(maxsize=8)
def aperture(radius=RADIUS_PX):
    """Keep even the outer corners of illuminated pixels inside the opening."""
    center = int(radius)
    mask = Image.new("1", (2 * center, 2 * center))
    draw = ImageDraw.Draw(mask)
    for y in range(2 * center):
        dy = max(center - y, y + 1 - center)
        half = int(math.sqrt(radius**2 - dy**2))
        if half:
            draw.line((center - half, y, center + half - 1, y), fill=1)
    return mask


def render(seconds, state=(0, True)):
    square = scene(seconds)
    degrees, mirrored = state
    if mirrored:
        square = ImageOps.mirror(square)
    if degrees:
        square = square.rotate(-degrees)
    result = Image.new("RGB", (WIDTH, HEIGHT))
    result.paste(square, (LEFT, TOP), aperture())
    return result


def rgb565(frame):
    """Send red in bits 15..11, green in 10..5 and blue in 4..0, high byte first."""
    from PIL import ImageChops

    red, green, blue = frame.split()
    high = ImageChops.add(red.point(lambda v: v & 248), green.point(lambda v: v >> 5))
    low = ImageChops.add(green.point(lambda v: (v & 28) << 3), blue.point(lambda v: v >> 3))
    packed = bytearray(frame.width * frame.height * 2)
    packed[::2], packed[1::2] = high.tobytes(), low.tobytes()
    return packed


def preview(path, state):
    if path.suffix.lower() == ".png":
        render(1.25, state).save(path)
        return
    # One palette across the flight keeps colors stable from frame to frame.
    sample = Image.new("RGB", (8 * 64, 4 * 64))
    for i in range(32):
        tile = scene(i * SECONDS / 32).resize((64, 64), Image.Resampling.NEAREST)
        sample.paste(tile, ((i % 8) * 64, (i // 8) * 64))
    palette = sample.quantize(colors=255)
    colors = palette.getpalette()
    palette.putpalette(colors[:765] + [0] * (768 - len(colors[:765])))
    frames = (
        render(i * 0.08, state).quantize(palette=palette, dither=Image.Dither.NONE)
        for i in range(SECONDS * 1000 // 80)
    )
    next(frames).save(path, save_all=True, append_images=frames, loop=0, duration=80, optimize=False)


def address():
    import os

    # Share the existing HUD's Linux control address, so only one script drives the LCD.
    return f"\0waveshare-hud-{os.getuid()}"


def flip(action="both"):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(3)
        client.bind("")
        client.connect(address())
        client.send(str(action).encode())
        return client.recv(512).decode()


def play(state, once):
    import spidev
    from gpiozero import DigitalOutputDevice as Pin

    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
        try:
            control.bind(address())
        except OSError as exc:
            sys.exit(f"Stop the running HUD before starting the river demo. ({exc})")
        with closing(spidev.SpiDev()) as spi, Pin(DC) as dc, Pin(RESET) as reset, Pin(BACKLIGHT) as bl:
            spi.open(0, 0)
            spi.max_speed_hz = 32_000_000
            spi.mode = 0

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
            command(0x29)
            start = time.monotonic()
            first = True
            sender = None
            try:
                while True:
                    tick = time.monotonic()
                    if once and tick - start >= SECONDS:
                        break
                    frame = render(tick - start, state)
                    # Clear the whole LCD once, then update only the centered square.
                    x, y = (0, 0) if first else (LEFT, TOP)
                    if not first:
                        frame = frame.crop((x, y, x + DIAMETER, y + DIAMETER))
                    command(0x2A, struct.pack(">HH", x, x + frame.width - 1))
                    command(0x2B, struct.pack(">HH", 20 + y, 20 + y + frame.height - 1))
                    command(0x2C, rgb565(frame))
                    if first:
                        bl.on()
                        first = False
                    if sender:
                        label = "Mirrored" if state[1] else "Unmirrored"
                        msg = f"Frame sent over SPI. {label} base, {state[0]}° clockwise."
                        try:
                            control.sendto(msg.encode(), socket.MSG_DONTWAIT, sender)
                        except OSError:
                            pass
                        sender = None
                    control.settimeout(max(0, tick + 0.05 - time.monotonic()))
                    try:
                        data, peer = control.recvfrom(256)
                    except (TimeoutError, BlockingIOError):
                        continue
                    action = data.decode("ascii", errors="replace")
                    if action in FLIPS:
                        state = turn(state, action)
                        sender = peer
                    elif peer:
                        try:
                            control.sendto(
                                b"Error: Only flip is available during the river demo.",
                                socket.MSG_DONTWAIT,
                                peer,
                            )
                        except OSError:
                            pass
            finally:
                bl.off()
                command(0x28)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    if sys.argv[1:2] == ["flip"]:
        parser.prog += " flip"
        parser.add_argument("direction", choices=FLIPS, nargs="?", default="both")
        try:
            print(flip(parser.parse_args(sys.argv[2:]).direction))
        except OSError as exc:
            sys.exit(f"Cannot reach the LCD demo under this user. ({exc})")
        return
    parser.add_argument("--no-mirror", action="store_true", help="view the LCD directly")
    parser.add_argument(
        "--flip", choices=FLIPS, nargs="?", const="both", help="turn or mirror at startup"
    )
    parser.add_argument("--once", action="store_true", help="stop after one 16-second trip")
    parser.add_argument("--preview", type=Path, help="save a .gif loop or .png still without the LCD")
    args = parser.parse_args()
    state = (0, not args.no_mirror)
    if args.flip:
        state = turn(state, args.flip)
    if args.preview:
        if args.preview.suffix.lower() not in {".png", ".gif"}:
            parser.error("Choose a .png or .gif preview file")
        preview(args.preview, state)
    else:
        try:
            play(state, args.once)
        except ImportError as exc:
            sys.exit(f"Install python3-gpiozero and python3-spidev on your Pi. ({exc})")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
