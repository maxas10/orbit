"""Offline regression tests for downloaded receiver kits, LCD status and navigation."""

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pi"))

import orbit_pi as pi
import orbit_update as update


def archive(names):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name in names:
            z.writestr(name, "pass")
    return buffer.getvalue()


class UpdateTest(unittest.TestCase):
    def test_changed_kit(self):
        head = {
            "sha": "1" * 40,
            "parents": [{"sha": update.BASE}],
            "files": [
                {"filename": "OrbitHUD-kit (4).zip", "status": "removed"},
                {"filename": "OrbitHUD-kit (3).zip", "status": "added"},
            ],
        }
        with patch.object(update, "fetch", return_value=json.dumps(head)):
            self.assertEqual(update.changed(update.BASE), (head["sha"], "OrbitHUD-kit (3).zip"))
            self.assertEqual(update.changed(head["sha"]), (head["sha"], None))
        head["files"] = [{"filename": "pi/orbit_pi.py", "status": "modified"}]
        with patch.object(update, "fetch", return_value=json.dumps(head)):
            self.assertEqual(update.changed(update.BASE), (head["sha"], "pi/"))

    def test_extract_only_receiver(self):
        names = ["kit/pi/" + f for f in update.FILES]
        files = update.extract(archive(names + ["other.sh", "kit/pi/evil.py", "../../orbit_pi.py"]))
        self.assertEqual(set(files), set(update.FILES))
        for bad in (names[1:], names + ["two/" + f for f in update.FILES]):
            with self.assertRaises(ValueError):
                update.extract(archive(bad))

    def test_broken_release(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(update, "fetch", return_value=b"syntax error!"),
            patch.object(update.subprocess, "run") as run,
        ):
            with self.assertRaises(SyntaxError):
                update.stage("1" * 40, "", Path(tmp))
            run.assert_not_called()

    def test_status_and_precedence(self):
        d = pi.Display(mirror=False)
        d.apply({"action": "nav", "text": "Turn right in 100 m"}, 1)
        d.apply({"action": "frame", "image": Image.new("RGB", (160, 90), "red")}, 1)
        frame = d.render(1)
        self.assertEqual(frame.getpixel((120, 140)), (255, 0, 0))
        with tempfile.TemporaryDirectory() as tmp:
            d.status = Path(tmp) / "status"
            for state, expected in [
                ("available", "UPDATE AVAILABLE"),
                ("updating", "UPDATING, DO NOT UNPLUG"),
                ("failed", "UPDATE FAILED"),
            ]:
                update.atomic(d.status, state)
                with patch.object(pi.hud, "label", wraps=pi.hud.label) as label:
                    self.assertNotEqual(d.render(1), frame)
                    self.assertEqual(" ".join(c.args[3] for c in label.call_args_list), expected)
            d.status.unlink()
            self.assertEqual(d.render(1), frame)
            self.assertNotEqual(d.render(5), frame)

    def test_live_nav(self):
        d = pi.Display(mirror=False)
        d.apply({"action": "blank"}, 0)
        for text, expected in [
            ("Turn left", -90),
            ("Bear right", 45),
            ("U-turn", 180),
            ("Unknown", None),
        ]:
            self.assertEqual(pi.maneuver(text), expected)
        for angle in ("NaN", "inf", "361"):
            with self.assertRaises(ValueError):
                pi.validate({"action": "bearing", "angle": angle, "meters": "10"})
        frames = set()
        for angle in ("0", "90", "180", "-90"):
            data = {"action": "bearing", "angle": angle, "meters": "25"}
            pi.validate(data)
            d.apply(data, 1)
            frames.add(d.render(1).tobytes())
        self.assertEqual(len(frames), 4)
        self.assertIsNone(d.render(7).getbbox())
