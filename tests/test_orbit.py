"""Run from the repository root with python3 -m unittest discover -s tests.

Requires Pillow and OpenSSL.
"""

import base64
import hmac
import io
import json
import socket
import ssl
import sys
import tempfile
import time
import unittest
from pathlib import Path
from queue import Queue
from threading import Thread
from unittest.mock import call, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pi"))

import orbit_pi as pi


class ReceiverTest(unittest.TestCase):
    def test_gps_panel(self):
        d = pi.Display(mirror=False)
        now = time.monotonic()
        d.apply({"action": "blank"}, now)
        d.apply({"action": "layout", "diameter": "0.75", "x": -39, "y": 59}, now)
        d.apply({"action": "rotate"}, now)
        data = {"action": "gps", "lat": "-89.123456", "lon": "-179.99999", "accuracy": "4.4"}
        pi.validate(data)
        with patch.object(pi.hud, "label", wraps=pi.hud.label) as label:
            d.apply(data, now)
            self.assertEqual(
                [c.args[3] for c in label.call_args_list],
                ["LATITUDE", "89.12346° S", "LONGITUDE", "179.99999° W", "GPS  ±5 m"],
            )
        frame = d.render(now + 1)
        self.assertEqual(frame.getextrema(), ((0, 0), (0, 255), (0, 0)))
        x0, y0, x1, y1 = frame.getbbox()
        self.assertTrue(0 < x0 < x1 < 162 and 118 < y0 < y1 < 280)
        d.apply({"action": "gps_wait"}, now + 1)
        self.assertNotEqual(d.render(now + 2), frame)
        self.assertIsNone(d.render(now + 5).getbbox())
        d.apply(data, now + 6)
        d.apply({"action": "clear_nav"}, now + 7)
        self.assertIsNone(d.render(now + 7).getbbox())

    def test_gps_limits(self):
        for action in ("gps", "weather_location"):
            for lat, lon in ((0, 0), (90, -180), (-90, 180)):
                pi.validate({"action": action, "lat": lat, "lon": lon})
            for key, value in (
                ("lat", 90.01),
                ("lat", None),
                ("lon", -180.01),
                ("lat", True),
                ("lon", "inf"),
                ("accuracy", -1),
                ("lat", "nan"),
            ):
                data = {"action": action, "lat": 0, "lon": 0}
                data[key] = value
                with self.assertRaises((ValueError, TypeError)):
                    pi.validate(data)

    def test_gps_weather(self):
        d = pi.Display()
        d.celsius = True
        d.apply({"action": "donut"}, 1)
        d.apply({"action": "weather_wait"}, 2)
        weather = d.phone_weather
        self.assertEqual(d.mode, "clock")
        self.assertEqual(weather.current(3, True), (None, "GPS SEARCH", ""))
        data = {"action": "weather_location", "lat": "40.71234", "lon": "-74.00678"}
        pi.validate(data)
        self.assertEqual((data["lat"], data["lon"]), (40.71, -74.01))
        d.apply(data, 4)
        with patch.object(pi, "Thread") as thread:
            d.render(5)
            request = weather.request
            self.assertEqual((request.lat, request.lon, request.celsius), (40.71, -74.01, True))
            result = (21, "SUNNY", "sun")
            with patch.object(pi.hud, "get_weather", return_value=result):
                weather.fetch(request)
            self.assertEqual(weather.current(6, True), result)
            for now in range(64, 905, 60):
                d.apply(dict(data, lat=40.72), now)
                self.assertEqual(weather.current(now, True), result)
            thread.assert_called_once()
            weather.current(906, True)
            self.assertEqual(thread.call_count, 2)
            old = weather.request
            d.apply(dict(data, lat=41.0), 907)
            weather.results.put((old, result))
            self.assertEqual(weather.current(908, True), (None, "UPDATING", ""))
            self.assertEqual(weather.request.lat, 41.0)
            with patch.object(pi.hud, "get_weather", side_effect=OSError):
                weather.fetch(weather.request)
            self.assertEqual(weather.current(909, True), (None, "OFFLINE", ""))
            weather.current(968, True)
            self.assertEqual(thread.call_count, 3)
            weather.current(969, True)
            self.assertEqual(thread.call_count, 4)
            current = weather.request
            d.apply({"action": "weather_stop"}, 970)
            weather.results.put((current, result))
            self.assertIsNone(weather.current(971, True))
            self.assertIsNone(weather.location)
            d.apply(data, 1000)
            self.assertIsNone(weather.current(1180, True))
            self.assertIsNone(weather.location)

    def test_power_on_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layout.json"
            path.write_text(json.dumps({"diameter": "0.50", "x": 66, "y": -86}))
            normal = pi.Display(mirror=False, size_path=path)
            with patch.object(pi.hud, "label", wraps=pi.hud.label) as label:
                frame = normal.power_on()
                self.assertEqual(label.call_args.args[3], "POWER ON")
            self.assertEqual(frame.size, (240, 280))
            self.assertEqual(frame.getextrema(), ((0, 0), (0, 255), (0, 0)))
            x0, y0, x1, y1 = frame.getbbox()
            self.assertTrue(132 < x0 < x1 < 240 and 0 < y0 < y1 < 108)
            self.assertAlmostEqual((x0 + x1) / 2, 186, delta=1)
            self.assertAlmostEqual((y0 + y1) / 2, 54, delta=1)
            mirrored = pi.Display(size_path=path).power_on()
            area = (132, 0, 240, 108)
            self.assertEqual(mirrored.crop(area), pi.ImageOps.mirror(frame.crop(area)))

    def test_boot_before_network(self):
        display = pi.Display()
        frames = []

        def address():
            self.assertGreaterEqual(len(frames), 2)
            if len(frames) == 2:
                raise OSError("No Wi-Fi yet")
            return "192.0.2.10"

        with (
            patch.object(pi, "local_address", side_effect=address),
            patch.object(pi.time, "sleep") as sleep,
        ):
            host = pi.start_display(display, frames.append, None)
        self.assertEqual(host, "192.0.2.10")
        self.assertEqual(sleep.call_args_list, [call(3), call(1)])
        self.assertEqual(frames[0], display.power_on())
        self.assertEqual(len(frames), 3)
        for frame in frames[1:]:
            self.assertTrue(frame.getbbox())
            self.assertNotEqual(frame, frames[0])

    def test_modes_and_overlays(self):
        d = pi.Display()
        now = time.monotonic()
        for mode in ("clock", "donut", "reader", "river"):
            d.apply({"action": mode}, now)
            frame = d.render(now)
            self.assertEqual(frame.size, (240, 280))
            self.assertTrue(frame.getbbox())
        self.assertEqual(frame.getbbox(), (39, 59, 201, 221))
        d.apply({"action": "text", "text": "Words for this meeting"}, now)
        d.apply({"action": "control", "control": "pause"}, now)
        self.assertTrue(d.reader.paused)
        d.apply({"action": "blank"}, now)
        self.assertFalse(d.render(now).getbbox())
        d.apply({"action": "alert", "text": "Hello"}, now)
        self.assertTrue(d.render(now).getbbox())
        d.apply({"action": "nav", "text": "Turn left"}, now)
        self.assertTrue(d.render(now + 10).getbbox())
        self.assertFalse(d.render(now + 151).getbbox())

    def test_live_size_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layout.json"
            d = pi.Display(size_path=path)
            now = time.monotonic()
            d.apply({"action": "river"}, now)
            for size, side in [
                ("auto", 162),
                ("full", 240),
                ("1.00", 216),
                ("0.50", 108),
                ("0.75", 162),
            ]:
                data = {"action": "size", "diameter": size}
                pi.validate(data)
                d.apply(data, now)
                self.assertEqual(pi.Display(size_path=path).diameter, size)
                self.assertEqual(d.start, now)
                r = side // 2
                self.assertEqual(d.render(now).getbbox(), (120 - r, 140 - r, 120 + r, 140 + r))
            self.assertEqual(d.render(now).tobytes(), pi.river.render(0).tobytes())
            d.apply({"action": "text", "text": "Test notes"}, now)
            d.apply({"action": "control", "control": "pause"}, now)
            reader = d.reader
            d.apply({"action": "size", "diameter": "0.64"}, now)
            self.assertIs(reader, d.reader)
            self.assertTrue(reader.paused)

    def test_position_and_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layout.json"
            (Path(tmp) / "diameter").write_text("0.75")
            d = pi.Display(size_path=path)
            self.assertEqual((d.diameter, d.x, d.y), ("0.75", 0, 0))
            now = time.monotonic()
            d.apply({"action": "river"}, now)
            for x in (-39, 39):
                for y in (-59, 59):
                    data = {"action": "layout", "diameter": "0.75", "x": str(x), "y": str(y)}
                    pi.validate(data)
                    d.apply(data, now)
                    self.assertEqual(d.render(now).getbbox(), (39 + x, 59 + y, 201 + x, 221 + y))
                    recovered = pi.Display(size_path=path)
                    self.assertEqual((recovered.diameter, recovered.x, recovered.y), ("0.75", x, y))
            d.apply({"action": "size", "diameter": "full"}, now)
            self.assertEqual(d.render(now).getbbox(), (0, 40, 240, 280))
            d.apply({"action": "size", "diameter": "auto"}, now)
            self.assertEqual(d.render(now).getbbox(), (78, 118, 240, 280))
            d.apply({"action": "layout", "diameter": "auto", "x": "0", "y": "0"}, now)
            self.assertEqual(d.render(now).getbbox(), (39, 59, 201, 221))

    def test_position_limits(self):
        for x, y in [("1.5", 0), (True, 0), (67, 0), (-67, 0), (0, -87), (0, 87), (0, None)]:
            with self.assertRaises((ValueError, TypeError)):
                pi.validate({"action": "layout", "diameter": "0.75", "x": x, "y": y})
        for side in range(108, 241, 2):
            self.assertEqual(pi.placement(side, -66, -86), (0, 0))
            self.assertEqual(pi.placement(side, 66, 86), (240 - side, 280 - side))

    def test_off_center_content(self):
        d = pi.Display()
        now = time.monotonic()
        for action in ["clock", "donut", "text", "river", "frame", "alert", "nav"]:
            d.apply(
                {"action": action, "text": "Test message", "image": Image.new("RGB", (100, 180), "red")},
                now,
            )
            d.apply({"action": "rotate"}, now)
            d.apply({"action": "mirror"}, now)
            d.apply({"action": "layout", "diameter": "0.75", "x": 0, "y": 0}, now)
            frame = d.render(now)
            expected = Image.new("RGB", frame.size)
            expected.paste(frame.crop((39, 59, 201, 221)), (0, 118))
            d.apply({"action": "layout", "diameter": "0.75", "x": -39, "y": 59}, now)
            self.assertTrue(expected.getbbox())
            self.assertEqual(d.render(now).tobytes(), expected.tobytes(), action)

    def test_size_limits(self):
        for size in ["nan", "inf", "0.49", "1.11", "0.756", "", None, True, 1, []]:
            with self.assertRaises((ValueError, TypeError)):
                pi.validate({"action": "size", "diameter": size})
        for value in range(50, 110):
            diameter = pi.parse_diameter(f"{value / 100:.2f}")
            radius = pi.display_radius(diameter, False)
            self.assertEqual(2 * int(radius), 2 * int(value * 25.4 / (200 * 0.11655)))
            mask = pi.river.aperture(radius)
            self.assertEqual(mask.getbbox(), (0, 0, *mask.size))
            for y in range(mask.height):
                left, _, right, _ = mask.crop((0, y, mask.width, y + 1)).getbbox()
                self.assertEqual(left, mask.width - right)
                self.assertLessEqual(
                    (right - mask.width / 2) ** 2 + (abs(y + 0.5 - mask.height / 2) + 0.5) ** 2,
                    radius**2,
                )

    def test_every_mode_inside_circle(self):
        d = pi.Display()
        now = time.monotonic()
        d.apply({"action": "size", "diameter": "0.75"}, now)
        for action in ["clock", "river", "donut", "text", "frame", "alert", "nav"]:
            d.apply(
                {"action": action, "text": "Turn left", "image": Image.new("RGB", (120, 230), "white")},
                now,
            )
            d.apply({"action": "rotate"}, now)
            d.apply({"action": "mirror"}, now)
            frame = d.render(now)
            self.assertTrue(frame.getbbox(), action)
            for y in range(280):
                for x in range(240):
                    if any(frame.getpixel((x, y))):
                        dx, dy = abs(x - 119.5) + 0.5, abs(y - 139.5) + 0.5
                        self.assertLessEqual((dx**2 + dy**2) ** 0.5 * 0.11655, 0.75 * 25.4 / 2, action)
            if action == "frame":
                before = frame.getbbox()
                d.apply({"action": "size", "diameter": "full"}, now)
                self.assertGreater(d.render(now).getbbox()[2], before[2])
                d.apply({"action": "size", "diameter": "0.75"}, now)

    def test_video(self):
        jpg = io.BytesIO()
        Image.new("RGB", (320, 180), "red").save(jpg, "JPEG")
        data = {"action": "frame", "image": base64.b64encode(jpg.getvalue()).decode()}
        pi.validate(data)
        d = pi.Display()
        now = time.monotonic()
        d.apply({"action": "blank"}, now)
        d.apply(data, now)
        self.assertGreater(d.render(now).getpixel((120, 140))[0], 240)
        self.assertIsNone(d.render(now + 4).getbbox())

    def test_discovery_and_restarts(self):
        with tempfile.TemporaryDirectory() as tmp, pi.Receiver(("127.0.0.1", 0), pi.Handler) as server:
            folder = Path(tmp)
            _, pin, key = pi.identity(folder)
            _, restored_pin, server.key = pi.identity(folder)
            self.assertEqual((pin, key), (restored_pin, server.key))
            nonce = b"ORBIT1 " + bytes(range(16))
            packet = nonce + hmac.digest(key.encode(), nonce, "sha256")
            with pi.discoverable(server), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as phone:
                phone.settimeout(2)
                phone.sendto(packet, server.server_address)
                response, source = phone.recvfrom(512)
                self.assertEqual(source, server.server_address)
                self.assertEqual(response, hmac.digest(key.encode(), packet, "sha256"))
                self.assertNotIn(key.encode(), response)
            (folder / "pair.key").unlink()
            _, _, replacement = pi.identity(folder)
            self.assertIsNone(pi.discovery_response(packet, replacement.encode()))

    def test_discovery_ignores_unknown_devices(self):
        secret = b"fake test pairing key"
        prefix = b"ORBIT1 " + bytes(16)
        for data in (b"", prefix, prefix + bytes(32), prefix + hmac.digest(b"other", prefix, "sha256")):
            self.assertIsNone(pi.discovery_response(data, secret))

    def test_receiver_follows_changed_address(self):
        with pi.Receiver(("127.0.0.1", 0), pi.Handler) as server:
            display = pi.Display()
            display.x = 15
            with (
                patch.object(pi, "time") as clock,
                patch.object(pi, "local_address", return_value="127.0.0.2"),
            ):
                clock.monotonic.side_effect = [0, 6]
                self.assertEqual(pi.run_receiver(server, display, None, True), "127.0.0.2")
            self.assertEqual(display.x, 15)

    def test_pairing(self):
        with tempfile.TemporaryDirectory() as tmp, pi.Receiver(("127.0.0.1", 0), pi.Handler) as server:
            server.tls, _, server.key = pi.identity(Path(tmp))
            server.commands = Queue(8)
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                context = ssl.create_default_context(cafile=str(Path(tmp) / "display.crt"))
                for key, expected in [("wrong", b"Denied\n"), (server.key, b"Sent\n")]:
                    with (
                        socket.create_connection(server.server_address, timeout=2) as raw,
                        context.wrap_socket(raw, server_hostname="Orbit HUD") as stream,
                    ):
                        data = json.dumps({"key": key, "action": "donut"}).encode()
                        stream.sendall(len(data).to_bytes(4, "big") + data)
                        self.assertEqual(stream.recv(256), expected)
                self.assertEqual(server.commands.get_nowait(), {"action": "donut"})
                self.assertTrue(server.commands.empty())
            finally:
                server.shutdown()
